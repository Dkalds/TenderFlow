"""Bloques de la pantalla Resumen: ``/analytics/resumen/*``."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from api.cache_http import cache_response
from api.concurrency import run_db
from api.routes._analytics_deprecadas import _DEPRECADA_D19
from api.routes.dual_auth import require_any_auth
from api.routes.dual_auth import require_any_auth as require_analytics_auth
from api.tenancy import resolve_organization_ctx
from db.connection import lecturas_agrupadas
from db.notifications import get_last_seen_ts, marcar_visita
from services.analytics.resumen import (
    AmbitoResumen,
    ResumenHoyFilters,
    ResumenHoyResult,
    ResumenNovedadesResult,
    SankeyFilters,
    SankeyResult,
    TimelineScatterFilters,
    TimelineScatterResult,
    TopLicitacionesFilters,
    TopLicitacionesResult,
    get_resumen_hoy,
    get_resumen_novedades_desde,
    get_sankey_flow,
    get_timeline_scatter,
    get_top_licitaciones,
)
from services.novedades import (
    NovedadesDesdeUltimaVisita,
    VisitaMarcada,
    corte_ultima_visita,
    desde_ultima_visita,
)
from shared.identity import Principal

router = APIRouter()


@router.get("/resumen/novedades", response_model=ResumenNovedadesResult)
async def resumen_novedades(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by estado"),
    q: str | None = Query(
        default=None, max_length=200, description="Free-text search (titulo, organo, id)"
    ),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: float | None = Query(
        default=None, ge=0, description="Importe de licitación máximo, en euros (inclusive)"
    ),
    provincia: str | None = Query(
        default=None, max_length=200, description="Provincia (multi-valor, separadas por comas)"
    ),
    procedimiento: str | None = Query(
        default=None,
        max_length=100,
        description="Código CODICE de procedimiento (multi-valor); se compara normalizado",
    ),
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    ctx: Principal = Depends(require_analytics_auth),
) -> ResumenNovedadesResult:
    """Licitaciones publicadas desde tu última visita, en el ámbito pedido.

    La última visita es la misma que la de `/resumen/desde-mi-ultima-visita`
    —la marca de `notification_reads`, con el mismo tope de 14 días—, así que
    `desde` coincide con el de esa banda y «marcar todo como visto» mueve las
    dos. Sin última visita, el corte es el tope.

    Acepta el ámbito entero de la barra de filtros, como `/resumen/hoy`: es la
    cifra de «Nuevas» de la banda «Mercado abierto». Sin filtros, el mercado
    entero.

    **No se cachea**, por lo mismo que aquella: el corte se mueve con cada
    lectura y con cada «marcar todo como visto».
    """

    def _trabajo() -> ResumenNovedadesResult:
        ambito = AmbitoResumen(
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
        last_seen = get_last_seen_ts(user_id=int(ctx["user_id"]))
        desde, _recortada = corte_ultima_visita(last_seen)
        return get_resumen_novedades_desde(desde.isoformat(), ambito)

    return await run_db(_trabajo)


@router.get(
    "/resumen/desde-mi-ultima-visita",
    summary="Diff personal: qué cambió en lo que sigues y en el pipeline de tu equipo",
    responses={403: {"description": "Sin membresía en la organización pedida"}},
)
async def resumen_desde_ultima_visita(
    organization_id: int | None = Query(default=None, ge=1),
    limit: int = Query(40, ge=1, le=100),
    ctx: Principal = Depends(require_any_auth),
) -> NovedadesDesdeUltimaVisita:
    """F5.4 — lo que ha pasado desde la última vez.

    **No se cachea.** Es un diff por usuario y por marca temporal: dos
    peticiones del mismo usuario con un minuto de diferencia son dos
    respuestas distintas, y cachearlas sería enseñarle novedades que ya vio o
    esconderle las que acaban de llegar.

    Cero ítems devuelve la banda igualmente, con `items` vacío: la UI dice
    «sin novedades desde el jueves», que confirma que el producto estaba
    mirando. Una banda ausente se lee como que la pieza está rota.
    """

    # La banda del equipo se lee del ledger con `WHERE e.organization_id = %s`,
    # así que la organización se resuelve contra la membresía del usuario en
    # vez de creerle a la query. `None` significa «sólo lo mío», no «la
    # organización por defecto», y por eso no se resuelve nada en ese caso.
    resuelta: int | None = None
    if organization_id is not None:
        ambito = await resolve_organization_ctx(ctx, organization_id)
        resuelta = int(ambito["organization_id"])

    def _trabajo() -> NovedadesDesdeUltimaVisita:
        user_id = int(ctx["user_id"])
        with lecturas_agrupadas():
            return desde_ultima_visita(
                user_id=user_id,
                last_seen=get_last_seen_ts(user_id=user_id),
                organization_id=resuelta,
                limit=limit,
            )

    return await run_db(_trabajo)


@router.post(
    "/resumen/desde-mi-ultima-visita/visto",
    summary="Marcar todo como visto: la última visita pasa a ser ahora",
)
async def resumen_marcar_visto(
    ctx: Principal = Depends(require_any_auth),
) -> VisitaMarcada:
    """F5.4 — «marcar todo como visto» en la banda del Resumen.

    La última visita es la lectura más reciente de la campana, y hasta ahora
    solo avanzaba leyendo notificaciones concretas. Esto la mueve a ahora sin
    tocar ninguna: la siguiente lectura de la banda empieza aquí. Es personal
    —la marca es del principal, nunca de un parámetro— y no depende de la
    organización, igual que la marca que lee el GET.
    """

    def _trabajo() -> VisitaMarcada:
        visto_en = marcar_visita(user_id=int(ctx["user_id"]))
        return VisitaMarcada(visto_en=visto_en)

    return await run_db(_trabajo)


@router.get("/resumen/hoy", response_model=ResumenHoyResult)
@cache_response(ttl=120, user_scoped=False)
def resumen_hoy(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by estado"),
    q: str | None = Query(
        default=None, max_length=200, description="Free-text search (titulo, organo, id)"
    ),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: float | None = Query(
        default=None, ge=0, description="Importe de licitación máximo, en euros (inclusive)"
    ),
    provincia: str | None = Query(
        default=None, max_length=200, description="Provincia (multi-valor, separadas por comas)"
    ),
    procedimiento: str | None = Query(
        default=None,
        max_length=100,
        description="Código CODICE de procedimiento (multi-valor); se compara normalizado",
    ),
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    _user: Principal = Depends(require_analytics_auth),
) -> ResumenHoyResult:
    """Para hoy — calientes, vencimientos, nuevas.

    Acepta el ámbito entero de la barra de filtros, con la semántica del
    listado (`GET /licitaciones`): la tarjeta y el listado que abre miden lo
    mismo. `vencen_48h` cuenta solo las abiertas, e `importe_p75` es el umbral
    del ámbito con el que se contó `calientes`.
    """
    filters = ResumenHoyFilters(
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
    return get_resumen_hoy(filters)


@router.get("/resumen/timeline", response_model=TimelineScatterResult)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
def resumen_timeline(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    estado: str | None = Query(default=None, description="Filter by estado"),
    q: str | None = Query(
        default=None, max_length=200, description="Free-text search (titulo, organo, id)"
    ),
    importe_min: float | None = Query(default=None, ge=0, description="Min tender budget (EUR)"),
    importe_max: float | None = Query(
        default=None, ge=0, description="Importe de licitación máximo, en euros (inclusive)"
    ),
    provincia: str | None = Query(
        default=None, max_length=200, description="Provincia (multi-valor, separadas por comas)"
    ),
    procedimiento: str | None = Query(
        default=None,
        max_length=100,
        description="Código CODICE de procedimiento (multi-valor); se compara normalizado",
    ),
    solo_abiertas: bool = Query(default=False, description="Sólo las que siguen abiertas"),
    muestra: bool = Query(
        default=False,
        description=(
            "Reparte las filas por toda la ventana (muestra sistemática) en vez "
            "de devolver las más recientes. Lo pide la nube de puntos del "
            "Resumen: sin esto, las 1.000 más recientes de una ventana de 30 "
            "días son 48 horas de datos. La tabla de últimas publicaciones "
            "necesita el orden contrario, así que el reparto es opt-in."
        ),
    ),
    _user: Principal = Depends(require_analytics_auth),
) -> TimelineScatterResult:
    """Scatter data for timeline visualization."""
    filters = TimelineScatterFilters(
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
        muestrear=muestra,
    )
    return get_timeline_scatter(filters)


@router.get(
    "/resumen/sankey",
    response_model=SankeyResult,
    deprecated=True,
    summary="[DEPRECADO 2027-01-15] Flujo Sankey del resumen",
    dependencies=[_DEPRECADA_D19],
)
@cache_response(ttl=300, user_scoped=False)
def resumen_sankey(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    _user: Principal = Depends(require_analytics_auth),
) -> SankeyResult:
    """Sankey flow: tipo_contrato → estado."""
    filters = SankeyFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
    )
    return get_sankey_flow(filters)


@router.get(
    "/resumen/top",
    response_model=TopLicitacionesResult,
    deprecated=True,
    summary="[DEPRECADO 2027-01-15] Top de licitaciones del resumen",
    dependencies=[_DEPRECADA_D19],
)
@cache_response(ttl=300, user_scoped=False)
def resumen_top(
    fecha_desde: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    fecha_hasta: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    ccaa: str | None = Query(default=None, description="Filter by CCAA"),
    tecnologia: str | None = Query(default=None, description="Filter by tecnologia"),
    n: int = Query(default=10, ge=1, le=100, description="Number of top licitaciones"),
    _user: Principal = Depends(require_analytics_auth),
) -> TopLicitacionesResult:
    """Top N licitaciones by importe."""
    filters = TopLicitacionesFilters(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        n=n,
    )
    return get_top_licitaciones(filters)
