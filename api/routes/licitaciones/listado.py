"""Familia **listado**: cómo se obtienen muchos expedientes a la vez.

``GET /licitaciones`` (offset, en sunset), ``GET /licitaciones/cursor``,
``POST /licitaciones/search`` y ``POST /licitaciones/bulk-get``. Lo que las
une no es el verbo: es que ninguna direcciona un expediente concreto, así que
ninguna lleva ``{id_externo}`` y todas devuelven un envoltorio paginado.
"""

from __future__ import annotations

from collections.abc import Generator, Sequence
from typing import NamedTuple

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.concurrency import run_db
from api.cupo_busqueda import con_cupo_de_busqueda, cupo_de_busqueda
from api.errors import deprecate_route
from api.pagination import PageParams, pagina
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import (
    _MAX_QUERY_LENGTH,
    SUNSET_LISTADO_POR_OFFSET,
    _decode_cursor,
    _decode_cursor_orden,
    _encode_cursor,
    _encode_cursor_orden,
    _lic_repo,
    _validate_date,
    _validate_query,
)
from api.routes.licitaciones.modelos import (
    LicitacionSummary,
)
from api.tenancy import exigir_lectura_del_tablero, resolve_organization_ctx
from db.repositories.licitaciones import LicitacionResumenRow
from observability.logging import get_logger
from services.licitaciones import total_del_listado
from shared.dates import hoy_peninsular
from shared.dto import (
    MAX_PAGE_LIMIT,
    CursorPaginatedResponseWithTotal,
    FiltrosLicitacion,
    Pagina,
    SafeStr,
)
from shared.export_safety import sanitize_spreadsheet_record
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])

_DESC_ETIQUETA = (
    "Sólo expedientes con esta etiqueta de la organización (F1.6), puesta como "
    "favorito. Filtra en servidor: el total y las páginas son las del conjunto "
    "etiquetado entero, no las de la página que el cliente tenga cargada."
)
_DESC_ORGANIZACION_ETIQUETA = (
    "Organización dueña de `etiqueta`; por defecto la personal. Sólo se usa con "
    "`etiqueta`: sin ella el listado es el mismo para cualquier organización."
)

