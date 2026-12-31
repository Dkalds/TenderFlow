"""Trends CPV analytics — per-CPV time series.

Agrega en Postgres vía :class:`AggregateRepository` (ADR-023); hasta 2026-08
cargaba la tabla completa a pandas en el proceso API — bloqueado en Render por
el cortacircuitos full-table, que dejaba el endpoint vacío en producción.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.aggregates import AggregateRepository
from observability.logging import get_logger
from services.analytics._comun import to_repo_filters
from services.classification import CPV_NAMES
from services.precalculo import Precalculo

log = get_logger(__name__)

_repo = AggregateRepository()


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class TrendsCpvFilters(BaseModel):
    cpv: str | None = None
    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    ccaa: str | None = None
    tecnologia: str | None = None
    top_n: int = 15


class CpvSeriesPoint(BaseModel):
    period: str
    count: int
    importe: float


class CpvSeries(BaseModel):
    cpv: str
    #: Nombre oficial del código, sin repetirlo delante. Fuera del vocabulario es el
    #: propio código: el nombre de la familia lo presentaría como el exacto.
    label: str
    series: list[CpvSeriesPoint] = Field(default_factory=list)


class CpvImporteRank(BaseModel):
    cpv: str
    importe_total: float
    count: int


class CpvSummary(BaseModel):
    total_cpvs: int = 0
    periodo_inicio: str | None = None
    periodo_fin: str | None = None


class TrendsCpvResult(BaseModel):
    series_by_cpv: list[CpvSeries] = Field(default_factory=list)
    top_cpv_by_importe: list[CpvImporteRank] = Field(default_factory=list)
    summary: CpvSummary = Field(default_factory=CpvSummary)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_trends_cpv(filters: TrendsCpvFilters) -> TrendsCpvResult:
    """Per-CPV time series and rankings; sin filtros, lo que dejó la ingesta."""
    if filters == TrendsCpvFilters():
        return TENDENCIAS_CPV.obtener()
    return _calcular_tendencias_cpv(filters)


def _calcular_tendencias_cpv(filters: TrendsCpvFilters) -> TrendsCpvResult:
    log.info("analytics_trends_cpv_start", filters=filters.model_dump(exclude_none=True))
    filas = _repo.trends_cpv_series(to_repo_filters(filters), top_n=filters.top_n)
    if not filas:
        return TrendsCpvResult()

    by_cpv: dict[str, CpvSeries] = {}
    ranking: dict[str, CpvImporteRank] = {}
    for r in filas:
        cpv = r["cpv"]
        # Ocho cifras: la fuente publica el código con y sin dígito de control.
        label = CPV_NAMES.get(cpv[:8], cpv)
        by_cpv.setdefault(cpv, CpvSeries(cpv=cpv, label=label)).series.append(
            CpvSeriesPoint(period=r["mes"], count=r["count"], importe=float(r["importe"]))
        )
        ranking[cpv] = CpvImporteRank(
            cpv=cpv, importe_total=float(r["cpv_importe"]), count=int(r["cpv_count"])
        )
    log.info("analytics_trends_cpv_done", cpvs=len(by_cpv))
    return TrendsCpvResult(
        series_by_cpv=list(by_cpv.values()),
        top_cpv_by_importe=sorted(ranking.values(), key=lambda r: (-r.importe_total, r.cpv)),
        summary=CpvSummary(
            total_cpvs=filas[0]["n_cpv"],
            periodo_inicio=filas[0]["mes_min"],
            periodo_fin=filas[0]["mes_max"],
        ),
    )


TENDENCIAS_CPV = Precalculo(
    "cm_trends_cpv_v2",
    TypeAdapter(TrendsCpvResult),
    lambda: _calcular_tendencias_cpv(TrendsCpvFilters()),
)
