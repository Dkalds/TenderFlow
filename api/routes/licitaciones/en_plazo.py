"""Familia **en plazo**: lo que hoy se puede licitar, con su Score, y lo que ya no.

``GET /licitaciones/en-plazo`` y ``GET /licitaciones/fuera-de-plazo`` van enteras, y no por
páginas, porque la pantalla Licitaciones reparte, ordena y agrupa por cualquier columna:
sobre una página, esos repartos serían los de la página y no los del mercado (ADR-014).
"""

from __future__ import annotations

import gzip

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from api.cache_http import cache_response
from api.concurrency import run_cpu
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones.modelos import LicitacionSummary
from api.routes.meta import CpvNombre
from api.tenancy import require_organization
from db.connection import lecturas_agrupadas
from observability.logging import get_logger
from services.analytics.scoring import puntuar_lista
from services.licitaciones_fuera_de_plazo import FueraDePlazo, fuera_de_plazo_comprimido
from services.licitaciones_lista import (
    Pliegos,
    certificaciones_pedidas,
    columnas_de_lista,
    filas_en_plazo,
    nombres_de_grupos_cpv,
)
from services.marcos import negocio_de
from shared.dto import MotivoFallida
from shared.dto.marcos import NegocioPorOrigen
from shared.identity import Principal
from shared.sistema_contratacion import MARCOS, SistemaContratacion

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


class LicitacionEnPlazo(LicitacionSummary, NegocioPorOrigen):
    """Una licitación a la que todavía se puede ofertar, o un SDA en el que aún se entra.

    ``fecha_limite`` es hasta cuándo: en un SDA con la primera fase cerrada, su fin si está
    publicado, y ``None`` si solo se puede estimar. El negocio es el de los marcos y los SDA.
    """

    #: Con un solo nombre por provincia, aunque el anuncio solo traiga su código NUTS.
    provincia: str | None = None
    #: Código CODICE ya normalizado: las fuentes escriben ``02``, ``2`` o «Serveis».
    tipo_contrato: str | None = None
    #: Las tres primeras cifras del CPV principal; su nombre, en ``grupos_cpv``.
    grupo_cpv: str | None = None
    sistema_contratacion: SistemaContratacion | None = None
    #: ``None`` si el anuncio no lo dice claro o manda a leerlo en el pliego.
    admite_prorroga: bool | None = None
    #: ``None`` si el anuncio no lo dice: no es «sin fondos».
    fondos_ue: bool | None = None
    duracion_meses: float | None = None
    fecha_inicio: str | None = None
    fecha_fin: str | None = None
    #: ``None`` en los portales que no los dan: no es lo mismo que no tenerlos.
    n_lotes: int | None = None
    #: Con prórrogas y modificaciones, sin IVA.
    valor_estimado: float | None = None
    importe_con_iva: float | None = None
    peso_precio_pct: float | None = None
    garantia_definitiva_pct: float | None = None
    baja_esperada_pct: float | None = Field(
        default=None,
        description=(
            "Baja estimada, para ordenar y acotar: la mediana del modelo, o la media de lo ya "
            "adjudicado donde el modelo no llega. Si vienen baja_desde_pct y baja_hasta_pct, "
            "enseña ese intervalo y no esta cifra suelta."
        ),
    )
    #: ADITIVOS. El intervalo p10-p90 en enteros; ``None`` si la mediana ya vale como cifra
    #: (``p50_fiable`` de ``/prediccion-baja``) o no hay estimación.
    baja_desde_pct: int | None = None
    baja_hasta_pct: int | None = None
    #: La misma que ``/competencia-esperada``. ``None`` sin muestra, o si es un negociado sin
    #: publicidad.
    ofertas_esperadas: int | None = None
    ministerio: str | None = None
    sector: str | None = None
    #: El portal del que sale el anuncio (``placsp``, ``ted``, ``pscp``…).
    origen: str
    #: ``None`` si el portal no los da, o si no se pudo mirar cuáles están leídos.
    pliegos: Pliegos | None = None
    #: Las que el pliego pide a la empresa (ENS, ISO…). ``None`` si no se ha leído.
    certificaciones: list[str] | None = None
    fecha_actualizacion_fuente: str | None = None
    #: Cuándo apareció aquí por primera vez.
    primera_extraccion: str | None = None
    #: Cómo acabó la convocatoria sin adjudicar que esta parece volver a sacar. Cuál es,
    #: en ``parece_relanzar_a`` de la ficha.
    convocatoria_anterior: MotivoFallida | None = None
    #: ``None`` si no se pudo puntuar: la lista se sirve igual.
    score: int | None = None
    band: str | None = None


