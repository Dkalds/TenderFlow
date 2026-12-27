"""Exportación de datos: descarga síncrona (CSV/Excel/PDF) y calendario ICS.

* ``GET /exports/download`` — devuelve el fichero en la propia respuesta.
* ``GET /exports/calendario/enlace`` — ruta firmada de suscripción al calendario.
* ``GET /exports/calendario.ics`` — el calendario, por cabecera o enlace firmado.

**Los tres endpoints de job asíncrono (``POST /exports``, ``GET /exports/{id}``,
``DELETE /exports/{id}``) se retiraron el 2026-09-03**; el almacén en memoria que
los sostenía se fue con ellos. Motivo y plan en
``docs/rfc/2026-09-03-rfc-retirada-exports-asincronos.md``: el job vivía en un
``dict`` de proceso, así que con más de una instancia (o tras cualquier
reinicio) el 202 aceptaba un trabajo que el sondeo no volvía a encontrar. El
sustituto es ``GET /exports/download?format=pdf``, que ya existía y devuelve el
PDF en la misma respuesta.

El PDF se genera con Typst, PDF/UA-1 (``services/pdf_tabular.py``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal, TypeGuard
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    Security,
    status,
)
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import APIKeyHeader

from api.auth import validate_api_key_credential
from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from api.scopes import has_scope
from api.tenancy import require_organization, resolve_organization_ctx, resolver_organizacion
from config.settings import jobs_export_umbral_filas
from db.audit import log_event
from db.repositories.watchlist import WatchlistRepository
from observability.logging import get_logger

# `build_pdf_export` (consulta + maquetado) vive en `services/exports.py`: la
# ejecutan esta ruta y el worker de la cola, y el worker no puede importar
# `api/routes/` para hacerlo. El maquetador, en `services/pdf_tabular.py`.
from services.exports import SeccionExport, build_pdf_export
from services.plazos_pursuits import hitos_pendientes
from shared.audit_events import EXPORT_CALENDAR_LINK_CREATED, EXPORT_DOWNLOADED
from shared.dates import hoy_peninsular
from shared.dto import CalendarioEnlace, JobEstadoDTO
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/exports", tags=["exports"])

_RECURSOS_SECCION: frozenset[str] = frozenset(
    {"competidores", "utes", "geografia", "organos", "tecnologias"}
)


def _es_recurso_seccion(recurso: object) -> TypeGuard[SeccionExport]:
    return isinstance(recurso, str) and recurso in _RECURSOS_SECCION


def _exigir_lectura_del_tablero(user: Mapping[str, object]) -> None:
    """Una API key que exporta el tablero necesita además `pursuits:read`.

    `/exports` solo pide `exports:read` (`api/scopes.py`), pero
    `?recurso=pursuits` y `/exports/crm` devuelven el pipeline entero que
    `/pursuits` protege con `pursuits:read`: sin esto, `exports:read` saltaba
    esa protección. Las sesiones no pasan por aquí: no llevan scopes.
    """
    scopes = user.get("scopes")
    if user.get("auth_method") == "api_key" and not (
        isinstance(scopes, Iterable) and has_scope(scopes, "pursuits:read")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado. Exportar el tablero requiere también el scope pursuits:read.",
        )


def _adjunto(contenido: bytes, media_type: str, filename: str) -> Response:
    """El fichero ya generado, como adjunto y en un único cuerpo.

    Hasta 2026-10 se servía con ``StreamingResponse(io.BytesIO(...))``: iterar
    un ``BytesIO`` da líneas, y Starlette despacha cada una a un hilo, así que
    un CSV de 50 000 filas eran 50 000 saltos al threadpool y otros tantos
    envíos ASGI por toda la pila de middlewares. Los bytes ya están en memoria;
    con ``Response`` sale entero y con ``Content-Length``.
    """
    return Response(
        content=contenido,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Synchronous CSV/Excel download ───────────────────────────────────────────


# response_class=StreamingResponse: la respuesta normal es el fichero
# (CSV/XLSX/PDF), no hay 200 application/json que documentar. El 202 sí lleva
# modelo: es el mismo cuerpo que sirve `GET /jobs/{id}`.
@router.get(
    "/download",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "text/csv": {},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
                "application/pdf": {},
            },
            "description": "Fichero exportado con los filtros actuales",
        },
        202: {
            "model": JobEstadoDTO,
            "description": (
                "PDF grande: se encoló; se recoge en el `descarga` de su resultado "
                "(`/api/v1/exports/descargas/{job_id}`)"
            ),
        },
    },
)
async def download_export(
    format: Literal["csv", "excel", "pdf"] = Query("csv"),
    recurso: Literal[
        "licitaciones", "pursuits", "competidores", "utes", "geografia", "organos", "tecnologias"
    ] = Query(
        "licitaciones",
        description=(
            "Qué se exporta. `pursuits` baja el tablero de oportunidades de tu "
            "organización con los filtros del tablero (C6.7); `licitaciones`, el "
            "corpus con los filtros de búsqueda. `competidores`, `utes`, "
            "`geografia`, `organos` y `tecnologias` bajan la tabla de esa "
            "sección de Competencia o Mercado, con los filtros que esa sección "
            "aplica. No se mezclan: son colecciones con columnas distintas. "
            "Las secciones solo salen en CSV o Excel."
        ),
    ),
    pursuit_status: str | None = Query(
        None,
        alias="pursuit_status",
        description="Filtro de estado del tablero. Solo con `recurso=pursuits`.",
    ),
    responsible_user_id: int | None = Query(
        None, ge=1, description="Filtro de responsable. Solo con `recurso=pursuits`."
    ),
    q: str | None = Query(None, max_length=200),
    estado: str | None = Query(None),
    ccaa: str | None = Query(None),
    tecnologia: str | None = Query(None),
    fecha_desde: str | None = Query(None),
    fecha_hasta: str | None = Query(None),
    importe_min: float | None = Query(
        None, ge=0, description="Importe de licitación mínimo, en euros (inclusive)"
    ),
    importe_max: float | None = Query(
        None, ge=0, description="Importe de licitación máximo, en euros (inclusive)"
    ),
    provincia: str | None = Query(
        None, max_length=200, description="Provincia (multi-valor, separadas por comas)"
    ),
    procedimiento: str | None = Query(
        None,
        max_length=100,
        description="Código CODICE de procedimiento (multi-valor); se compara normalizado",
    ),
    solo_abiertas: bool = Query(
        False, description="Solo licitaciones que siguen abiertas, como el listado"
    ),
    cierre_desde: str | None = Query(
        None, max_length=10, description="Plazo de presentación desde (YYYY-MM-DD), inclusive"
    ),
    cierre_hasta: str | None = Query(
        None, max_length=10, description="Plazo de presentación hasta (YYYY-MM-DD), inclusive"
    ),
    organo_q: str | None = Query(
        None,
        max_length=200,
        description="Búsqueda por nombre de órgano. Solo con `recurso=organos`, como su pantalla.",
    ),
    limit: int = Query(10000, ge=1, le=50000),
    organization_id: int | None = Query(
        None,
        ge=1,
        description="Organización a la que se atribuye la exportación encolada.",
    ),
    por_lote: bool = Query(
        False,
        description=(
            "Una fila por LOTE en vez de por expediente (C1.4). Los expedientes "
            "sin lotes salen igual, con los campos de lote vacíos: un export que "
            "solo trajera los multi-lote perdería la mayoría del corpus sin "
            "decirlo. Solo aplica a `csv` y `excel`."
        ),
    ),
    _user: Principal = Depends(require_any_auth),
) -> Response:
    """Descarga (CSV, Excel o PDF) con los filtros actuales.

    ``format=pdf`` es **el** camino para exportar a PDF desde 2026-09-03. Por
    encima de un umbral de filas la maquetación no cabe en una request: la
    respuesta pasa a ser **202 con el trabajo encolado** y el fichero se recoge
    en ``GET /exports/descargas/{job_id}``. Por debajo del umbral, y para CSV y
    Excel, la respuesta sigue siendo el fichero.

    Esta operación **nunca** se parametriza por identificador de trabajo: sus
    parámetros son los filtros de quien la pide, así que no hay nada de otro
    usuario que pedir aquí (issue #50, ``tests/test_unit_export_idor.py``). La
    recogida del encolado, que sí lleva id, es otra ruta con su propia
    comprobación de dueño.
    """
    from services.exports import LOTE_COLUMNS, generate_csv, generate_excel, get_export_filename

    filtros: dict[str, Any] = {
        "q": q,
        "estado": estado,
        "ccaa": ccaa,
        "tecnologia": tecnologia,
        "fecha_desde": fecha_desde,
        "fecha_hasta": fecha_hasta,
        "importe_min": importe_min,
        "importe_max": importe_max,
        "provincia": provincia,
        "procedimiento": procedimiento,
        "solo_abiertas": solo_abiertas,
        "cierre_desde": cierre_desde,
        "cierre_hasta": cierre_hasta,
        "limit": limit,
    }

    # Antes que el PDF encolado: un PDF de `pursuits` con `limit` alto nunca
    # debe encolar un PDF de licitaciones; `_download_pursuits` lo rechaza de
    # forma consistente y aplica `pursuits:read` y `organization_id`.
    if recurso == "pursuits":
        return await _download_pursuits(
            format=format,
            status_filtro=pursuit_status,
            responsible_user_id=responsible_user_id,
            limit=limit,
            user=_user,
            organization_id=organization_id,
        )

    # Antes que el PDF encolado: una sección en PDF es un 422, no el PDF del
    # listado de licitaciones. Se comprueba pertenencia explícita (y no
    # `!= "licitaciones"`) para que llamadas directas en tests donde `recurso`
    # llega como `Query(...)` sigan cayendo en licitaciones.
    if _es_recurso_seccion(recurso):
        if format == "pdf":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Las tablas de sección se exportan en CSV o Excel, no en PDF.",
            )
        return await _download_seccion(recurso, format, {**filtros, "organo_q": organo_q}, _user)

    if format == "pdf" and limit > jobs_export_umbral_filas():
        return await _encolar_export_pdf(
            filtros, await resolve_organization_ctx(_user, organization_id)
        )

    def _render() -> tuple[bytes, str, int]:
        """Consulta + serialización, fuera del event loop.

        Hasta 50 000 filas y, con ``format=pdf``, la maquetación del PDF:
        segundos de CPU que, ejecutados aquí, congelaban la API entera.
        """
        if format == "pdf":
            contenido, filas = build_pdf_export(filtros)
            return contenido, "application/pdf", filas

        from services.licitaciones import fetch_for_pdf

        rows: Sequence[Mapping[str, object]] = fetch_for_pdf(
            ccaa=ccaa,
            estado=estado,
            q=q,
            tecnologia=tecnologia,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            importe_min=importe_min,
            importe_max=importe_max,
            provincia=provincia,
            procedimiento=procedimiento,
            solo_abiertas=solo_abiertas,
            cierre_desde=cierre_desde,
            cierre_hasta=cierre_hasta,
            limit=limit,
        )
        if por_lote:
            # Aquí `format` ya solo puede ser `csv` o `excel`: el PDF salió por
            # el retorno de arriba. Queda fuera a propósito —su maquetación es
            # una tabla por expediente y expandir a lotes le rompería el layout
            # sin que nadie lo haya pedido—, y comprobarlo otra vez sería una
            # condición que nunca es falsa, que es lo que mypy señaló.
            from db.repositories.licitaciones import licitaciones_por_lote

            ids = [str(r["id_externo"]) for r in rows if r.get("id_externo")]
            rows = licitaciones_por_lote(ids)
        columns = LOTE_COLUMNS if por_lote else None
        if format == "excel":
            return (
                generate_excel(rows, columns=columns),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                len(rows),
            )
        return generate_csv(rows, columns=columns), "text/csv; charset=utf-8", len(rows)

    filename = get_export_filename(format)
    content, media_type, n_rows = await run_db(_render)

    # Que alguien se llevó datos, cuántas filas y en qué forma; no los filtros,
    # que pueden llevar texto libre del usuario.
    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=int(_user["user_id"]),
        resource=f"user:{int(_user['user_id'])}",
        detail={"recurso": recurso, "format": format, "n_rows": n_rows, "por_lote": por_lote},
    )
    log.info("export_download", format=format, n_rows=n_rows)
    return _adjunto(content, media_type, filename)


async def _download_seccion(
    seccion: SeccionExport,
    format: Literal["csv", "excel"],
    filtros: Mapping[str, object],
    user: Principal,
) -> Response:
    """CSV o Excel de la tabla de una sección (ver ``filas_de_seccion``)."""
    from pydantic import ValidationError

    from services.exports import (
        filas_de_seccion,
        generate_csv,
        generate_excel,
        get_export_filename,
    )

    def _render() -> tuple[bytes, str, int]:
        """Consulta y serialización, fuera del event loop."""
        filas = filas_de_seccion(seccion, filtros)
        columnas = list(filas[0]) if filas else []
        if format == "excel":
            contenido = generate_excel(filas, columnas, sheet_name=seccion.capitalize())
            return (
                contenido,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                len(filas),
            )
        return generate_csv(filas, columnas), "text/csv; charset=utf-8", len(filas)

    try:
        contenido, media_type, n_filas = await run_db(_render)
    except ValidationError as exc:  # una fecha mal escrita en la URL
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Filtro con formato no válido.",
        ) from exc
    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=int(user["user_id"]),
        resource=f"user:{int(user['user_id'])}",
        detail={"recurso": seccion, "format": format, "n_rows": n_filas, "por_lote": False},
    )
    log.info("export_download", recurso=seccion, format=format, n_rows=n_filas)
    return _adjunto(contenido, media_type, get_export_filename(format, prefix=seccion))


async def _encolar_export_pdf(payload: dict[str, Any], ctx: Principal) -> JSONResponse:
    """Encola el maquetado y responde 202 con el estado del trabajo."""
    from api.routes.jobs import a_dto
    from services.jobs import TIPO_EXPORT_PDF, CuotaDeJobsExcedida, enqueue, obtener

    try:
        job_id = await run_db(
            enqueue,
            TIPO_EXPORT_PDF,
            payload,
            organization_id=int(ctx["organization_id"]),
            # Sin deduplicar: dos peticiones con los mismos filtros son dos
            # descargas que alguien espera por separado, y el binario se guarda
            # bajo la clave del job. Compartir uno haría que la segunda descarga
            # dependiera de que la primera no hubiera caducado todavía.
            deduplicar=False,
        )
    except CuotaDeJobsExcedida as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    job = await run_db(obtener, job_id)
    if job is None:  # defensa: acabamos de insertarlo
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="El trabajo se encoló pero no pudo releerse.",
        )
    log.info("export_pdf_encolado", job_id=job_id, filas_pedidas=payload.get("limit"))
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content=a_dto(job).model_dump(mode="json"),
    )


@router.get(
    "/descargas/{job_id}",
    response_class=StreamingResponse,
    summary="Recoger el PDF de una exportación encolada",
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "El PDF que maquetó el worker",
        },
        401: {"description": "Autenticación inválida"},
        404: {"description": "El trabajo no existe o no es de esta organización"},
        409: {"description": "El trabajo todavía no ha terminado"},
        410: {"description": "El fichero caducó; hay que volver a pedir la exportación"},
    },
)
async def descargar_export_encolado(
    job_id: int = Path(ge=1, description="Identificador que devolvió el 202 de /download"),
    ctx: Principal = Depends(require_organization()),
) -> Response:
    """Sirve el PDF que dejó maquetado el worker, mientras siga en caché.

    Es una ruta separada de ``/download`` a propósito. El issue #50 fue un IDOR
    sobre exports asíncronos: un id global adivinable apuntando al resultado de
    otro usuario, y su RFC de retirada (2026-09-03) dijo que la máquina 202+poll
    solo podía volver «con backend compartido». Vuelve ahora con las dos cosas
    que le faltaban — el estado vive en la tabla ``jobs`` y el binario en la
    caché compartida, no en un ``dict`` de proceso; y cada lectura comprueba que
    el trabajo es de la organización de quien lo pide—. Manteniéndola aparte,
    ``/download`` sigue sin aceptar identificadores ajenos: la ruta que se
    parametriza por un id es esta, y es la que carga con la comprobación.

    404 —y no 403— cuando el trabajo es de otra organización, por el mismo
    motivo que en ``GET /jobs/{id}``: un 403 confirmaría que ese id existe.
    """
    from services.exports import get_export_filename
    from services.jobs import CACHE_EXPORTS, TIPO_EXPORT_PDF, clave_cache_export, obtener
    from shared.cache import aget_cache

    job = await run_db(obtener, job_id)
    if (
        job is None
        or job.tipo != TIPO_EXPORT_PDF
        or job.organization_id != int(ctx["organization_id"])
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Trabajo {job_id} no encontrado."
        )
    if job.estado != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El trabajo {job_id} está en estado '{job.estado}'; todavía no hay fichero.",
        )

    # `aget`: el fichero entero viaja desde Redis, y este handler es `async`;
    # con `get` el event loop se quedaba parado lo que durara la transferencia.
    contenido = await (await aget_cache(CACHE_EXPORTS)).aget(clave_cache_export(job_id))
    if not isinstance(contenido, bytes):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="El fichero exportado caducó; vuelve a pedir la exportación.",
        )
    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=int(ctx["user_id"]),
        resource=f"org:{int(ctx['organization_id'])}",
        detail={
            "organization_id": int(ctx["organization_id"]),
            "recurso": "licitaciones",
            "format": "pdf",
            "job_id": job_id,
        },
    )
    return _adjunto(contenido, "application/pdf", get_export_filename("pdf"))


async def _download_pursuits(
    *,
    format: Literal["csv", "excel", "pdf"],
    status_filtro: str | None,
    responsible_user_id: int | None,
    limit: int,
    user: Principal,
    organization_id: int | None = None,
) -> Response:
    """Export del tablero de oportunidades (C6.7).

    **PDF queda fuera**: su maquetación es una tabla por expediente del corpus
    público, y el tablero es otra colección con otras columnas. Reutilizarla
    daría un documento con las cabeceras de una cosa y los datos de otra.

    La sanitización de fórmulas es la misma de siempre
    (`shared.export_safety.sanitize_spreadsheet_record`, dentro de
    `generate_csv`/`generate_excel`): un `decision_reason` que empiece por `=`
    es una fórmula en Excel, y aquí el texto lo escribe el propio equipo — que
    es exactamente el caso en que nadie sospecha del fichero.
    """
    from services.exports import get_export_filename, render_pursuits_export
    from services.organizations import OrganizationAccessError

    _exigir_lectura_del_tablero(user)
    if format == "pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El tablero de oportunidades se exporta en CSV o Excel, no en PDF.",
        )

    try:
        content, media_type, n_rows = await run_db(
            render_pursuits_export,
            int(user["user_id"]),
            formato=format,
            status=status_filtro,
            responsible_user_id=responsible_user_id,
            limit=limit,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    filename = get_export_filename(format, prefix="oportunidades")
    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=int(user["user_id"]),
        resource=f"user:{int(user['user_id'])}",
        detail={"recurso": "pursuits", "format": format, "n_rows": n_rows},
    )
    log.info("export_download", format=format, recurso="pursuits", n_rows=n_rows)
    return _adjunto(content, media_type, filename)


# ---------------------------------------------------------------------------
# Export a CRM (F6.3, D35)
# ---------------------------------------------------------------------------


@router.get(
    "/crm",
    response_class=StreamingResponse,
    summary="Oportunidades en CSV con el mapeo genérico de CRM",
    responses={
        200: {
            "content": {"text/csv": {}},
            "description": (
                "Una fila por oportunidad con las columnas de `docs/integraciones/crm.md` "
                "(cuenta = órgano, etapa traducida al embudo estándar)"
            ),
        },
        403: {"description": "Sin membresía en la organización pedida"},
    },
)
async def download_crm(
    organization_id: int | None = Query(None, ge=1, description="Organización cuyo pipeline"),
    pursuit_status: str | None = Query(
        None, max_length=40, description="Filtro de estado del tablero"
    ),
    responsible_user_id: int | None = Query(None, ge=1, description="Filtro de responsable"),
    limit: int = Query(10000, ge=1, le=50000),
    user: Principal = Depends(require_any_auth),
) -> Response:
    """F6.3 — el tablero de oportunidades en el vocabulario de un CRM.

    D35: CSV con mapeo documentado (Salesforce y Dynamics lo importan sin
    configurar nada) y no un conector nativo. Mismos filtros que el tablero y
    que `GET /exports/download?recurso=pursuits`; lo que cambia son las
    columnas: las nueve de `CABECERAS_CSV`, separadas por comas y en UTF-8 con
    BOM. Solo sale lo del pipeline —ni score ni predicciones— porque un CRM es
    un sistema de terceros.
    """
    from services.exports import get_export_filename
    from services.exports_crm import render_crm_export
    from services.organizations import OrganizationAccessError

    _exigir_lectura_del_tablero(user)
    try:
        content, n_rows = await run_db(
            render_crm_export,
            int(user["user_id"]),
            organization_id=organization_id,
            status=pursuit_status,
            responsible_user_id=responsible_user_id,
            limit=limit,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    await run_db(
        log_event,
        event_type=EXPORT_DOWNLOADED,
        user_id=int(user["user_id"]),
        resource=f"user:{int(user['user_id'])}",
        detail={"recurso": "pursuits", "format": "crm", "n_rows": n_rows},
    )
    log.info("export_download", format="crm", recurso="pursuits", n_rows=n_rows)
    return _adjunto(
        content,
        "text/csv; charset=utf-8",
        get_export_filename("csv", prefix="oportunidades_crm"),
    )


# ---------------------------------------------------------------------------
# Export calendario ICS (Feature D)
# ---------------------------------------------------------------------------


def _ics_escape(value: str) -> str:
    """Escapa caracteres especiales segun RFC 5545 para valores de texto."""
    value = value.replace("\\", "\\\\")
    value = value.replace(";", "\\;")
    value = value.replace(",", "\\,")
    value = value.replace("\n", "\\n")
    value = value.replace("\r", "")
    return value


def _ics_fold(line: str) -> str:
    """Aplica el folding de lineas RFC 5545 (max 75 octetos por linea)."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    result = []
    offset = 0
    while offset < len(encoded):
        chunk = encoded[offset : offset + 75]
        result.append(chunk.decode("utf-8", errors="replace"))
        offset += 75
    return "\r\n ".join(result)


def _safe_ics_url(value: object) -> str | None:
    """Return an HTTPS URI suitable for a URL property, never a new ICS line."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or any(ord(char) < 32 or ord(char) == 127 for char in candidate):
        return None
    parsed = urlsplit(candidate)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return candidate


def _generate_ics(items: list[dict[str, Any]], cal_name: str = "Tenderflow") -> str:
    """Genera contenido ICS (iCalendar) para una lista de eventos.

    Cada item debe tener: uid, dtstart (str ISO), summary, description, url.
    """
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Tenderflow//ES",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for item in items:
        uid = _ics_escape(str(item.get("uid", "")))
        dtstart = str(item.get("dtstart", "")).replace("-", "").replace(":", "")[:8]
        summary = _ics_escape(str(item.get("summary", "")))
        description = _ics_escape(str(item.get("description", "")))
        url = _safe_ics_url(item.get("url"))

        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now}",
            f"DTSTART;VALUE=DATE:{dtstart}" if dtstart else "DTSTART;VALUE=DATE:20000101",
            f"SUMMARY:{summary}",
        ]
        if description:
            lines.append(f"DESCRIPTION:{description}")
        if url is not None:
            lines.append(f"URL:{url}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(ln) for ln in lines) + "\r\n"


_repo_watchlist = WatchlistRepository()


_API_KEY_OPCIONAL = APIKeyHeader(name="X-API-Key", auto_error=False)
_PREFIJO_FIRMA_CALENDARIO = b"calendario-ics:"
_MAX_EVENTOS_CALENDARIO = 2000


def _firma_calendario(user_id: int) -> str:
    """Firma HMAC del usuario para el enlace de suscripción (``kid.sig``)."""
    from shared.signing import sign

    return sign(_PREFIJO_FIRMA_CALENDARIO + str(int(user_id)).encode("ascii"))


def _verificar_firma_calendario(user_id: int, token: str) -> bool:
    from shared.signing import verify

    return verify(_PREFIJO_FIRMA_CALENDARIO + str(int(user_id)).encode("ascii"), token)


def _eventos_calendario(
    user_id: int,
    organization_id: int,
    *,
    max_events: int = _MAX_EVENTOS_CALENDARIO,
) -> list[dict[str, Any]]:
    """Eventos ICS del usuario: pursuits abiertos primero, favoritos después.

    Un expediente que es a la vez pursuit y favorito sale una sola vez, como
    pursuit: es el que lleva responsable y próxima acción.

    ``organization_id`` no es decorativa: los favoritos se leen con el mismo
    predicado de visibilidad que ``GET /watchlist/items``. Hasta 2026-09 esta
    función ejecutaba su propio SQL en la ruta, filtrando sólo por la clave
    del usuario —sin organización ni visibilidad— y lo hacía además desde
    un endpoint alcanzable con un enlace firmado de larga vida, sin sesión.

    Acotado a ``max_events`` (2000 por defecto) para evitar calendarios
    desbocados en cuentas con muchos expedientes o favoritos.
    """
    from db.repositories.pursuits import PursuitRepository

    events: list[dict[str, Any]] = []
    con_pursuit: set[str] = set()
    for row in PursuitRepository().calendar_rows(user_id):
        if len(events) >= max_events:
            break
        id_ext = str(row.get("licitacion_id", ""))
        con_pursuit.add(id_ext)
        titulo = str(row.get("titulo") or id_ext)[:200]
        url = str(row.get("url") or "")
        organizacion = str(row.get("organization_name") or "")
        pursuit_id = int(row["pursuit_id"])
        descripcion = f"Oportunidad #{pursuit_id}"
        if organizacion:
            descripcion += f" · {organizacion}"
        if row.get("fecha_limite"):
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-plazo@tenderflow",
                    "dtstart": str(row["fecha_limite"])[:10],
                    "summary": f"Plazo: {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )
        if row.get("next_action_due"):
            accion = str(row.get("next_action") or "Próxima acción")[:120]
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-accion@tenderflow",
                    "dtstart": str(row["next_action_due"])[:10],
                    "summary": f"Acción: {accion} · {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )
        if row.get("fecha_fin"):
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-fin@tenderflow",
                    "dtstart": str(row["fecha_fin"])[:10],
                    "summary": f"Fin contrato: {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )

    if len(events) < max_events:
        # Los demás plazos del pliego. Solo los que tienen fecha, y el calculado
        # lo dice en el título: en un calendario ajeno nadie ve la agenda.
        for pendiente in hitos_pendientes(hoy_peninsular(), miembro_user_id=user_id):
            if len(events) >= max_events:
                break
            fila, hito = pendiente.fila, pendiente.hito
            if hito.fecha is None:
                continue
            titulo = str(fila["titulo"] or fila["licitacion_id"])[:200]
            calculado = " (fecha calculada)" if hito.origen_fecha == "calculada" else ""
            pagina = f", página {hito.cita.page_number}" if hito.cita else ""
            origen = hito.explicacion or "Fecha escrita en el pliego."
            events.append(
                {
                    "uid": f"pursuit-{fila['pursuit_id']}-hito-{hito.clave}@tenderflow",
                    "dtstart": hito.fecha.isoformat(),
                    "summary": f"{hito.nombre[:120]}{calculado}: {titulo}",
                    "description": f"Oportunidad #{fila['pursuit_id']} · "
                    f"{fila['organization_name']} · Licitacion: {fila['licitacion_id']}\n"
                    f"Pliego{pagina}: {hito.texto[:500]}\n{origen}",
                    "url": fila["url"] or "",
                }
            )

        for favorito in _repo_watchlist.calendar_items(user_id, organization_id):
            if len(events) >= max_events:
                break
            id_ext = str(favorito.get("id_externo", ""))
            if id_ext in con_pursuit:
                continue
            titulo = str(favorito.get("titulo") or id_ext)[:200]
            url = str(favorito.get("url") or "")
            for field, label in (("fecha_limite", "Plazo"), ("fecha_fin", "Fin contrato")):
                raw = favorito.get(field)
                if not raw:
                    continue
                events.append(
                    {
                        "uid": f"{id_ext}-{field}@tenderflow",
                        "dtstart": str(raw)[:10],
                        "summary": f"{label}: {titulo}",
                        "description": f"Favorito · Licitacion: {id_ext}",
                        "url": url,
                    }
                )
    return events[:max_events]


async def _organizacion_del_calendario(user_id: int) -> int:
    """Organización con la que se leen los favoritos del calendario.

    Siempre la **personal** del usuario, y por una razón concreta: el enlace de
    suscripción es una URL firmada que no lleva —ni puede llevar sin invalidar
    los enlaces ya emitidos— un ``organization_id``. Si el contador de
    ``/calendario/enlace`` y el contenido de ``/calendario.ics`` resolvieran la
    organización de formas distintas, el usuario vería un número que no
    corresponde con su calendario. Los pursuits, que son el grueso del ICS, no
    dependen de esto: se leen por ``user_id``.
    """
    organization_id, _rol = await resolver_organizacion(user_id, None)
    return organization_id


@router.get(
    "/calendario/enlace",
    response_model=CalendarioEnlace,
    summary="Enlace de suscripción al calendario de compromisos",
)
async def calendario_enlace(
    response: Response,
    ctx: Principal = Depends(require_any_auth),
) -> CalendarioEnlace:
    """Ruta firmada para suscribirse desde Google/Apple/Outlook, y cuántos
    eventos devolvería hoy. El cliente antepone su propio origen: el mismo
    host que sirve la consola proxya ``/api`` a esta API."""
    from urllib.parse import urlencode

    # El cuerpo es una credencial bearer: ningún caché, ni el del navegador.
    response.headers["Cache-Control"] = "private, no-store"
    _exigir_lectura_del_tablero(ctx)

    user_id = int(ctx["user_id"])
    organization_id = await _organizacion_del_calendario(ctx["user_id"])
    eventos = await run_db(_eventos_calendario, user_id, organization_id)
    query = urlencode({"u": user_id, "t": _firma_calendario(user_id)})
    # Emitir el enlace firmado es dar acceso sin sesión al calendario: se
    # anota como cualquier otra credencial. La firma no viaja al rastro.
    await run_db(
        log_event,
        event_type=EXPORT_CALENDAR_LINK_CREATED,
        user_id=user_id,
        resource=f"user:{user_id}",
        detail={"organization_id": organization_id, "eventos": len(eventos)},
    )
    return CalendarioEnlace(path=f"/api/v1/exports/calendario.ics?{query}", eventos=len(eventos))


@router.get(
    "/calendario.ics",
    summary="Calendario ICS con los plazos de pursuits y favoritos",
    # response_class=Response evita el content application/json {} por defecto
    # (es un .ics; su contrato lo declara `responses`).
    response_class=Response,
    responses={
        200: {"content": {"text/calendar": {}}, "description": "Archivo iCalendar (.ics)"},
        401: {"description": "Token invalido o ausente"},
    },
    include_in_schema=True,
)
async def calendario_ics(
    api_key_raw: str | None = Security(_API_KEY_OPCIONAL),
    u: int | None = Query(default=None, ge=1, description="Usuario del enlace firmado"),
    t: str | None = Query(default=None, max_length=200, description="Firma del enlace"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> Response:
    """Exporta un archivo .ics con los plazos que importan: los de los pursuits
    abiertos del usuario (fecha límite y próxima acción) y los de sus favoritos.

    Dos formas de autenticarse:

    - Cabecera ``X-API-Key`` (la de siempre; scripts y clientes que admiten
      cabeceras).
    - Enlace firmado ``?u=<user_id>&t=<firma>`` (ver :func:`_firma_calendario`).
      Google Calendar, Apple Calendar y Outlook **no** envían cabeceras
      personalizadas al suscribirse a una URL, así que hasta 2026-09 este
      endpoint era inservible para los tres y ningún componente lo enlazaba.
      La firma es una capacidad acotada a este endpoint: no abre sesión, no es
      una API key y sólo devuelve fechas de compromisos. Un enlace filtrado se
      revoca rotando ``SIGNING_KEY`` (``shared/signing``, con ``kid``).
    """
    from db.users import get_user_by_id

    user_id: int | None = None
    owner: Mapping[str, object] | None = None
    if api_key_raw:
        ctx = await validate_api_key_credential(
            api_key_raw,
            method="GET",
            path="/api/v1/exports/calendario.ics",
            background_tasks=background_tasks,
        )
        if not ctx.has_scope("pursuits:read"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado. Exportar el tablero requiere también el scope pursuits:read.",
            )
        user_id = ctx.user_id
        owner = ctx.owner
    elif u is not None and t and _verificar_firma_calendario(u, t):
        user_id = u
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido o ausente"
        )

    # Todo el trabajo de BD y serialización ICS va al threadpool: este endpoint
    # lo consumen clientes de calendario que refrescan solos cada pocos minutos.
    if owner is None:
        owner = await run_db(get_user_by_id, user_id)
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="API key owner unavailable"
        )

    owner_id = int(str(owner["id"]))
    organization_id = await _organizacion_del_calendario(owner_id)

    def _construir_ics() -> tuple[bytes, int]:
        events = _eventos_calendario(owner_id, organization_id)
        contenido = _generate_ics(events, cal_name="TenderFlow - Compromisos").encode("utf-8")
        return contenido, len(events)

    ics_bytes, n_events = await run_db(_construir_ics)
    log.info("calendario_ics_export", user_id=owner_id, events=n_events)
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="tenderflow.ics"',
            # Con el enlace firmado no hay cookie ni cabecera: el middleware de
            # ETag no la ve como autenticada y no pondría ninguna directiva, así
            # que un proxy intermedio podría guardar el calendario de alguien.
            "Cache-Control": "private, no-store",
        },
    )


__all__ = ["router"]