# Descripciones largas de los filtros de `GET /licitaciones`. Viven fuera de la
# firma solo para que la dependencia se lea entera; el texto es el del contrato
# OpenAPI y cambiarlo cambia `api.d.ts`.
_DESC_SOLO_ABIERTAS = (
    "Excluye los expedientes en estado terminal (RES, ADJ, ANUL). "
    "Lo usan las superficies de oportunidad —el Radar— para no "
    "proponer licitaciones que ya no se pueden licitar."
)
_DESC_TECNOLOGIA_PREDICHA = (
    "Filtra por tecnología predicha por el clasificador multi-label "
    "(ml_tech_principal o cualquiera en ml_tecnologias). Combinable "
    "con min_proba_tech para usar la tabla licitacion_tecnologia_score."
)
_DESC_MIN_PROBA_TECH = (
    "Si se especifica junto con tecnologia_predicha, sólo devuelve "
    "licitaciones cuyo score para esa tecnología es >= este umbral."
)
_DESC_CIERRE_DESDE = (
    "Fecha límite de presentación desde (YYYY-MM-DD). Eje distinto de "
    "fecha_desde/fecha_hasta, que acotan publicación: éste acota el "
    "cierre. Lo pide cualquier superficie que cuente plazos —un día del "
    "mapa de /resumen— para poder abrir el listado que enseña "
    "justo lo que cuenta. Los expedientes sin plazo publicado quedan "
    "fuera en cuanto se usa cualquiera de las dos cotas."
)
_DESC_CIERRE_HASTA = (
    "Fecha límite de presentación hasta (YYYY-MM-DD), inclusive el día "
    "entero: fecha_limite guarda la hora de cierre, así que la cota "
    "incluye los expedientes que cierran ese mismo día a cualquier hora."
)
_DESC_CPV = (
    "CPV por PREFIJO, separados por comas. `72` trae todos los "
    "servicios de TI y `7222` una familia dentro. Es prefijo y no "
    "igualdad porque nadie recuerda los ocho dígitos."
)
_DESC_ORGANO = (
    "Órgano de contratación por subcadena, sin distinguir acentos ni "
    "mayúsculas. Varios separados por comas."
)
_DESC_PROCEDIMIENTO = (
    "Código CODICE de procedimiento (multi-valor). Las etiquetas y el "
    "catálogo completo los sirve `GET /meta/filters`."
)
_DESC_DIAS_RESTANTES_MAX = (
    "Sólo expedientes cuyo plazo vence dentro de N días. Se calcula en "
    "SQL sobre `fecha_limite` y excluye los estados terminales: un "
    "expediente ya adjudicado con fecha límite futura no vence, no se "
    "puede licitar."
)
_DESC_IDS = (
    "Sólo estos `id_externo`, repitiendo el parámetro (`ids=A&ids=B`, 50 como "
    "máximo). Con los demás filtros dice cuáles de ellos caen dentro. Incluye los "
    "que sin este parámetro no se listan: la republicación de otro y lo que queda "
    "fuera del universo tecnológico."
)
_DESC_SORT_CURSOR = (
    "Orden, con los mismos valores que `/licitaciones`: `fecha_publicacion` "
    "(recientes primero, el de por defecto), `importe`, `titulo` y sus "
    "inversos con `-`. Los nulos van al final en los dos sentidos. El "
    "cursor lleva el orden dentro: no vale para otro."
)
_DESC_WITH_TOTAL_CURSOR = (
    "Añade `total`: un COUNT(*) con los mismos filtros. Pídelo sólo en la "
    "primera página; el cursor existe para no pagarlo en cada una."
)


async def _organizacion_de_la_etiqueta(
    ctx: Principal, etiqueta: int | None, organization_id: int | None
) -> int | None:
    """La organización resuelta para el filtro por etiqueta, o ``None`` sin él.

    Se resuelve **solo** con la etiqueta puesta: el listado de expedientes no es
    de ninguna organización, y validar una membresía en cada página sin filtro
    sería un viaje a la base por nada. Con ella puesta se resuelve siempre
    —también sin `organization_id`, que cae en la personal—, y quien pide la
    organización de otro recibe el 403 de `resolve_organization_ctx`. Qué ha
    etiquetado el equipo es del tablero: una clave necesita además `pursuits:read`.
    """
    if etiqueta is None:
        return None
    exigir_lectura_del_tablero(ctx)
    resuelto = await resolve_organization_ctx(ctx, organization_id)
    return int(resuelto["organization_id"])


async def _validados(
    ctx: Principal, filtros: FiltrosLicitacion, organization_id: int | None
) -> FiltrosLicitacion:
    """Valida los filtros y les pone la organización ya resuelta de la etiqueta.

    Es lo que las dos dependencias de abajo comparten: la forma de los
    parámetros la fija cada ruta (sus descripciones son contrato y no son las
    mismas), pero qué se comprueba y cómo se resuelve la organización es una
    sola cosa. La organización entra en el objeto **solo** resuelta, así que el
    repositorio nunca ve la que pidió el cliente sin validar.
    """
    _validate_query(filtros.q)
    _validate_date(filtros.fecha_desde, "fecha_desde")
    _validate_date(filtros.fecha_hasta, "fecha_hasta")
    _validate_date(filtros.cierre_desde, "cierre_desde")
    _validate_date(filtros.cierre_hasta, "cierre_hasta")
    organizacion = await _organizacion_de_la_etiqueta(ctx, filtros.etiqueta_id, organization_id)
    return filtros.model_copy(update={"etiqueta_organization_id": organizacion})


