"""Geography analytics — distribution by CCAA.

Agrega en Postgres vía :class:`AggregateRepository` (ADR-023); hasta 2026-08
cargaba la tabla completa a pandas en el proceso API — bloqueado en Render por
el cortacircuitos full-table, que dejaba este endpoint vacío en producción.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.aggregates import AggregateRepository
from observability.logging import get_logger
from services.analytics._comun import to_repo_filters
from services.precalculo import Precalculo

log = get_logger(__name__)

_repo = AggregateRepository()


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class GeoFilters(BaseModel):
    """Query filters for geography."""

    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    tecnologia: str | None = None


class GeoEntry(BaseModel):
    """Single CCAA entry."""

    ccaa: str
    count: int
    importe: float
    pct: float
    #: Media sobre las licitaciones con importe; ``None`` si ninguna lo publica.
    importe_medio: float | None = None


class ProvinciaEntry(BaseModel):
    """Single provincia entry (aggregated over the full filtered dataset)."""

    provincia: str
    count: int
    importe: float


class GeoResult(BaseModel):
    """Combined geography response."""

    by_ccaa: list[GeoEntry] = Field(default_factory=list)
    by_provincia: list[ProvinciaEntry] = Field(default_factory=list)
    concentracion_top3: float = 0.0
    ccaa_mas_activa: str | None = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_geography(filters: GeoFilters) -> GeoResult:
    """Compute geographic distribution by CCAA; sin filtros, lo que dejó la ingesta."""
    if filters == GeoFilters():
        return GEOGRAFIA.obtener()
    return _calcular_geografia(filters)


def _calcular_geografia(filters: GeoFilters) -> GeoResult:
    log.info("analytics_geography_start", filters=filters.model_dump(exclude_none=True))
    repo_filters = to_repo_filters(filters)

    ccaa_rows = _repo.geography_by_ccaa(repo_filters)
    if not ccaa_rows:
        log.info("analytics_geography_done", entries=0)
        return GeoResult()

    total = sum(r["count"] for r in ccaa_rows)
    entries = [GeoEntry(**r, pct=r["count"] / total * 100) for r in ccaa_rows]

    # Agregación por provincia sobre TODO el dataset filtrado (antes el frontend
    # sumaba un sample de `licitaciones?limit=500` que ignoraba los filtros).
    by_provincia = [ProvinciaEntry(**r) for r in _repo.geography_by_provincia(repo_filters)]

    result = GeoResult(
        by_ccaa=entries,
        by_provincia=by_provincia,
        concentracion_top3=sum(e.pct for e in entries[:3]),
        ccaa_mas_activa=entries[0].ccaa,
    )
    log.info("analytics_geography_done", entries=len(entries))
    return result


GEOGRAFIA = Precalculo(
    "cm_geografia", TypeAdapter(GeoResult), lambda: _calcular_geografia(GeoFilters())
)
