"""Rutas /api/v1/competitive — inteligencia competitiva (Fase 2).

Renovaciones (contratos que vencen), análisis de bajas, cuota de mercado,
concentración HHI, perfil de competidor y watchlist por empresa.

Caché de los agregados globales
-------------------------------
Renovaciones, bajas, cuota y HHI agregan ``adjudicaciones`` enteras y se
recalculaban en cada petición, aunque su resultado no depende de quién
pregunta: solo de los filtros. Se cachean igual que la analítica global de
``/analytics/*`` (``/analytics/competitors`` es la hermana directa): una
entrada compartida por todos los usuarios (``user_scoped=False``) con los
filtros en la clave, que vale hasta la siguiente ingesta (``hasta_ingesta``) y
como mucho una hora. Las dos de renovaciones se quedan en 300 s: cuentan los
días que faltan desde hoy, y con una hora enseñarían los de ayer pasada la
medianoche. La autenticación (``_ctx``) se sigue resolviendo antes de mirar la
caché; solo queda fuera de la clave. El perfil de una empresa tampoco depende
de quién pregunta y se cachea igual.

Los movimientos de las vigiladas sí dependen de la cuenta: su entrada lleva el
usuario y la organización en la clave, y vigilar o dejar de vigilar borra las
de toda la organización. El resto de lo que depende del usuario (watchlist,
batallas, socios) no se cachea aquí.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from api.cache_http import cache_response
from api.concurrency import run_db
from api.cupo_busqueda import con_cupo_de_busqueda, con_cupo_tras_la_cache
from api.pagination import MAX_OFFSET, PageParams, pagina
from api.routes._cabeceras import IdempotencyKeyConRespuesta
from api.routes.dual_auth import require_any_auth
from api.techo_analitica import techo_sentencia_analitica
from api.tenancy import require_organization, resolve_organization_ctx
from db.idempotency import cached_response, store_response
from db.idempotency import scope as idem_scope
from db.repositories.mercado import cuota_mercado
from db.repositories.renovaciones import HORIZONTE_RENOVACIONES_MAX_MESES
from db.watchlist_empresas import (
    WatchlistEmpresaEntry,
    add_entry,
    list_entries,
    movimientos_vigiladas,
    remove_entry,
)
from observability.logging import get_logger
from services.competitive.bajas import baja_de_referencia, bajas_agregadas
from services.competitive.batallas import BatallasContraMi, batallas_de_usuario
from services.competitive.mercado import (
    hhi_por_segmento,
    listar_adjudicaciones_empresa,
    metric_scope,
    perfil_empresa,
)
from services.competitive.movimientos import MovimientosVigiladasResult, construir_movimientos
from services.competitive.renovaciones import (
    FiltrosRenovaciones,
    Orden,
    RenovacionesResult,
    RenovacionesResumenResult,
    cartera_en_juego,
    listado_renovaciones,
)
from services.competitive.socios import SugerenciaSocios, socios_del_segmento
from services.segmento_renovaciones import Segmento
from shared.cache import ainvalidate_organization_scoped
from shared.dto import (
    MAX_PAGE_LIMIT,
    CompetitiveCompanyAwardsDTO,
    CompetitiveCompanyProfileDTO,
)
from shared.identity import Principal
from shared.metric_scope import MetricScope

log = get_logger(__name__)

# El techo de sentencia de la analítica vale para toda la petición: ver
# `api/techo_analitica.py` (apagado mientras el setting valga 0).
router = APIRouter(
    prefix="/competitive",
    tags=["competitive"],
    dependencies=[Depends(techo_sentencia_analitica), Depends(con_cupo_tras_la_cache)],
)


def _split_filter(value: str | None) -> list[str] | None:
    items = [item.strip() for item in (value or "").split(",") if item.strip()]
    return items or None


def _split_int_filter(value: str | None) -> list[int] | None:
    items = _split_filter(value)
    if not items:
        return None
    try:
        return [int(item) for item in items]
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="empresa_ids debe ser una lista de IDs numéricos separados por comas.",
        ) from exc


# ── Renovaciones ──────────────────────────────────────────────────────────


def _segmento(
    q: str | None = Query(
        None, max_length=200, description="Palabras del anuncio o del órgano; casan todas"
    ),
    ccaa: str | None = Query(None, max_length=500, description="CCAA separadas por comas"),
    tecnologia: str | None = Query(
        None,
        max_length=200,
        description="Tecnología(s) separadas por comas (filtro global)",
    ),
    provincia: str | None = Query(
        None, max_length=200, description="Provincias separadas por comas"
    ),
    procedimiento: str | None = Query(
        None, max_length=100, description="Códigos CODICE de procedimiento separados por comas"
    ),
    cpv: str | None = Query(None, max_length=20, description="Prefijo CPV"),
    organo: str | None = Query(None, max_length=300, description="Órgano de contratación"),
    tipo_contrato: str | None = Query(None, max_length=50),
    min_importe: float | None = Query(
        None, ge=0, description="Importe de adjudicación mínimo, sin IVA"
    ),
    max_importe: float | None = Query(
        None, ge=0, description="Importe de adjudicación máximo, sin IVA"
    ),
) -> Segmento:
    """Los filtros de las dos rutas: los criterios de una regla de seguimiento."""

    def _uno(valor: str | None) -> str | None:
        return (valor or "").strip() or None

    return Segmento(
        q=_uno(q),
        cpv=_uno(cpv),
        organo=_uno(organo),
        tipo_contrato=_uno(tipo_contrato),
        ccaas=tuple(_split_filter(ccaa) or ()),
        tecnologias=tuple(_split_filter(tecnologia) or ()),
        provincias=tuple(_split_filter(provincia) or ()),
        procedimientos=tuple(_split_filter(procedimiento) or ()),
        min_importe=min_importe,
        max_importe=max_importe,
    )


@router.get("/renovaciones", summary="Contratos que vencen próximamente")
@cache_response(ttl=300, user_scoped=False)
async def get_renovaciones(
    # El tope es el mismo horizonte que puntúa el batch de retención: más allá,
    # `riesgo_cambio` saldría NULL y el orden «score» los mandaría al fondo.
    months: int = Query(
        6, ge=1, le=HORIZONTE_RENOVACIONES_MAX_MESES, description="Horizonte en meses"
    ),
    empresa_id: int | None = Query(None),
    empresa_ids: str | None = Query(
        None,
        max_length=1000,
        description="Todas las identidades de una misma empresa, separadas por comas",
    ),
    segmento: Segmento = Depends(_segmento),
    en_prorroga: bool = Query(
        False,
        description=(
            "Añade los contratos que ya acabaron y cuya prórroga puede seguir viva, según "
            "el valor estimado del anuncio. Llegan con `dias_restantes` negativo."
        ),
    ),
    order_by: Orden = Query(
        "fecha",
        description=(
            "Orden del listado: 'fecha' (vencimiento más próximo primero), "
            "'score' (oportunidad = riesgo x importe x urgencia, descendente), "
            "'importe' (los contratos más grandes primero) o 'concurso' (lo que antes se "
            "espera que vuelva a licitarse, con los concursos ya abiertos delante). "
            "Salvo con 'fecha', el `limit` recorta el top-N real del dataset."
        ),
    ),
    # C8.5: el tope pasa de 1000 a MAX_PAGE_LIMIT (500). Es un estrechamiento
    # deliberado del contrato público —un cliente que pidiera 800 recibe ahora
    # 422— y por eso va etiquetado `api-breaking`. El motivo por el que esta
    # ruta pedía 1000 desapareció cuando `order_by=score` empezó a ordenar en
    # servidor: el front pide 200 y recibe el top-N real, no una muestra.
    limit: int = Query(200, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    _ctx: Principal = Depends(require_any_auth),
) -> RenovacionesResult:
    """Pipeline de renovaciones: cada fila es un contrato-adjudicatario con
    fecha de fin efectiva (explícita o calculada con la duración CODICE) y, si hay
    muestra, entre qué fechas se espera su concurso siguiente o cuál es si ya salió."""
    filtros = FiltrosRenovaciones(
        **asdict(segmento),
        months=months,
        empresa_id=empresa_id,
        empresa_ids=tuple(_split_int_filter(empresa_ids) or ()),
        en_prorroga=en_prorroga,
        order_by=order_by,
        limit=limit,
        offset=offset,
    )
    return await run_db(listado_renovaciones, filtros)


@router.get("/renovaciones/resumen", summary="Cartera en juego por empresa")
@cache_response(ttl=300, user_scoped=False)
async def get_renovaciones_resumen(
    months: int = Query(12, ge=1, le=HORIZONTE_RENOVACIONES_MAX_MESES),
    segmento: Segmento = Depends(_segmento),
    _ctx: Principal = Depends(require_any_auth),
) -> RenovacionesResumenResult:
    """La cartera por empresa y los totales, con los mismos filtros que el listado."""
    return await run_db(cartera_en_juego, months=months, segmento=segmento)


# ── Bajas ─────────────────────────────────────────────────────────────────


# ── DTOs del contrato (campos sin default: la query siempre trae la clave) ──


class BajaAgregada(BaseModel):
    """Baja media por grupo (empresa/órgano/CPV/CCAA)."""

    # Solo el group_by=empresa lleva id del maestro — clave condicional.
    grupo_id: int | None = None
    grupo: str | None
    contratos: int
    baja_media_pct: float | None
    baja_min_pct: float | None
    baja_max_pct: float | None
    importe_total: float
    ofertas_medias: float | None


class BajasResult(BaseModel):
    items: list[BajaAgregada]
    group_by: str
    # C1.1 / ADR-032 — sobre qué base de importe se calcularon estas bajas.
    #
    # `sin_iva`: solo filas con base sin IVA declarada.
    # `mixta`: se excluyó lo que se sabe que lleva IVA, pero el histórico
    #          anterior a `v113` sigue dentro porque su base no se puede
    #          determinar sin volver a parsear el CODICE original.
    #
    # Una baja es `(presupuesto - adjudicado) / presupuesto`: mezclar bases
    # hace que una baja del 21 % pueda ser exactamente el IVA. Publicar la
    # cifra sin decir su base es publicar un número no interpretable.
    base: str


class BajaReferencia(BaseModel):
    """Baja media y rango del segmento pedido (órgano y/o prefijo CPV)."""

    contratos: int | None = None
    baja_media_pct: float | None = None
    baja_min_pct: float | None = None
    baja_max_pct: float | None = None
    ofertas_medias: float | None = None
    organo: str | None
    cpv_prefix: str | None
    #: Base de importe usada. Ver `BajasResult.base`.
    base: str


class CuotaEmpresa(BaseModel):
    empresa_id: int | None
    empresa: str | None
    es_ute: int
    contratos: int
    importe: float
    ofertas_medias: float | None
    cuota_pct: float | None


class CuotaResult(BaseModel):
    items: list[CuotaEmpresa]
    scope: MetricScope


class HhiSegmento(BaseModel):
    segmento: str | None
    empresas: int
    importe_total: float
    contratos: int
    hhi: float | None


class HhiResult(BaseModel):
    items: list[HhiSegmento]
    segment_by: str
    scope: MetricScope


class WatchlistEmpresaItem(BaseModel):
    """Empresa vigilada, con nombre canónico del maestro."""

    id: int
    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    email: str | None
    frequency: str | None
    created_at: str | None
    last_notified_at: str | None
    organization_id: int | None
    visibility: str | None


class WatchlistEmpresasResult(BaseModel):
    items: list[WatchlistEmpresaItem]


class WatchlistEmpresaStatus(BaseModel):
    """Alta/baja de vigilancia; ``id`` solo cuando se creó una entrada nueva."""

    status: str
    empresa_id: int
    id: int | None = None


@router.get("/bajas", summary="Baja media por empresa, órgano, CPV o CCAA")
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_bajas(
    group_by: str = Query("empresa", pattern="^(empresa|organo|cpv|ccaa)$"),
    min_contratos: int = Query(3, ge=1, le=100),
    cpv: str | None = Query(None, max_length=8, description="Prefijo CPV"),
    ccaa: str | None = Query(
        None, max_length=500, description="CCAA; varias separadas por comas, como la barra global"
    ),
    fecha_desde: date | None = Query(
        None, description="Adjudicadas desde (YYYY-MM-DD, incluida). Eje: fecha de adjudicación."
    ),
    fecha_hasta: date | None = Query(
        None, description="Adjudicadas hasta (YYYY-MM-DD, incluida). Eje: fecha de adjudicación."
    ),
    importe_min: float | None = Query(
        None, ge=0, description="Presupuesto mínimo de la licitación (EUR)"
    ),
    limit: int = Query(100, ge=1, le=500),
    solo_base_declarada: bool = Query(
        False,
        description=(
            "Solo filas con base de importe sin IVA declarada. Devuelve `base: "
            '"sin_iva"` y hoy pocas filas: la columna se puebla con la '
            "re-ingesta, no con la migración. Por defecto se excluye lo que se "
            'sabe que lleva IVA y se declara `base: "mixta"`.'
        ),
    ),
    _ctx: Principal = Depends(require_any_auth),
) -> BajasResult:
    items, base = await run_db(
        bajas_agregadas,
        group_by=group_by,
        min_contratos=min_contratos,
        cpv_prefix=cpv,
        ccaa=ccaa,
        limit=limit,
        solo_base_declarada=solo_base_declarada,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        importe_min=importe_min,
    )
    return BajasResult(items=[BajaAgregada(**item) for item in items], group_by=group_by, base=base)


@router.get("/bajas/referencia", summary="Baja de referencia para un segmento")
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_baja_referencia(
    organo: str | None = Query(None, max_length=300),
    cpv: str | None = Query(None, max_length=8),
    solo_base_declarada: bool = Query(
        False, description="Ver el mismo parámetro en `/competitive/bajas`."
    ),
    _ctx: Principal = Depends(require_any_auth),
) -> BajaReferencia:
    """'¿Cuánto hay que bajar para ganar en este órgano/CPV?'

    La respuesta declara en `base` sobre qué población de importes se calculó
    (C1.1): sin ese dato, «la baja media es del 14 %» no se puede interpretar.
    """
    return BajaReferencia(
        **await run_db(
            baja_de_referencia,
            organo=organo,
            cpv_prefix=cpv,
            solo_base_declarada=solo_base_declarada,
        )
    )


# ── Mercado ───────────────────────────────────────────────────────────────


@router.get("/cuota", summary="Cuota de mercado por empresa")
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_cuota(
    cpv: str | None = Query(None, max_length=8),
    ccaa: str | None = Query(None, max_length=50),
    desde: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(50, ge=1, le=500),
    _ctx: Principal = Depends(require_any_auth),
) -> CuotaResult:
    items = await run_db(cuota_mercado, cpv_prefix=cpv, ccaa=ccaa, desde=desde, limit=limit)
    scope = await run_db(metric_scope, cpv_prefix=cpv, ccaa=ccaa, desde=desde)
    return CuotaResult(items=[CuotaEmpresa(**item) for item in items], scope=scope)


@router.get("/hhi", summary="Concentración HHI por segmento")
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_hhi(
    segment_by: str = Query("cpv", pattern="^(cpv|ccaa|organo|tecnologia)$"),
    min_contratos: int = Query(5, ge=1, le=100),
    _ctx: Principal = Depends(require_any_auth),
) -> HhiResult:
    items, scope = await run_db(
        hhi_por_segmento, segment_by=segment_by, min_contratos=min_contratos
    )
    return HhiResult(
        items=[HhiSegmento(**item) for item in items], segment_by=segment_by, scope=scope
    )


@router.get(
    "/empresas/{empresa_id}/perfil",
    response_model=CompetitiveCompanyProfileDTO,
    summary="Dossier competitivo de una empresa",
)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_perfil(
    empresa_id: int,
    empresa_ids: str | None = Query(
        None,
        max_length=500,
        description="IDs adicionales del grupo (separados por comas) para agregar el dossier",
    ),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    cpv: str | None = Query(None, max_length=8),
    ccaa: str | None = Query(None, max_length=500),
    tecnologia: str | None = Query(None, max_length=500),
    importe_min: float | None = Query(None, ge=0),
    _ctx: Principal = Depends(require_any_auth),
) -> CompetitiveCompanyProfileDTO:
    perfil = await run_db(
        perfil_empresa,
        empresa_id,
        empresa_ids=_split_int_filter(empresa_ids),
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv,
        ccaas=_split_filter(ccaa),
        tecnologias=_split_filter(tecnologia),
        importe_min=importe_min,
    )
    if not perfil.pop("_exists", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Empresa no encontrada.",
        )
    return CompetitiveCompanyProfileDTO.model_validate(perfil)


@router.get(
    "/empresas/{empresa_id}/adjudicaciones",
    dependencies=[Depends(con_cupo_de_busqueda)],  # No pasa por la caché.
    response_model=CompetitiveCompanyAwardsDTO,
    summary="Adjudicaciones paginadas de una empresa",
)
async def get_adjudicaciones_empresa(
    empresa_id: int,
    empresa_ids: str | None = Query(
        None,
        max_length=500,
        description="IDs adicionales del grupo (separados por comas) para agregar el listado",
    ),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    cpv: str | None = Query(None, max_length=8),
    ccaa: str | None = Query(None, max_length=500),
    tecnologia: str | None = Query(None, max_length=500),
    importe_min: float | None = Query(None, ge=0),
    q: str | None = Query(None, max_length=200),
    organo: str | None = Query(None, max_length=300),
    sort: str = Query(
        "fecha_desc",
        pattern="^(fecha_desc|fecha_asc|importe_desc|importe_asc)$",
    ),
    page: PageParams = Depends(pagina(25)),
    _ctx: Principal = Depends(require_any_auth),
) -> dict[str, object]:
    return await run_db(
        listar_adjudicaciones_empresa,
        empresa_id,
        empresa_ids=_split_int_filter(empresa_ids),
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv,
        ccaas=_split_filter(ccaa),
        tecnologias=_split_filter(tecnologia),
        importe_min=importe_min,
        q=q,
        organo=organo,
        sort=sort,
        limit=page.limit,
        offset=page.offset,
    )


# ── Watchlist por empresa ─────────────────────────────────────────────────


class WatchlistEmpresaRequest(BaseModel):
    empresa_id: int = Field(..., ge=1)
    email: str | None = Field(
        None,
        max_length=200,
        description=(
            "Obsoleto: las alertas van siempre al correo de la cuenta. Si se manda, "
            "tiene que ser ese mismo correo (422 si no)."
        ),
    )
    frequency: str = Field("daily", pattern="^(immediate|daily|weekly)$")
    organization_id: int | None = Field(default=None, ge=1)
    visibility: str = Field(default="private", pattern="^(private|organization)$")


@router.get(
    "/partners",
    summary="Empresas con las que ir a una UTE en este segmento, y por qué",
    responses={401: {"description": "Autenticación inválida"}},
)
async def get_partners(
    cpv: str | None = Query(
        None,
        max_length=8,
        pattern=r"^\d{2,8}$",
        description="CPV del segmento, por prefijo (sólo dígitos)",
    ),
    ccaa: str | None = Query(
        None, max_length=100, description="Comunidad de los contratos, no la sede de la empresa"
    ),
    limit: int = Query(10, ge=1, le=50),
    ctx: Principal = Depends(require_any_auth),
) -> SugerenciaSocios:
    """F3.3 — el primer consumidor de `services/partners.py`.

    Devuelve 200 con `sin_resultados` cuando no hay base suficiente, en vez de
    rellenar con las empresas más grandes del corpus: una sugerencia de socio
    sin motivo es sólo un nombre, y el usuario va a llamar por teléfono a
    quien salga aquí.

    El `LIMIT` de la carga lo pone el repositorio (`LIMITE_COMPETIDORES`), que
    es la regla del escáner AST: ninguna consulta de esta familia trae el
    histórico entero.
    """

    # Consulta **y** agregación en el mismo `run_db`: el ranking de
    # `suggest_partners` es pandas sobre miles de filas, y hacerlo aquí
    # bloquearía el event loop para todos los endpoints del proceso mientras
    # dura. Es la regla que fija `test_async_handlers_no_blocking_io`.
    # La carga la hace el servicio: `empresa_key` no sale del SQL, la calcula
    # la resolución de identidad en pandas, y agrupar por ella sobre las filas
    # crudas del repositorio era un `KeyError: 'empresa_key'` — un 500 que el
    # fuzzing de contrato reproducía en cuanto la CCAA tenía datos.
    #
    # `user_id` va para que S2.1 pueda excluir a la propia organización de sus
    # propias sugerencias de socio. Quién es esa organización lo resuelve el
    # servicio, no esta ruta: `api/` no importa `resolve_organization` y lo
    # audita `test_organization_sql_isolation`.
    return await run_db(
        socios_del_segmento, cpv=cpv, ccaa=ccaa, limit=limit, user_id=int(ctx["user_id"])
    )


@router.get(
    "/empresas/{empresa_key}/contra-mi",
    summary="Expedientes en los que coincidimos con este competidor (F3.2)",
    responses={403: {"description": "No perteneces a esa organización"}},
)
async def get_batallas(
    empresa_key: str,
    organization_id: int | None = Query(default=None, ge=1),
    meses: int = Query(24, ge=1, le=120, description="Ventana hacia atrás, en meses"),
    empresa_ids: str | None = Query(
        None,
        max_length=500,
        description="IDs adicionales del grupo (separados por comas) para cruzar también sus adjudicaciones",
    ),
    ctx: Principal = Depends(require_any_auth),
) -> BatallasContraMi:
    """El historial de cruces, con el límite de lo afirmable declarado.

    Sin conocer el NIF propio (v2 S2.1) sólo se puede decir «nosotros
    perdimos», no «ellos ganaron contra nosotros»: la respuesta lo dice en
    `sin_nif_propio` para que la pantalla no haga parecer invencible a un rival
    que quizá ni se presentó.

    `empresa_ids` es el mismo grupo que suman el perfil y el listado de la
    ficha: sin él, «Contra mí» cruzaba sólo la identidad que abre la ficha. La
    respuesta declara en `claves` qué identidades cruzó.
    """
    grupo = [str(empresa_id) for empresa_id in _split_int_filter(empresa_ids) or []]

    return await run_db(
        batallas_de_usuario,
        int(ctx["user_id"]),
        empresa_key,
        organization_id=organization_id,
        meses=meses,
        grupo=grupo,
    )


@router.get("/watchlist", summary="Empresas vigiladas por el usuario")
async def get_watchlist(
    ctx: Principal = Depends(require_organization()),
) -> WatchlistEmpresasResult:
    items = await run_db(list_entries, int(ctx["user_id"]), ctx["organization_id"])
    return WatchlistEmpresasResult(
        items=[WatchlistEmpresaItem.model_validate(item) for item in items]
    )


@router.get(
    "/watchlist/movimientos",
    response_model=MovimientosVigiladasResult,
    summary="Señales recientes de las empresas vigiladas",
)
# TTL corto: si vigilas una empresa mientras se calcula la respuesta anterior, esa
# se guarda después de la invalidación y vale hasta que caduca.
@cache_response(ttl=300, hasta_ingesta=True)
async def get_watchlist_movimientos(
    dias: int = Query(30, ge=1, le=180, description="Ventana hacia atrás, en días"),
    ctx: Principal = Depends(require_organization()),
) -> MovimientosVigiladasResult:
    """Qué han hecho en la ventana las empresas que vigila el usuario.

    Señales explicables sobre adjudicaciones reales (entrada en una CCAA o en
    una familia CPV nueva, rachas), más la actividad de cada empresa vigilada
    —con 0 si no se ha movido—. Es la versión en pantalla de lo que
    `scheduler/competitor_alerts.py` manda por correo.
    """
    desde = (datetime.now(UTC).date() - timedelta(days=dias)).isoformat()

    def _trabajo() -> MovimientosVigiladasResult:
        datos = movimientos_vigiladas(
            int(ctx["user_id"]), int(ctx["organization_id"]), desde_iso=desde
        )
        return construir_movimientos(datos, dias=dias, desde=desde)

    return await run_db(_trabajo)


async def _invalidar_movimientos(organization_id: int | None) -> None:
    """Las señales de toda la organización: una vigilancia compartida las cambia a todos."""
    if organization_id is not None:
        await ainvalidate_organization_scoped(
            "analytics", "get_watchlist_movimientos", organization_id
        )


@router.post("/watchlist", status_code=status.HTTP_201_CREATED, summary="Vigilar una empresa")
async def post_watchlist(
    body: WatchlistEmpresaRequest,
    idempotency_key: IdempotencyKeyConRespuesta = None,
    ctx: Principal = Depends(require_any_auth),
) -> WatchlistEmpresaStatus:
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    # Las alertas salen al correo de la sesión, como las reglas de watchlist:
    # aceptar uno cualquiera convertía la vigilancia en un envío a terceros.
    correo = ctx.get("email")
    if body.email and body.email.strip().lower() != str(correo or "").strip().lower():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Las alertas van al correo de tu cuenta; no se puede indicar otro.",
        )
    ambito = idem_scope(
        "competitive_watchlist",
        actor=str(ctx["user_id"]),
        organization_id=ctx.get("organization_id"),
    )
    entry = WatchlistEmpresaEntry(
        user_id=int(ctx["user_id"]),
        empresa_id=body.empresa_id,
        email=correo,
        frequency=body.frequency,
        organization_id=ctx["organization_id"],
        visibility=body.visibility,
    )

    def _trabajo() -> dict[str, Any]:
        """Clave, alta y guardado de la clave, en UN salto al threadpool."""
        cacheada = cached_response(idempotency_key, ambito)
        if cacheada is not None:
            return cacheada
        entry_id = add_entry(entry)
        if entry_id is None:
            respuesta = WatchlistEmpresaStatus(status="ya_existia", empresa_id=body.empresa_id)
        else:
            respuesta = WatchlistEmpresaStatus(status="ok", id=entry_id, empresa_id=body.empresa_id)
        payload = respuesta.model_dump(mode="json")
        store_response(idempotency_key, ambito, payload)
        return payload

    try:
        resultado = await run_db(_trabajo)
    except Exception as exc:
        # FK violada → empresa inexistente
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Empresa no encontrada en el maestro.",
        ) from exc
    await _invalidar_movimientos(ctx["organization_id"])
    if resultado.get("id") is not None:
        log.info("watchlist_empresa_added", empresa_id=body.empresa_id)
    return WatchlistEmpresaStatus(**resultado)


@router.delete("/watchlist/{empresa_id}", summary="Dejar de vigilar una empresa")
async def delete_watchlist(
    empresa_id: int,
    ctx: Principal = Depends(require_organization(write=True)),
) -> WatchlistEmpresaStatus:
    removed = await run_db(remove_entry, int(ctx["user_id"]), empresa_id, ctx["organization_id"])
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La empresa no estaba en tu watchlist.",
        )
    await _invalidar_movimientos(ctx["organization_id"])
    return WatchlistEmpresaStatus(status="ok", empresa_id=empresa_id)