class _OrdenListado(NamedTuple):
    """``sort`` y ``with_total``: no filtran, pero van detrás de los filtros.

    Son una dependencia aparte y no parámetros de la ruta porque FastAPI lista
    en el OpenAPI primero los parámetros propios de la ruta y después los de
    sus dependencias: declarados en la ruta habrían saltado delante de `q`.
    """

    sort: str | None
    with_total: bool


async def _filtros_offset(
    q: str | None = Query(
        None, max_length=_MAX_QUERY_LENGTH, description="Búsqueda en título y descripción"
    ),
    estado: str | None = Query(None, description="Código de estado (PUB, EV, ADJ…)"),
    solo_abiertas: bool = Query(False, description=_DESC_SOLO_ABIERTAS),
    ccaa: str | None = Query(None, description="Comunidad Autónoma"),
    tecnologia: str | None = Query(None, description="Tecnología (SAP, ORACLE…)"),
    tecnologia_predicha: str | None = Query(None, description=_DESC_TECNOLOGIA_PREDICHA),
    min_proba_tech: float | None = Query(None, ge=0.0, le=1.0, description=_DESC_MIN_PROBA_TECH),
    fecha_desde: str | None = Query(None, description="Fecha publicación desde (YYYY-MM-DD)"),
    fecha_hasta: str | None = Query(None, description="Fecha publicación hasta (YYYY-MM-DD)"),
    cierre_desde: str | None = Query(None, description=_DESC_CIERRE_DESDE),
    cierre_hasta: str | None = Query(None, description=_DESC_CIERRE_HASTA),
    importe_min: float | None = Query(
        None, ge=0, description="Importe de licitación mínimo, en euros (inclusive)"
    ),
    importe_max: float | None = Query(
        None, ge=0, description="Importe de licitación máximo, en euros (inclusive)"
    ),
    cpv: str | None = Query(None, max_length=200, description=_DESC_CPV),
    organo: str | None = Query(None, max_length=300, description=_DESC_ORGANO),
    provincia: str | None = Query(None, max_length=200, description="Provincia (multi-valor)"),
    procedimiento: str | None = Query(None, max_length=100, description=_DESC_PROCEDIMIENTO),
    tramitacion: str | None = Query(
        None, max_length=100, description="Código CODICE de tramitación (multi-valor)"
    ),
    tipo_contrato: str | None = Query(
        None, max_length=100, description="Código CODICE de tipo de contrato (multi-valor)"
    ),
    dias_restantes_max: int | None = Query(
        None, ge=0, le=3650, description=_DESC_DIAS_RESTANTES_MAX
    ),
    etiqueta: int | None = Query(None, ge=1, description=_DESC_ETIQUETA),
    organization_id: int | None = Query(None, ge=1, description=_DESC_ORGANIZACION_ETIQUETA),
    ctx: Principal = Depends(require_any_auth),
) -> FiltrosLicitacion:
    """Los filtros de ``GET /licitaciones``, validados y con la etiqueta resuelta."""
    filtros = FiltrosLicitacion(
        q=q,
        estado=estado,
        solo_abiertas=solo_abiertas,
        ccaa=ccaa,
        tecnologia=tecnologia,
        tecnologia_predicha=tecnologia_predicha,
        min_proba_tech=min_proba_tech,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cierre_desde=cierre_desde,
        cierre_hasta=cierre_hasta,
        importe_min=importe_min,
        importe_max=importe_max,
        cpv=cpv,
        organo=organo,
        provincia=provincia,
        procedimiento=procedimiento,
        tramitacion=tramitacion,
        tipo_contrato=tipo_contrato,
        dias_restantes_max=dias_restantes_max,
        etiqueta_id=etiqueta,
    )
    return await _validados(ctx, filtros, organization_id)


def _orden_offset(
    sort: str | None = Query(
        None, description="Orden: fecha_publicacion (default), -importe, importe, titulo"
    ),
    with_total: bool = Query(
        True, description="Incluir total (false = más rápido para paginación)"
    ),
) -> _OrdenListado:
    return _OrdenListado(sort=sort, with_total=with_total)


