"""Analytics endpoints — exposes aggregated data for the web frontend.

These endpoints provide the analytical layer that the web frontend
consumes via server-side JSON responses.

``/analytics/resumen/*`` vive en ``_analytics_resumen.py``, ``/analytics/forecast/*``
en ``_analytics_forecast.py`` y la marca de ruta deprecada en
``_analytics_deprecadas.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from api.cache_http import cache_response
from api.cupo_busqueda import con_cupo_tras_la_cache
from api.routes import _analytics_forecast, _analytics_resumen
from api.routes._analytics_deprecadas import _DEPRECADA_D19
from api.routes._analytics_filtros import ImporteMax, Procedimiento, Provincia, Texto
from api.routes.dual_auth import require_any_auth as require_analytics_auth
from api.techo_analitica import techo_sentencia_analitica
from api.tenancy import alcanza_el_tablero, exigir_lectura_del_tablero, require_organization
from db.connection import lecturas_agrupadas
from services.analytics.compare import CompareFilters, CompareResult, get_compare_periods
from services.analytics.competitors import (
    CompetitorFilters,
    CompetitorResult,
    Orden,
    get_competitors,
)
from services.analytics.geography import GeoFilters, GeoResult, get_geography
from services.analytics.mercado import MercadoResult, get_mercado
from services.analytics.organo_detail import (
    OrganoDetailFilters,
    OrganoDetailResult,
    get_organo_detail,
)
from services.analytics.organos import OrganosFilters, OrganosResult, get_organos
from services.analytics.overview import OverviewFilters, OverviewResult, get_overview
from services.analytics.quality import QualityResult, get_quality
from services.analytics.scoring import ScoringFilters, ScoringResult, get_scoring
from services.analytics.tecnologias import (
    TecnologiaDetalleFilters,
    TecnologiaDetalleResult,
    TecnologiasFilters,
    TecnologiasResult,
    get_tecnologia_detalle,
    get_tecnologias,
)
from services.analytics.trends import (
    MAX_TREND_POINTS,
    TrendsFilters,
    TrendsResult,
    get_trends,
)
from services.analytics.trends_cpv import TrendsCpvFilters, TrendsCpvResult, get_trends_cpv
from services.analytics.utes import UTEFilters, UTEResult, get_utes
from services.analytics.vencimientos import (
    MAX_VENTANA_DIAS,
    VencimientosFilters,
    VencimientosResult,
    VentanaInvalida,
    get_vencimientos,
    validar_ventana,
)
from services.source_health import SourceFreshnessResult, get_source_freshness
from shared.identity import Principal

# El techo de sentencia de la analítica vale para toda la petición: ver
# `api/techo_analitica.py` (apagado mientras el setting valga 0).
router = APIRouter(
    prefix="/analytics",
    tags=["analytics"],
    dependencies=[Depends(techo_sentencia_analitica), Depends(con_cupo_tras_la_cache)],
)


@router.get("/overview", response_model=OverviewResult)
@cache_response(ttl=300, user_scoped=False)
def overview(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by estado"),
    q: Texto = None,
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: ImporteMax = None,
    provincia: Provincia = None,
    procedimiento: Procedimiento = None,
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    _user: Principal = Depends(require_analytics_auth),
) -> OverviewResult:
    """Return aggregated KPIs, breakdowns, and funnel data.

    `importe_max`, `provincia`, `procedimiento` (F1.1) y `solo_abiertas` tienen
    la semántica del listado (`GET /licitaciones`): el mismo filtro acota los
    KPIs y la tabla.
    """
    filters = OverviewFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        q=q,
        importe_min=importe_min,
        importe_max=importe_max,
        provincia=provincia,
        procedimiento=procedimiento,
        solo_abiertas=solo_abiertas,
    )
    return get_overview(filters)


@router.get("/trends", response_model=TrendsResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def trends(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by estado"),
    q: Texto = None,
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: ImporteMax = None,
    provincia: Provincia = None,
    procedimiento: Procedimiento = None,
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    group_by: Literal["month", "week", "day"] = Query(
        default="month",
        description=(
            "Frecuencia del roll-up de la serie: month (default), week o day. "
            "Es el mando que acota `series`, que escala con la LONGITUD DEL RANGO "
            "DE FECHAS y no con el número de licitaciones (day ≈ 1 punto/día, o "
            "sea ~3.650 puntos en 10 años; week ~1/7; month ~1/30). La respuesta "
            "declara en `group_by` la granularidad usada y en `serie_truncada` si "
            f"se alcanzó el techo de {MAX_TREND_POINTS} puntos."
        ),
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> TrendsResult:
    """Time series trends with heatmap and YoY deltas.

    ``series`` es lo único de esta respuesta que no está acotado por la
    cardinalidad de un ``GROUP BY``: crece con el rango de fechas pedido. Por
    eso el contrato aquí no es ``limit``/``offset`` (no hay "página siguiente"
    de una serie temporal) sino ``group_by`` como granularidad del roll-up, más
    un techo duro de puntos que la respuesta declara.
    """
    filters = TrendsFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        q=q,
        importe_min=importe_min,
        importe_max=importe_max,
        provincia=provincia,
        procedimiento=procedimiento,
        solo_abiertas=solo_abiertas,
        group_by=group_by,
    )
    return get_trends(filters)


@router.get(
    "/calendario/vencimientos",
    response_model=VencimientosResult,
    responses={422: {"description": "Ventana invertida o de más de 366 días"}},
)
@cache_response(ttl=300, user_scoped=False)
def calendario_vencimientos(
    desde: date = Query(description="Primer día de la ventana de cierre (YYYY-MM-DD)"),
    hasta: date = Query(
        description=(
            f"Último día de la ventana de cierre, incluido. Como mucho {MAX_VENTANA_DIAS} "
            "días después de `desde`: la serie tiene un punto por día."
        )
    ),
    fecha_desde: date | None = Query(default=None, description="Publicación desde (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="Publicación hasta (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, max_length=500, description="Filter by CCAA"),
    tecnologia: str | None = Query(
        default=None, max_length=500, description="Filter by tecnologia"
    ),
    estado: str | None = Query(default=None, max_length=200, description="Filter by estado"),
    q: str | None = Query(default=None, max_length=200, description="Free-text search"),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: ImporteMax = None,
    provincia: Provincia = None,
    procedimiento: Procedimiento = None,
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    _user: Principal = Depends(require_analytics_auth),
) -> VencimientosResult:
    """Cierres de plazo de presentación (`fecha_limite`) por día, con KPIs de cierre.

    Cada día cuenta exactamente las licitaciones que devuelve
    `GET /licitaciones?cierre_desde=D&cierre_hasta=D` con el mismo ámbito: es
    el listado al que enlaza el calendario. Los KPIs (`vencen_hoy`,
    `vencen_7d`, `vencen_resto_mes`, `en_plazo`) son relativos a hoy, no a la
    ventana.
    """
    try:
        validar_ventana(desde, hasta)
    except VentanaInvalida as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    filters = VencimientosFilters(
        desde=desde,
        hasta=hasta,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        q=q,
        importe_min=importe_min,
        importe_max=importe_max,
        provincia=provincia,
        procedimiento=procedimiento,
        solo_abiertas=solo_abiertas,
    )
    return get_vencimientos(filters)


@router.get("/mercado", response_model=MercadoResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def mercado(_user: Principal = Depends(require_analytics_auth)) -> MercadoResult:
    """Un año de licitaciones de tecnología contra el anterior, por tecnología y comunidad."""
    return get_mercado()


@router.get("/geography", response_model=GeoResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def geography(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    _user: Principal = Depends(require_analytics_auth),
) -> GeoResult:
    """Geographic distribution by CCAA."""
    filters = GeoFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tecnologia=tecnologia,
    )
    return get_geography(filters)


@router.get("/competitors", response_model=CompetitorResult)
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def competitors(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(
        default=None, description="Filter by the contract's CCAA, not the winner's headquarters"
    ),
    tecnologia: str | None = Query(default=None, description="Filter by technology"),
    estado: str | None = Query(default=None, description="Filter by tender status"),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    limit: int = Query(default=20, ge=1, le=500, description="Max competitors to return"),
    orden: Orden = Query(
        default="contratos",
        description="Ranking order, which is also what `limit` cuts by: 'contratos' or 'importe'",
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> CompetitorResult:
    """Competitor analysis — market share, HHI, bidder rankings."""
    filters = CompetitorFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        importe_min=importe_min,
        limit=limit,
        orden=orden,
    )
    return get_competitors(filters)


# El modo page-aligned puntúa una página del listado; el listado nunca pide más
# de 500 filas y `limit` ya está acotado ahí. Sin este tope, un CSV arbitrario
# se traducía en un `IN (...)` con tantos placeholders como ids llegaran y en un
# bucle de pandas sin cota — el mismo trabajo no acotado que tumbaba la API
# antes de recortar el universo puntuable.
_MAX_SCORING_IDS = 500


def _parse_scoring_ids(ids: str | None) -> list[str] | None:
    """CSV de ids → lista, o 422 si excede la cota."""
    if not ids:
        return None
    id_list = [i for i in ids.split(",") if i]
    if len(id_list) > _MAX_SCORING_IDS:
        raise HTTPException(
            status_code=422,
            detail=f"ids admite como maximo {_MAX_SCORING_IDS} elementos, llegaron {len(id_list)}",
        )
    return id_list


@router.get("/scoring", response_model=ScoringResult)
@cache_response(ttl=300, cpu_bound=True)
def scoring(
    min_score: int = Query(default=0, ge=0, le=100, description="Minimum score threshold"),
    limit: int = Query(default=50, ge=1, le=500, description="Max opportunities to return"),
    band: str | None = Query(
        default=None, description="Filter by band (Caliente|Atractiva|Tibia|Descarte)"
    ),
    tecnologia: str | None = Query(
        default=None,
        description="Filter by tecnologia (se aplica al universo, antes del top-N)",
    ),
    ids: str | None = Query(
        default=None,
        description=(
            "CSV de id_externo (maximo 500): puntua exactamente esas licitaciones "
            "(alineado a la pagina del listado), ignorando min_score/band/limit. "
            "tecnologia no filtra filas, pero si cuenta en la puntuacion."
        ),
    ),
    exclude_dismissed: bool = Query(
        default=False,
        description=(
            "Excluye del ranking las senales que el usuario descarto, antes de "
            "ordenar y cortar. Se ignora en modo ids."
        ),
    ),
    solo_elegibles: bool = Query(
        default=False,
        description=(
            "Excluye las licitaciones donde consta un impedimento comprobable "
            "(basado en acuerdo marco sin admisión o solvencia económica oficial "
            "por encima de la facturación declarada)."
        ),
    ),
    de_mis_alertas: bool = Query(
        default=False,
        description=(
            "Solo lo abierto y en plazo que casa con las reglas de alerta activas del "
            "usuario o compartidas con su organizacion y aun no tiene oportunidad en ella, "
            "este o no en su ambito de mercado. Se ignora en modo ids."
        ),
    ),
    exclude_con_oportunidad: bool = Query(
        default=False,
        description=(
            "Excluye del ranking las licitaciones que ya tienen oportunidad en la "
            "organizacion, en cualquier estado, antes de ordenar y cortar. Se ignora en modo ids."
        ),
    ),
    para_ti: bool = Query(
        default=False,
        description=(
            "Solo lo que encaja con el perfil del usuario: una de sus palabras o CPV, en sus "
            "comunidades y dentro de su importe. Se ignora en modo ids."
        ),
    ),
    _user: Principal = Depends(require_organization()),
    con_tablero: bool = Depends(alcanza_el_tablero),
) -> ScoringResult:
    """Opportunity scoring — ranked by commercial potential, or page-aligned by ids.

    Cuando el usuario tiene un perfil (Feature B), aplica sus pesos y keywords
    personalizados. Sin perfil, usa los settings globales.

    En modo top-N el universo son las oportunidades vivas (estado no terminal y
    plazo por vencer); ``tecnologia`` lo acota antes de ordenar y cortar, para
    que el top-N sea el de esa tecnología y no el global filtrado después.

    Una clave de API sin ``pursuits:read`` recibe el ranking sin la oportunidad ni la
    elegibilidad de cada fila, y los filtros que salen de ellas le responden 403.
    """
    if solo_elegibles or de_mis_alertas or exclude_con_oportunidad:
        exigir_lectura_del_tablero(_user)
    id_list = _parse_scoring_ids(ids)
    filters = ScoringFilters(
        min_score=min_score,
        limit=limit,
        band=band,
        tecnologia=tecnologia,
        ids=id_list,
        exclude_dismissed=exclude_dismissed,
        solo_elegibles=solo_elegibles,
        de_mis_alertas=de_mis_alertas,
        exclude_con_oportunidad=exclude_con_oportunidad,
        para_ti=para_ti,
    )
    # Hasta 16 lecturas seguidas: en una conexión son un viaje cada una y no tres.
    with lecturas_agrupadas():
        return get_scoring(
            filters,
            organization_id=int(_user["organization_id"]),
            user_id=int(_user["user_id"]),
            con_tablero=con_tablero,
        )


@router.get("/quality", response_model=QualityResult)
@cache_response(ttl=600, user_scoped=False)
def quality(
    _user: Principal = Depends(require_analytics_auth),
) -> QualityResult:
    """Data quality metrics — completeness and scrape freshness."""
    return get_quality()


@router.get(
    "/source-freshness",
    response_model=SourceFreshnessResult,
    summary="Frescura y SLA por fuente de ingesta",
)
# Sin caché, cada sondeo del panel de Ops (cada 5 min por pestaña) traía 50 000
# muestras de latencia a Python. Un minuto no tapa nada: la ingesta más rápida
# corre cada cuatro horas.
@cache_response(ttl=60, cpu_bound=True, user_scoped=False, servir_caducada=False)
def source_freshness(
    _user: Principal = Depends(require_analytics_auth),
) -> SourceFreshnessResult:
    """Hace visibles cursores atascados, runs fallidos y detección <24h."""
    return get_source_freshness()


@router.get("/organos", response_model=OrganosResult)
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def organos(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by tender status"),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    solo_abiertas: bool = Query(
        default=False, description="Solo licitaciones que siguen abiertas (no terminales)"
    ),
    q: str | None = Query(
        default=None,
        max_length=200,
        description="Búsqueda global por título, órgano o expediente",
    ),
    organo_q: str | None = Query(
        default=None,
        max_length=200,
        description="Filtro local por nombre de órgano (sin distinguir tildes)",
    ),
    limit: int = Query(default=50, ge=1, le=500, description="Max organos to return"),
    _user: Principal = Depends(require_analytics_auth),
) -> OrganosResult:
    """Ranking of contracting bodies by activity.

    Todos los filtros acotan el universo de licitaciones **antes** de agregar,
    así que ``total_organos``, ``importe_total`` y ``concentracion_top10``
    miden el ámbito pedido y no la tabla entera.

    ``q`` aplica la misma búsqueda global por título/órgano/expediente que el
    resto del producto. ``organo_q`` filtra el nombre del órgano dentro de ese
    universo. Los deep-links históricos ``?q=<órgano>`` siguen encontrándolo
    porque el órgano forma parte de la búsqueda global.
    """
    filters = OrganosFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        importe_min=importe_min,
        solo_abiertas=solo_abiertas,
        q=q,
        organo_q=organo_q,
        limit=limit,
    )
    return get_organos(filters)


@router.get("/tecnologias", response_model=TecnologiasResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def tecnologias(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    _user: Principal = Depends(require_analytics_auth),
) -> TecnologiasResult:
    """Technology distribution across licitaciones."""
    filters = TecnologiasFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
    )
    return get_tecnologias(filters)


@router.get("/tecnologias/detail", response_model=TecnologiaDetalleResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def tecnologias_detail(
    tecnologia: str = Query(description="Technology label to filter by"),
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    limit: int = Query(default=100, ge=1, le=500, description="Max tenders to return"),
    _user: Principal = Depends(require_analytics_auth),
) -> TecnologiaDetalleResult:
    """Top-N tenders for a single technology, with subset KPIs."""
    filters = TecnologiaDetalleFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        limit=limit,
    )
    return get_tecnologia_detalle(tecnologia, filters)


# El orden de registro es el de siempre: es el del OpenAPI publicado.
router.include_router(_analytics_resumen.router)
router.include_router(_analytics_forecast.router)


@router.get("/trends-cpv", response_model=TrendsCpvResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def trends_cpv(
    cpv: str | None = Query(default=None, description="Specific CPV to focus"),
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    top_n: int = Query(
        default=15,
        ge=1,
        le=50,
        description=(
            "Top N CPVs. Acota el número de series, no la longitud de cada una: "
            "el tamaño total es `top_n` x meses del rango."
        ),
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> TrendsCpvResult:
    """Per-CPV time series and rankings.

    Comparte con ``/trends`` el eje que crece con el rango de fechas, pero el
    mando de roll-up **no aplica igual**: aquí la serie ya es mensual y fija
    (``trends_cpv_series`` agrupa por ``substr(fecha_publicacion, 1, 7)`` en
    SQL), o sea que ya está en la granularidad más gruesa que este endpoint
    ofrece, y el otro eje —cuántos CPVs— sí está acotado por ``top_n`` (<=50).
    Exponer un ``group_by`` aquí exigiría tocar el SQL de
    ``db/repositories/aggregates.py``, que es donde vive (ADR-022); queda
    anotado para la ola que lo aborde en vez de duplicar el roll-up en Python.
    """
    filters = TrendsCpvFilters(
        cpv=cpv,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        top_n=top_n,
    )
    return get_trends_cpv(filters)


# ``:path`` porque hay nombres con barra, como «Concejalía de Hacienda/Contratación».
@router.get("/organos/{organo:path}", response_model=OrganoDetailResult)
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def organo_detail(
    organo: str,
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by tender status"),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    solo_abiertas: bool = Query(
        default=False, description="Solo licitaciones que siguen abiertas (no terminales)"
    ),
    como_ficha: bool = Query(
        default=False,
        description=(
            "Cuenta las mismas licitaciones que `/organos/ficha`: cualquier grafía del nombre, "
            "sin listas agregadas ni duplicados"
        ),
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> OrganoDetailResult:
    """Drill-down for a single contracting body.

    Acepta el mismo ámbito que el ranking del que se abre, y lo aplica tanto a
    las licitaciones del órgano como a sus adjudicaciones: los KPIs, el top de
    adjudicatarios, el lead-time y la estacionalidad miden todos el mismo
    subconjunto.
    """
    filters = OrganoDetailFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        importe_min=importe_min,
        solo_abiertas=solo_abiertas,
        como_ficha=como_ficha,
    )
    return get_organo_detail(organo, filters)


@router.get("/utes", response_model=UTEResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def utes(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    _user: Principal = Depends(require_analytics_auth),
) -> UTEResult:
    """UTE-specific analysis from adjudicaciones."""
    filters = UTEFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
    )
    return get_utes(filters)


@router.get(
    "/compare-periods",
    response_model=CompareResult,
    deprecated=True,
    summary="[DEPRECADO 2027-01-15] Comparación entre dos periodos",
    dependencies=[_DEPRECADA_D19],
)
@cache_response(ttl=300, user_scoped=False)
def compare_periods(
    range_a_desde: date = Query(description="Period A start date"),
    range_a_hasta: date = Query(description="Period A end date"),
    range_b_desde: date = Query(description="Period B start date"),
    range_b_hasta: date = Query(description="Period B end date"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    _user: Principal = Depends(require_analytics_auth),
) -> CompareResult:
    """Compare two time periods side-by-side."""
    filters = CompareFilters(
        range_a_desde=range_a_desde,
        range_a_hasta=range_a_hasta,
        range_b_desde=range_b_desde,
        range_b_hasta=range_b_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
    )
    return get_compare_periods(filters)
