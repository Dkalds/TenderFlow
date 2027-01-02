"""Familia **adjudicaciones**: ``/adjudicaciones`` y quién se presentó a cada expediente.

Vive en este paquete porque comparte repositorio y modelos con las licitaciones
—una adjudicación es el desenlace de una—, pero es su propio recurso de primer
nivel y por eso tiene su propio módulo en vez de esconderse en el listado.
"""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    Query,
)
from pydantic import BaseModel

from api.concurrency import run_db
from api.identidad import resolver_id_externo
from api.pagination import PageParams, pagina
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import (
    _adj_repo,
    _validate_date,
)
from observability.logging import get_logger
from services.dedupe import expediente_del_pliego
from services.puntuaciones_acta import puntuaciones_de_licitacion
from shared.dto import (
    Pagina,
    PuntuacionesActa,
)
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


# ── /licitaciones/{id_externo}/licitadores ────────────────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/licitadores",
    summary="Quién se presentó a una licitación, con sus puntos y su oferta",
    responses={401: {"description": "Autenticación inválida"}},
)
async def get_licitadores(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> PuntuacionesActa:
    """CU-63: los licitadores de cada lote, según el acta de la mesa o la ficha del portal.

    Sin acta publicada, ``estado`` es ``sin_acta`` y no hay lotes. Un anuncio TED del mismo
    contrato enseña el acta de su canónica, como sus pliegos.
    """
    expediente = await run_db(expediente_del_pliego, id_externo)
    return await run_db(puntuaciones_de_licitacion, expediente) or PuntuacionesActa(
        estado="sin_acta", lotes=[]
    )


# ── /adjudicaciones ───────────────────────────────────────────────────────


class AdjudicacionSummary(BaseModel):
    id: int
    licitacion_id: str
    nombre: str
    nif: str | None = None
    importe_adjudicado: float | None = None
    fecha_adjudicacion: str | None = None
    ccaa: str | None = None
    es_pyme: int | None = None
    n_ofertas_recibidas: int | None = None


@router.get(
    "/adjudicaciones",
    response_model=Pagina[AdjudicacionSummary],
    summary="Listado paginado de adjudicaciones",
    responses={
        401: {"description": "API key inválida"},
        422: {"description": "Parámetros inválidos"},
    },
)
async def list_adjudicaciones(
    licitacion_id: str | None = Query(None, description="Filtrar por ID de licitación"),
    ccaa: str | None = Query(None, description="Comunidad Autónoma de la empresa"),
    fecha_desde: str | None = Query(None, description="Fecha adjudicación desde"),
    fecha_hasta: str | None = Query(None, description="Fecha adjudicación hasta"),
    with_total: bool = Query(True, description="Incluir total"),
    page: PageParams = Depends(pagina(50)),
    _ctx: Principal = Depends(require_any_auth),
) -> Pagina[AdjudicacionSummary]:
    """Devuelve lista paginada de adjudicaciones."""
    _validate_date(fecha_desde, "fecha_desde")
    _validate_date(fecha_hasta, "fecha_hasta")

    items, total = await run_db(
        _adj_repo.list_paginated,
        licitacion_id=licitacion_id,
        ccaa=ccaa,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        limit=page.limit,
        offset=page.offset,
        with_total=with_total,
    )

    return Pagina[AdjudicacionSummary](
        total=total,
        limit=page.limit,
        offset=page.offset,
        items=[AdjudicacionSummary.model_validate(d) for d in items],
    )