async def _filtros_cursor(
    q: str | None = Query(
        None, max_length=_MAX_QUERY_LENGTH, description="Búsqueda en título y descripción"
    ),
    estado: str | None = Query(None, description="Código de estado (PUB, EV, ADJ…)"),
    solo_abiertas: bool = Query(False, description="Excluye los expedientes en estado terminal"),
    ccaa: str | None = Query(None, description="Comunidad Autónoma"),
    tecnologia: str | None = Query(None, description="Tecnología (SAP, ORACLE…)"),
    fecha_desde: str | None = Query(None, description="Fecha publicación desde (YYYY-MM-DD)"),
    fecha_hasta: str | None = Query(None, description="Fecha publicación hasta (YYYY-MM-DD)"),
    cierre_desde: str | None = Query(None, description="Fecha límite desde (YYYY-MM-DD)"),
    cierre_hasta: str | None = Query(None, description="Fecha límite hasta (YYYY-MM-DD)"),
    importe_min: float | None = Query(None, ge=0, description="Importe mínimo, en euros"),
    importe_max: float | None = Query(None, ge=0, description="Importe máximo, en euros"),
    cpv: str | None = Query(None, max_length=200, description="CPV por prefijo (multi-valor)"),
    organo: str | None = Query(None, max_length=300, description="Órgano por subcadena"),
    provincia: str | None = Query(None, max_length=200, description="Provincia (multi-valor)"),
    procedimiento: str | None = Query(
        None, max_length=100, description="Código CODICE de procedimiento (multi-valor)"
    ),
    tramitacion: str | None = Query(
        None, max_length=100, description="Código CODICE de tramitación (multi-valor)"
    ),
    tipo_contrato: str | None = Query(
        None, max_length=100, description="Código CODICE de tipo de contrato (multi-valor)"
    ),
    dias_restantes_max: int | None = Query(
        None, ge=0, le=3650, description="Plazo que vence dentro de N días"
    ),
    ids: list[SafeStr] | None = Query(None, max_length=50, description=_DESC_IDS),
    etiqueta: int | None = Query(None, ge=1, description=_DESC_ETIQUETA),
    organization_id: int | None = Query(None, ge=1, description=_DESC_ORGANIZACION_ETIQUETA),
    ctx: Principal = Depends(require_any_auth),
) -> FiltrosLicitacion:
    """Los filtros de ``GET /licitaciones/cursor``: los de offset salvo la tecnología predicha, y ``ids``."""
    filtros = FiltrosLicitacion(
        q=q,
        estado=estado,
        solo_abiertas=solo_abiertas,
        ccaa=ccaa,
        tecnologia=tecnologia,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cierre_desde=cierre_desde,
        cierre_hasta=cierre_hasta,
        importe_min=importe_min,
        importe_max=importe_max,
        cpv=cpv,
        organo=organo,
        provincia=provincia,
        procedimiento=procedimiento,
        tramitacion=tramitacion,
        tipo_contrato=tipo_contrato,
        dias_restantes_max=dias_restantes_max,
        ids=None if ids is None else tuple(ids),
        etiqueta_id=etiqueta,
    )
    return await _validados(ctx, filtros, organization_id)


def _orden_del_cursor(
    sort: str | None = Query(
        None, pattern="^-?(fecha_publicacion|importe|titulo)$", description=_DESC_SORT_CURSOR
    ),
    with_total: bool = Query(False, description=_DESC_WITH_TOTAL_CURSOR),
) -> _OrdenListado:
    return _OrdenListado(sort=sort, with_total=with_total)


# ── /licitaciones (offset pagination — marcado deprecated) ───────────────


