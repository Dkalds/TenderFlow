"""Exportación del tablero de oportunidades: CSV/Excel (C6.7) y CRM (F6.3)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response, StreamingResponse

from api.concurrency import run_db
from api.routes._exports_comun import _adjunto, _exigir_lectura_del_tablero
from api.routes.dual_auth import require_any_auth
from db.audit import log_event
from observability.logging import get_logger
from shared.audit_events import EXPORT_DOWNLOADED
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter()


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
