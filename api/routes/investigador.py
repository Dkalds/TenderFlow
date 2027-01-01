"""El Investigador entiende la pregunta — ``POST /api/v1/investigador/preguntar``.

La IA convierte la frase en una ficha de filtros y la respuesta sale de la base
(:mod:`services.investigador.preguntas`). La gobierna la flag
``investigador_preguntas``: apagada, o si la IA no está, responde
``salida="palabras"`` y la pantalla busca con ``/search/semantic``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from api.concurrency import run_db, run_llm
from api.cupo_busqueda import cupo_de_busqueda
from api.tenancy import require_organization
from config.settings import settings
from db.connection import fijar_techo_de_sentencia
from llm.budget import bind_budget_org, bind_budget_subject
from services.investigador import preguntas
from shared.dates import hoy_peninsular
from shared.dto import Criba, CribaIn, Ficha, PreguntaIn, RespuestaInvestigador
from shared.identity import Principal, sujeto_del_principal

router = APIRouter(prefix="/investigador", tags=["investigador"])


class EstadoPreguntas(BaseModel):
    activo: bool


@router.get(
    "/preguntar",
    summary="Dice si quien pregunta tiene encendidas las preguntas",
    responses={
        401: {"description": "Autenticación inválida"},
        403: {"description": "Sin membresía en la organización pedida"},
    },
)
async def estado_preguntas(ctx: Principal = Depends(require_organization())) -> EstadoPreguntas:
    """La pantalla avisa de que la frase va a la IA antes de que se escriba."""
    return EstadoPreguntas(activo=await run_db(preguntas.preguntas_activas, ctx.get("email")))


@router.post(
    "/preguntar",
    summary="Responde a una pregunta sobre contratos con filtros que se pueden corregir",
    responses={
        401: {"description": "Autenticación inválida"},
        403: {"description": "Sin membresía en la organización pedida"},
        503: {"description": "La consulta tardó demasiado"},
    },
)
async def preguntar(
    request: Request, body: PreguntaIn, ctx: Principal = Depends(require_organization())
) -> RespuestaInvestigador:
    """Con ``frase`` traduce y ejecuta; solo con ``ficha`` ejecuta, sin IA."""
    # El contexto es el de esta petición: lo heredan los hilos y muere con ella.
    fijar_techo_de_sentencia(settings.API_ANALYTICS_STATEMENT_TIMEOUT_MS or 15_000)
    if not await run_db(preguntas.preguntas_activas, ctx.get("email")):
        return RespuestaInvestigador(salida="palabras", motivo="apagado")
    bind_budget_subject(sujeto_del_principal(ctx))
    bind_budget_org(str(ctx["organization_id"]))
    hoy = hoy_peninsular()
    # Sin frase no hay IA: pasar de página no espera su cola.
    en_hilo = run_db if body.frase is None else run_llm
    traduccion = await en_hilo(preguntas.traducir, body, hoy=hoy)
    async with cupo_de_busqueda(request, ctx, *_textos(traduccion.ficha)):
        return await run_db(preguntas.responder, body, traduccion, hoy=hoy)


def _textos(ficha: Ficha | None) -> tuple[str, ...]:
    return (*ficha.texto, *ficha.organos, *ficha.empresas) if ficha else ()


@router.post(
    "/criba",
    summary="Lo que se dibuja de una respuesta: sus contratos punto a punto y sus recuentos",
    responses={
        401: {"description": "Autenticación inválida"},
        403: {"description": "Sin membresía en la organización pedida"},
        503: {"description": "La consulta tardó demasiado"},
    },
)
async def criba(
    request: Request, body: CribaIn, ctx: Principal = Depends(require_organization())
) -> Criba:
    """Va aparte de la respuesta para que esta no la espere. Sin IA."""
    fijar_techo_de_sentencia(settings.API_ANALYTICS_STATEMENT_TIMEOUT_MS or 15_000)
    if not await run_db(preguntas.preguntas_activas, ctx.get("email")):
        return Criba()
    textos = (texto for ficha in (body.ficha, *body.pasos) for texto in _textos(ficha))
    async with cupo_de_busqueda(request, ctx, *textos):
        return await run_db(preguntas.dibujar, body, hoy=hoy_peninsular())
