"""``GET /resoluciones``, deprecada: el conector que la alimentaba se retiró.

Devuelve las filas que quedaron en ``resoluciones_recurso``; ya no entran nuevas.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel

from api.concurrency import run_db
from api.errors import deprecate_route, sunset_anunciado
from api.routes.dual_auth import require_any_auth
from db.resoluciones import listar_resoluciones
from shared.identity import Principal

router = APIRouter(tags=["resoluciones"])

SUNSET_RESOLUCIONES = sunset_anunciado(date(2027, 4, 1), anunciado=date(2026, 12, 31))
_RFC_TACRC = "docs/rfc/2026-12-31-rfc-retirada-tacrc.md"

_SENTIDOS_VALIDOS = ("estimado", "desestimado", "inadmitido", "desistimiento")


class ResolucionOut(BaseModel):
    """Resolución de recurso contractual, con la licitación vinculada si la hay."""

    id: int
    tribunal: str | None
    numero_resolucion: str | None
    numero_recurso: str | None
    fecha: str | None
    expediente: str | None
    organo: str | None
    sentido: str | None
    url_pdf: str | None
    resumen: str | None
    licitacion_id: str | None
    licitacion_titulo: str | None


class ResolucionesResult(BaseModel):
    items: list[ResolucionOut]


@router.get(
    "/resoluciones",
    summary="[DEPRECADO 2027-04-01] Resoluciones de recursos contractuales (TACRC)",
    deprecated=True,
)
async def get_resoluciones(
    response: Response,
    organo: str | None = Query(None, description="Filtro por órgano (substring)"),
    sentido: str | None = Query(
        None, description="Filtro: estimado|desestimado|inadmitido|desistimiento"
    ),
    desde: str | None = Query(None, description="Fecha mínima YYYY-MM-DD"),
    licitacion_id: str | None = Query(
        None, description="Solo resoluciones vinculadas a esta licitación"
    ),
    limit: int = Query(100, ge=1, le=500),
    _ctx: Principal = Depends(require_any_auth),
) -> ResolucionesResult:
    """Resoluciones ingeridas hasta el 2026-12-31. No entran nuevas y no tiene sucesora."""
    deprecate_route(response, sunset=SUNSET_RESOLUCIONES, rfc=_RFC_TACRC)
    if sentido and sentido not in _SENTIDOS_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Sentido inválido. Válidos: {sorted(_SENTIDOS_VALIDOS)}",
        )
    items = await run_db(
        listar_resoluciones,
        organo=organo,
        sentido=sentido,
        desde=desde,
        licitacion_id=licitacion_id,
        limit=limit,
    )
    return ResolucionesResult(items=[ResolucionOut(**item) for item in items])