@router.get(
    "/licitaciones",
    dependencies=[Depends(con_cupo_de_busqueda)],
    response_model=Pagina[LicitacionSummary],
    summary="[DEPRECADO 2027-01-15] Listado paginado de licitaciones (offset)",
    deprecated=True,
    responses={
        200: {"description": "Lista de licitaciones"},
        401: {"description": "API key inválida"},
        422: {"description": "Parámetros inválidos"},
    },
)
async def list_licitaciones(
    request: Request,
    response: Response,
    filtros: FiltrosLicitacion = Depends(_filtros_offset),
    orden: _OrdenListado = Depends(_orden_offset),
    page: PageParams = Depends(pagina(50)),
    _ctx: Principal = Depends(require_any_auth),
) -> Pagina[LicitacionSummary]:
    """Devuelve lista paginada con filtros opcionales.

    > **Deprecado**: deja de responder el 2027-01-15 (cabeceras `Deprecation`
    > y `Sunset`; docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md).
    > La sucesora es `/licitaciones/cursor`, que sirve el mismo dato sin
    > `COUNT(*)` ni `OFFSET`.
    """
    # Cabecera de deprecación con fecha de apagado (C8.1). Antes emitía
    # `Deprecation: true` y `Link` pero no `Sunset`: le decía al cliente que se
    # preparase sin decirle para cuándo, que es la mitad inútil del aviso.
    deprecate_route(
        response,
        sunset=SUNSET_LISTADO_POR_OFFSET,
        successor="/api/v1/licitaciones/cursor",
    )

    items, total = await run_db(
        _lic_repo.list_paginated,
        filtros,
        limit=page.limit,
        offset=page.offset,
        sort=orden.sort,
        with_total=orden.with_total,
    )

    if not orden.with_total:
        total = -1

    # Last-Modified
    last_mod = await run_db(_lic_repo.get_last_extraction_date)
    if last_mod:
        response.headers["Last-Modified"] = last_mod

    return Pagina[LicitacionSummary](
        total=total,
        limit=page.limit,
        offset=page.offset,
        items=[LicitacionSummary.model_validate(d) for d in items],
        deprecation_notice="Usa /licitaciones/cursor para datasets grandes.",
    )


# ── /licitaciones/cursor ──────────────────────────────────────────────────


