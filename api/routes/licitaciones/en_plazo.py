"""Familia **en plazo**: todo lo que hoy se puede licitar, entero y con su Score.

``GET /licitaciones/en-plazo`` es la lista de la pantalla Licitaciones. Va entera, y
no por páginas, porque la pantalla reparte, ordena y agrupa por cualquier columna: sobre
una página, esos repartos serían los de la página y no los del mercado (ADR-014).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.cache_http import cache_response
from api.routes.licitaciones._base import _lic_repo
from api.routes.licitaciones.modelos import LicitacionSummary
from api.tenancy import require_organization
from db.connection import lecturas_agrupadas
from db.sql_fragments import normaliza_codigo
from observability.logging import get_logger
from services.analytics.scoring import puntuar_lista
from shared.dates import hoy_peninsular
from shared.geo import provincia_de
from shared.identity import Principal
from shared.procedimientos import codigo_tipo_contrato

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


class LicitacionEnPlazo(LicitacionSummary):
    """Una licitación a la que todavía se puede ofertar."""

    #: Con un solo nombre por provincia, aunque el anuncio solo traiga su código NUTS.
    provincia: str | None = None
    #: Código CODICE ya normalizado: las fuentes escriben ``02``, ``2`` o «Serveis».
    tipo_contrato: str | None = None
    #: ``None`` si no se pudo puntuar: la lista se sirve igual.
    score: int | None = None
    band: str | None = None


class EnPlazoResult(BaseModel):
    items: list[LicitacionEnPlazo]
    sin_score: bool = Field(
        default=False, description="No se pudo calcular el Score y la lista va sin él."
    )


def _con_score(resultado: object) -> bool:
    return isinstance(resultado, EnPlazoResult) and not resultado.sin_score


@router.get(
    "/licitaciones/en-plazo",
    response_model=EnPlazoResult,
    summary="Todas las licitaciones abiertas y en plazo, con su Score",
    responses={401: {"description": "Autenticación inválida"}},
)
@cache_response(ttl=300, cpu_bound=True, guardar_si=_con_score)
def list_en_plazo(_user: Principal = Depends(require_organization())) -> EnPlazoResult:
    """Lo abierto cuya fecha límite no ha pasado, sin paginar.

    El Score es el de quien pregunta, con su perfil en la organización activa: el mismo
    que da ``/analytics/scoring``.
    """
    with lecturas_agrupadas():
        filas = _lic_repo.list_en_plazo(hoy_peninsular())
        sin_score = False
        try:
            puntos = puntuar_lista(
                [f["id_externo"] for f in filas],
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
                    # Un 0 es que no se publicó, como en el ranking y en los filtros.
                    "importe": f["importe"] or None,
                    "procedimiento": f["procedimiento"] and normaliza_codigo(f["procedimiento"]),
                    "provincia": provincia_de(f["nuts_code"], f["provincia"]),
                    "tipo_contrato": codigo_tipo_contrato(f["tipo_contrato"]),
                    "score": score,
                    "band": band,
                }
            )
        )
    return EnPlazoResult(items=items, sin_score=sin_score)
