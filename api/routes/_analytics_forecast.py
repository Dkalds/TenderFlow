"""Previsión de ``/analytics/forecast``: volumen, estacionalidad y re-licitaciones."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from api.cache_http import cache_response
from api.routes._analytics_deprecadas import (
    _RFC_2026_10,
    SUNSET_FORECAST_RETENDERING,
    _deprecada,
)
from api.routes.dual_auth import require_any_auth as require_analytics_auth
from services.analytics.forecast_svc import (
    VENTANA_ESTACIONALIDAD_MESES,
    EstacionalidadFilters,
    EstacionalidadOrganoResult,
    ForecastFilters,
    ForecastVolumeResult,
    RetenderingFilters,
    RetenderingResult,
    get_estacionalidad_organo,
    get_forecast_volume,
    get_retendering_forecast,
)
from shared.identity import Principal

router = APIRouter()


@router.get("/forecast/volume", response_model=ForecastVolumeResult)
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def forecast_volume_endpoint(
    months_ahead: int = Query(default=6, ge=1, le=24, description="Months to forecast"),
    metric: str = Query(default="count", description="Metric: count or sum"),
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    cpv: str | None = Query(
        default=None,
        max_length=10,
        pattern=r"^\d{8}(-\d)?$",
        description=(
            "Un CPV concreto (8 dígitos, dígito de control opcional), comparado por "
            "igualdad: el mismo valor que identifica cada serie de `/trends-cpv`. "
            "Sin él, la previsión es la del mercado entero. La respuesta lo devuelve "
            "en `cpv`."
        ),
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> ForecastVolumeResult:
    """Volume forecast using Holt-Winters / linear regression."""
    filters = ForecastFilters(
        months_ahead=months_ahead,
        metric=metric,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        cpv=cpv,
    )
    return get_forecast_volume(filters)


@router.get("/forecast/estacionalidad", response_model=EstacionalidadOrganoResult)
@cache_response(ttl=600, user_scoped=False)
def forecast_estacionalidad_organo(
    organo: str = Query(description="Órgano de contratación (nombre exacto)"),
    meses: int = Query(
        default=VENTANA_ESTACIONALIDAD_MESES,
        ge=12,
        le=120,
        description="Tamaño de la ventana en meses (por defecto 36)",
    ),
    hasta: date | None = Query(
        default=None, description="Ancla de la ventana (YYYY-MM-DD); por defecto hoy"
    ),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    _user: Principal = Depends(require_analytics_auth),
) -> EstacionalidadOrganoResult:
    """Calendario de compra de un órgano: publicaciones por mes del calendario.

    La respuesta declara su universo (ventana pedida, tramo cubierto, meses con
    publicaciones y total) y **no trae curva** cuando el tramo cubierto no llega
    a doce meses: ahí ``suficiente`` es ``false``, ``motivo`` explica por qué y
    ``meses`` viene vacío (ADR-014, el corte lo decide el servicio).

    ``meses`` no baja de 12 por la misma razón: pedir una ventana más corta que
    el ciclo que se quiere medir solo puede devolver "insuficiente".
    """
    return get_estacionalidad_organo(
        EstacionalidadFilters(
            organo=organo,
            meses=meses,
            hasta=hasta,
            ccaa=ccaa,
            tecnologia=tecnologia,
        )
    )


@router.get(
    "/forecast/retendering",
    response_model=RetenderingResult,
    deprecated=True,
    summary="[DEPRECADO 2027-02-01] Previsión de re-licitaciones",
    dependencies=[
        Depends(
            _deprecada(
                SUNSET_FORECAST_RETENDERING,
                rfc=_RFC_2026_10,
                successor="/api/v1/competitive/renovaciones",
            )
        )
    ],
)
@cache_response(ttl=600, cpu_bound=True, user_scoped=False)
def forecast_retendering(
    meses_anticipacion: int = Query(default=6, ge=1, le=24, description="Months anticipation"),
    solo_mantenimiento: bool = Query(default=True, description="Only maintenance contracts"),
    horizonte_dias: int = Query(default=365, ge=1, le=1825, description="Horizon in days"),
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    _user: Principal = Depends(require_analytics_auth),
) -> RetenderingResult:
    """Retendering forecast — contracts approaching end of term.

    .. deprecated:: 2026-07-20
       Sin consumidor en `web/` desde el rework de Pipeline & Alertas — el
       mismo ángulo ("contratos que vencen próximamente") lo cubre
       ``GET /competitive/renovaciones`` con un dataset más rico (incluye
       `riesgo_cambio` y opportunity score). Se mantiene el endpoint por
       compatibilidad de contrato público (retirarlo es breaking change,
       AGENTS.md §5). Apagado el 2027-02-01: ver
       docs/rfc/2026-10-23-rfc-retirada-campana-antigua-y-stream.md.
    """
    filters = RetenderingFilters(
        meses_anticipacion=meses_anticipacion,
        solo_mantenimiento=solo_mantenimiento,
        horizonte_dias=horizonte_dias,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
    )
    return get_retendering_forecast(filters)
