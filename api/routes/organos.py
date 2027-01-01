"""Rutas /api/v1/organos — todos los órganos de contratación, se sigan o no.

La lista y el reparto no dependen de quién pregunta: qué órganos sigue el equipo lo
dice ``/cuentas``, y la pantalla los cruza por ``organo_norm``. La ficha sí, y por eso
no se guarda: trae la cuenta y las oportunidades de la organización.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.cache_http import cache_response
from api.concurrency import run_db
from api.cupo_busqueda import con_cupo_tras_la_cache
from api.pagination import PageParams, pagina
from api.routes._analytics_filtros import Texto
from api.routes.dual_auth import require_any_auth
from api.techo_analitica import techo_sentencia_analitica
from services.analytics.organos import OrganosFilters
from services.analytics.organos_lista import listar_organos, reparto_organos
from services.ficha_organo import ficha_organo
from shared.dto import FichaOrgano, OrdenOrganos, OrganoFila, Pagina, RepartoOrganos, SafeStr
from shared.identity import Principal

router = APIRouter(
    prefix="/organos",
    tags=["organos"],
    dependencies=[Depends(techo_sentencia_analitica), Depends(con_cupo_tras_la_cache)],
)


def _ambito(
    q: Texto = None,
    fecha_desde: date | None = Query(None, description="Publicadas desde (AAAA-MM-DD)"),
    fecha_hasta: date | None = Query(None, description="Publicadas hasta (AAAA-MM-DD)"),
    ccaa: str | None = Query(None, max_length=500, description="Comunidades, separadas por comas"),
    tecnologia: str | None = Query(
        None, max_length=500, description="Tecnologías, separadas por comas"
    ),
    estado: str | None = Query(None, max_length=200, description="Estados, separados por comas"),
    importe_min: float | None = Query(None, ge=0, description="Importe mínimo, en euros"),
    solo_abiertas: bool = Query(False, description="Solo licitaciones sin cerrar"),
) -> OrganosFilters:
    """El ámbito de ``/analytics/organos``: qué licitaciones cuentan."""
    return OrganosFilters(
        q=q,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        ccaa=ccaa,
        tecnologia=tecnologia,
        estado=estado,
        importe_min=importe_min,
        solo_abiertas=solo_abiertas,
    )


Ambito = Annotated[OrganosFilters, Depends(_ambito)]


@router.get("", response_model=Pagina[OrganoFila], summary="Todos los órganos, con sus cifras")
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def listar(
    ambito: Ambito,
    page: PageParams = Depends(pagina(50)),
    organo_q: str | None = Query(
        None, max_length=500, description="Parte del nombre del órgano, con o sin tildes"
    ),
    orden: OrdenOrganos = Query("licitaciones"),
    desc: bool = Query(True, description="De mayor a menor"),
    _user: Principal = Depends(require_any_auth),
) -> Pagina[OrganoFila]:
    """``total`` son los órganos del ámbito que casan con ``organo_q``."""
    return listar_organos(
        ambito.model_copy(update={"organo_q": organo_q}),
        orden=orden,
        desc=desc,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/reparto", response_model=RepartoOrganos, summary="Cuánto reúnen los diez primeros")
@cache_response(ttl=3600, cpu_bound=True, user_scoped=False, hasta_ingesta=True)
def reparto(ambito: Ambito, _user: Principal = Depends(require_any_auth)) -> RepartoOrganos:
    """La concentración del ámbito, por licitaciones y por importe."""
    return reparto_organos(ambito)


@router.get(
    "/ficha",
    summary="La ficha de un órgano, o del cliente entero si es de uno",
    responses={404: {"description": "Ningún órgano se llama así, o la cuenta no es tuya"}},
)
async def ficha(
    organo: SafeStr | None = Query(
        None,
        max_length=500,
        description="Nombre completo del órgano; las tildes y las mayúsculas dan igual",
    ),
    cuenta_id: int | None = Query(None, ge=1, description="En vez de ``organo``"),
    organization_id: int | None = Query(None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> FichaOrgano:
    """Cifras por órgano, plazos y vencimientos de los próximos 12 meses, y lo que tu equipo
    tiene con él. Se pide por ``organo`` o por ``cuenta_id``, uno de los dos."""
    if (organo is None) == (cuenta_id is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Pide la ficha por organo o por cuenta_id, uno de los dos.",
        )
    encontrada = await run_db(
        ficha_organo,
        int(ctx["user_id"]),
        organo=organo,
        cuenta_id=cuenta_id,
        organization_id=organization_id,
    )
    if encontrada is None:
        raise HTTPException(status_code=404, detail="Ningún órgano se llama así.")
    return encontrada