class EnPlazoResult(BaseModel):
    items: list[LicitacionEnPlazo]
    sin_score: bool = Field(
        default=False, description="No se pudo calcular el Score y la lista va sin él."
    )
    sin_pliegos: bool = Field(
        default=False,
        description="No se pudo leer lo que sale de los pliegos: van sin estado ni certificaciones.",
    )
    sin_negocio: bool = Field(
        default=False,
        description="No se pudo contar lo que han generado los marcos y los SDA: van sin ello.",
    )
    grupos_cpv: list[CpvNombre] = Field(
        default_factory=list, description="El nombre de cada ``grupo_cpv`` que sale en la lista."
    )


def _completo(resultado: object) -> bool:
    return isinstance(resultado, EnPlazoResult) and not (
        resultado.sin_score or resultado.sin_pliegos or resultado.sin_negocio
    )


@router.get(
    "/licitaciones/en-plazo",
    response_model=EnPlazoResult,
    summary="Todas las licitaciones abiertas y en plazo, con su Score",
    responses={401: {"description": "Autenticación inválida"}},
)
@cache_response(ttl=300, cpu_bound=True, guardar_si=_completo)
def list_en_plazo(_user: Principal = Depends(require_organization())) -> EnPlazoResult:
    """Lo abierto cuya fecha límite no ha pasado y los SDA que siguen vivos, sin paginar.

    El Score es el de quien pregunta, con su perfil en la organización activa: el mismo
    que da ``/analytics/scoring``.
    """
    with lecturas_agrupadas():
        filas = filas_en_plazo()
        ids = [f["id_externo"] for f in filas]
        sin_negocio = False
        try:
            negocio = negocio_de(
                [f["id_externo"] for f in filas if f["sistema_contratacion"] in MARCOS]
            )
        except Exception:
            log.exception("en_plazo_sin_negocio", filas=len(filas))
            negocio, sin_negocio = {}, True
        try:
            certificaciones = certificaciones_pedidas(ids)
        except Exception:
            log.exception("en_plazo_sin_pliegos", filas=len(filas))
            certificaciones = None
        sin_score = False
        try:
            puntos = puntuar_lista(
                ids,
                user_id=int(_user["user_id"]),
                organization_id=int(_user["organization_id"]),
            )
        except Exception:
            # Sin Score la lista sigue sirviendo para buscar y filtrar.
            log.exception("en_plazo_sin_score", filas=len(filas))
            puntos, sin_score = {}, True
    items = []
    for f in filas:
        score, band = puntos.get(f["id_externo"], (None, None))
        items.append(
            LicitacionEnPlazo.model_validate(
                {
                    **f,
                    **columnas_de_lista(f, certificaciones),
                    **dict(negocio.get(f["id_externo"], NegocioPorOrigen())),
                    "score": score,
                    "band": band,
                }
            )
        )
    nombres = nombres_de_grupos_cpv({item.grupo_cpv for item in items})
    return EnPlazoResult(
        items=items,
        sin_score=sin_score,
        sin_pliegos=certificaciones is None,
        sin_negocio=sin_negocio,
        grupos_cpv=[CpvNombre(codigo=c, nombre=n) for c, n in nombres.items()],
    )


@router.get(
    "/licitaciones/fuera-de-plazo",
    response_model=FueraDePlazo,
    summary="Todas las licitaciones que ya no están en plazo, con su adjudicación, por columnas",
    responses={401: {"description": "Autenticación inválida"}},
)
async def list_fuera_de_plazo(
    request: Request, _ctx: Principal = Depends(require_any_auth)
) -> Response:
    """Lo cerrado, lo que no publicó su fecha de cierre y lo que aún no ha abierto el plazo.

    Con `/licitaciones/en-plazo` completa el universo del listado, salvo los avisos `AGR`,
    que juntan contratos ya hechos. Lo que cierra hoy o mañana puede salir en las dos.

    Son decenas de miles: va por columnas, cada texto repetido una sola vez, y se rehace con
    la ingesta.
    """
    # Lo normal es servir lo que dejó hecho la ingesta; sin eso son segundos de CPU.
    cuerpo, etag = await run_cpu(fuera_de_plazo_comprimido)
    cabeceras = {"ETag": etag, "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        cabeceras["Content-Encoding"] = "gzip"
    else:
        cuerpo = await run_cpu(gzip.decompress, cuerpo)
    return Response(cuerpo, media_type="application/json", headers=cabeceras)
