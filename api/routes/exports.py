"""Exportación de datos: descarga síncrona (CSV/Excel/PDF) y calendario ICS.

* ``GET /exports/download`` — devuelve el fichero en la propia respuesta.
* ``GET /exports/calendario/enlace`` — ruta firmada de suscripción al calendario.
* ``GET /exports/calendario.ics`` — el calendario, por cabecera o enlace firmado.

El tablero de oportunidades (con ``GET /exports/crm``) vive en
``_exports_tablero.py`` y el calendario en ``_exports_calendario.py``.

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

from collections.abc import Mapping, Sequence
from typing import Any, Literal, TypeGuard

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    status,
)
from fastapi.responses import JSONResponse, Response, StreamingResponse

from api.concurrency import run_db
from api.routes import _exports_calendario, _exports_tablero
from api.routes._exports_comun import _adjunto
from api.routes._exports_tablero import _download_pursuits
from api.routes.dual_auth import require_any_auth
from api.tenancy import require_organization, resolve_organization_ctx
from config.settings import jobs_export_umbral_filas
from db.audit import log_event
from observability.logging import get_logger

# `build_pdf_export` (consulta + maquetado) vive en `services/exports.py`: la
# ejecutan esta ruta y el worker de la cola, y el worker no puede importar
# `api/routes/` para hacerlo. El maquetador, en `services/pdf_tabular.py`.
from services.exports import SeccionExport, build_pdf_export
from shared.audit_events import EXPORT_DOWNLOADED
from shared.dto import JobEstadoDTO
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/exports", tags=["exports"])

_RECURSOS_SECCION: frozenset[str] = frozenset(
    {"competidores", "utes", "geografia", "organos", "tecnologias"}
)


def _es_recurso_seccion(recurso: object) -> TypeGuard[SeccionExport]:
    return isinstance(recurso, str) and recurso in _RECURSOS_SECCION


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


router.include_router(_exports_tablero.router)
router.include_router(_exports_calendario.router)


__all__ = ["router"]