@router.get(
    "/licitaciones/cursor",
    dependencies=[Depends(con_cupo_de_busqueda)],
    response_model=CursorPaginatedResponseWithTotal[LicitacionSummary],
    summary="Listado con paginación por cursor (recomendado)",
    responses={
        400: {"description": "Cursor inválido"},
        401: {"description": "API key inválida"},
    },
)
async def list_licitaciones_cursor(
    cursor: str | None = Query(None, description="Cursor opaco devuelto en la página anterior"),
    limit: int = Query(100, ge=1, le=MAX_PAGE_LIMIT),
    filtros: FiltrosLicitacion = Depends(_filtros_cursor),
    orden: _OrdenListado = Depends(_orden_del_cursor),
    _ctx: Principal = Depends(require_any_auth),
) -> CursorPaginatedResponseWithTotal[LicitacionSummary]:
    """Paginación estable por cursor (fecha_publicacion, id_externo).

    Más eficiente que offset: no requiere COUNT(*) y no se ve afectado
    por inserciones concurrentes.

    Acepta **los mismos filtros** que `/licitaciones` (F1.1). Hasta ahora sólo
    aceptaba `tecnologia`, de modo que el endpoint recomendado para datasets
    grandes no podía sustituir al que dice reemplazar en cuanto había un filtro
    puesto.
    """
    sort = orden.sort
    # El orden de fecha (sin `sort` o con `fecha_publicacion`) conserva su
    # cursor de siempre, `fecha|id`: los tokens ya emitidos siguen valiendo.
    # Los demás órdenes llevan el orden dentro del cursor (`_encode_cursor_orden`).
    orden_por_fecha = sort in (None, "fecha_publicacion")
    cursor_fecha: str | None = None
    cursor_id: str | None = None
    cursor_orden: tuple[str | float | None, str] | None = None
    if cursor:
        if orden_por_fecha:
            cursor_fecha, cursor_id = _decode_cursor(cursor)
        else:
            cursor_orden = _decode_cursor_orden(cursor, str(sort))

    def _leer() -> tuple[list[LicitacionSummary], bool, str | None, int | None]:
        # Página y total en UN salto al threadpool (ver
        # `tests/test_async_handlers_no_blocking_io.py`): el conteo sólo si se
        # pide, y con los mismos filtros que la página. Validar hasta 500 filas
        # también va aquí: en el handler corría sobre el event loop.
        filas: list[LicitacionResumenRow] = _lic_repo.list_cursor(
            filtros,
            cursor_fecha=cursor_fecha,
            cursor_id=cursor_id,
            sort=sort,
            cursor_orden=cursor_orden,
            limit=limit,
        )
        total = total_del_listado(filtros) if orden.with_total else None

        has_more = len(filas) > limit
        if has_more:
            filas = filas[:limit]

        next_cursor: str | None = None
        if has_more and filas:
            last = filas[-1]
            if orden_por_fecha:
                next_cursor = _encode_cursor(last.get("fecha_publicacion"), last["id_externo"])
            else:
                columna = str(sort).lstrip("-")
                # La columna de orden es dinámica: su valor llega como ``object``. Las
                # ordenables son texto o número; cualquier otra cosa no se podía
                # serializar en el cursor JSON, así que viaja como texto.
                valor = last.get(columna)
                valor_cursor = (
                    valor if valor is None or isinstance(valor, str | int | float) else str(valor)
                )
                next_cursor = _encode_cursor_orden(str(sort), valor_cursor, last["id_externo"])
        return [LicitacionSummary.model_validate(d) for d in filas], has_more, next_cursor, total

    items, has_more, next_cursor, total = await run_db(_leer)

    return CursorPaginatedResponseWithTotal[LicitacionSummary](
        items=items,
        next_cursor=next_cursor,
        has_more=has_more,
        limit=limit,
        total=total,
    )


# ── /licitaciones/ids ─────────────────────────────────────────────────────


class IdsDelListado(BaseModel):
    ids: list[str]


@router.get(
    "/licitaciones/ids",
    dependencies=[Depends(con_cupo_de_busqueda)],
    response_model=IdsDelListado,
    summary="El id de todas las licitaciones que casan, sin paginar",
    responses={401: {"description": "API key inválida"}},
)
async def list_ids(
    en_plazo: bool = Query(False, description="Sólo las que da `/licitaciones/en-plazo`"),
    filtros: FiltrosLicitacion = Depends(_filtros_cursor),
    _ctx: Principal = Depends(require_any_auth),
) -> IdsDelListado:
    """Los mismos filtros y el mismo universo que `/licitaciones/cursor`, sin orden.

    Para quien ya tiene las licitaciones y solo pregunta cuáles casan con un texto o una
    etiqueta.
    """
    dia = hoy_peninsular() if en_plazo else None
    return IdsDelListado(ids=await run_db(_lic_repo.ids_del_listado, filtros, en_plazo=dia))


# ── /licitaciones/search (POST — búsqueda avanzada) ──────────────────────


class SearchRequest(BaseModel):
    q: str | None = Field(None, max_length=_MAX_QUERY_LENGTH)
    estado: list[str] | None = None
    ccaa: list[str] | None = Field(None, max_length=50)
    tecnologia: list[str] | None = Field(None, max_length=20)
    importe_min: float | None = Field(None, ge=0)
    importe_max: float | None = Field(None, ge=0)
    fecha_desde: str | None = None
    fecha_hasta: str | None = None
    sort: str | None = None
    limit: int = Field(50, ge=1, le=MAX_PAGE_LIMIT)
    offset: int = Field(0, ge=0)
    with_total: bool = True


