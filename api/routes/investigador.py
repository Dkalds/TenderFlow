"""El Investigador entiende la pregunta — ``POST /api/v1/investigador/preguntar``.

La IA convierte la frase en una ficha de filtros y la respuesta sale de la base
(:mod:`services.investigador.preguntas`). La gobierna la flag
``investigador_preguntas``: apagada, o si la IA no está, responde
``salida="palabras"`` y la pantalla busca con ``/search/semantic``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response
from pydantic import BaseModel

from api.concurrency import run_cpu, run_db, run_llm
from api.cupo_busqueda import cupo_de_busqueda, textos_de_ficha
from api.routes._exports_comun import _adjunto
from api.tenancy import require_organization
from config.settings import settings
from db.audit import log_event
from db.connection import fijar_techo_de_sentencia
from llm.budget import bind_budget_org, bind_budget_subject
from services.exports import generate_csv, get_export_filename
from services.investigador import preguntas
from services.investigador.exportar import filas as filas_de_ficha
from shared.audit_events import EXPORT_DOWNLOADED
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
    async with cupo_de_busqueda(request, ctx, *textos_de_ficha(traduccion.ficha)):
        return await run_db(preguntas.responder, body, traduccion, hoy=hoy)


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
    textos = (texto for ficha in (body.ficha, *body.pasos) for texto in textos_de_ficha(ficha))
    async with cupo_de_busqueda(request, ctx, *textos):
        return await run_db(preguntas.dibujar, body, hoy=hoy_peninsular())


@router.post(
    "/exportar",
    summary="El CSV de los contratos que cumplen una ficha, y de los dudosos",
    response_class=Response,
    responses={
        200: {"content": {"text/csv": {}}, "description": "Hasta 10.000 contratos"},
        401: {"description": "Autenticación inválida"},
        403: {"description": "Sin membresía en la organización pedida"},
        404: {"description": "Las preguntas no están encendidas para esta cuenta"},
        503: {"description": "La consulta tardó demasiado"},
    },
)
async def exportar(
    request: Request, body: Ficha, ctx: Principal = Depends(require_organization())
) -> Response:
    """Todos, no solo los de la pantalla. Sin IA."""
    fijar_techo_de_sentencia(settings.API_ANALYTICS_STATEMENT_TIMEOUT_MS or 15_000)
    if not await run_db(preguntas.preguntas_activas, ctx.get("email")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No disponible en tu cuenta.")
    async with cupo_de_busqueda(request, ctx, *textos_de_ficha(body)):
        filas = await run_db(filas_de_ficha, body, hoy=hoy_peninsular())
    contenido = await run_cpu(generate_csv, filas, list(filas[0]) if filas else [])
    user_id = int(ctx["user_id"])
    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=user_id,
        resource=f"user:{user_id}",
        detail={
            "recurso": "investigador",
            "format": "csv",
            "n_rows": len(filas),
            "por_lote": False,
        },
    )
    return _adjunto(
        contenido,
        "text/csv; charset=utf-8",
        get_export_filename("csv", prefix="investigador_contratos"),
    )