@router.post(
    "/licitaciones/search",
    response_model=Pagina[LicitacionSummary],
    summary="Búsqueda avanzada de licitaciones (POST)",
    responses={401: {"description": "API key inválida"}, 422: {"description": "Body inválido"}},
)
async def search_licitaciones(
    request: Request,
    body: SearchRequest,
    ctx: Principal = Depends(require_any_auth),
) -> Pagina[LicitacionSummary]:
    """Búsqueda con criterios complejos que no caben en query string.

    Soporta múltiples CCAA, múltiples tecnologías y rangos de importe.
    """
    from services.licitaciones import search_advanced

    limit = max(1, min(body.limit, MAX_PAGE_LIMIT))
    offset = max(0, body.offset)

    def _run() -> tuple[list[LicitacionSummary], int]:
        filas: Sequence[LicitacionResumenRow]
        filas, total = search_advanced(
            q=body.q,
            estado=body.estado,
            ccaa=body.ccaa,
            tecnologia=body.tecnologia,
            importe_min=body.importe_min,
            importe_max=body.importe_max,
            fecha_desde=body.fecha_desde,
            fecha_hasta=body.fecha_hasta,
            sort=body.sort,
            limit=limit,
            offset=offset,
            with_total=body.with_total,
        )
        # Validar en el hilo, no en el event loop (hasta 500 filas).
        return [LicitacionSummary.model_validate(d) for d in filas], total

    async with cupo_de_busqueda(request, ctx, body.q):
        items, total = await run_db(_run)

    return Pagina[LicitacionSummary](
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )


# ── POST /licitaciones/bulk-get ───────────────────────────────────────────


class BulkGetResult(BaseModel):
    """Licitaciones encontradas (los IDs no pedidos u omitidos no aparecen)."""

    items: list[LicitacionSummary]
    count: int
    requested: int


class BulkGetRequest(BaseModel):
    # `SafeStr`, no `str`: un \x00 en un id viajaba hasta Postgres y su
    # DataError salía como 500 (KNOWN_5XX del fuzzer).
    ids: list[SafeStr] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Lista de id_externo a recuperar (máx. 100).",
        examples=[["EXP-2024-001", "EXP-2024-002"]],
    )


@router.post(
    "/licitaciones/bulk-get",
    summary="Recuperar múltiples licitaciones por ID en una sola request",
    response_model=None,
    responses={
        200: {
            "model": BulkGetResult,
            "description": "Lista de licitaciones encontradas (los IDs no encontrados se omiten)",
        },
        401: {"description": "API key inválida"},
        422: {"description": "Parámetros inválidos"},
    },
)
async def bulk_get_licitaciones(
    body: BulkGetRequest,
    response: Response,
    format: str = Query("json", description="Formato de respuesta: json | csv"),
    _ctx: Principal = Depends(require_any_auth),
) -> BulkGetResult | StreamingResponse:
    """Recupera hasta 100 licitaciones por ``id_externo`` en una sola request.

    Útil para clientes que necesitan hidratar listas de IDs sin hacer N requests
    individuales. Los IDs no encontrados se omiten silenciosamente.

    Con ``?format=csv`` devuelve un CSV descargable.
    """
    # Deduplicar preservando orden: `dict` conserva la primera aparición de cada id.
    ids = list(dict.fromkeys(body.ids))

    items = await run_db(_lic_repo.get_by_ids, ids)

    if format == "csv":
        import csv
        import io

        def _generate_csv() -> Generator[str]:
            if not items:
                yield "id_externo,titulo,organo_contratacion,importe,estado,fecha_publicacion,ccaa,cpv,url,tecnologia\n"
                return
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=list(items[0].keys()))
            writer.writeheader()
            for row in items:
                writer.writerow(sanitize_spreadsheet_record(row))
            yield output.getvalue()

        response.headers["Content-Disposition"] = "attachment; filename=licitaciones_bulk.csv"
        return StreamingResponse(
            _generate_csv(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=licitaciones_bulk.csv"},
        )

    return BulkGetResult(
        items=[LicitacionSummary.model_validate(item) for item in items],
        count=len(items),
        requested=len(ids),
    )
