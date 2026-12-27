"""Sub-rutas de los documentos del kit prerrellenados (CU-46) bajo ``/pursuits``."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from services.documentos_kit import DocumentoKit, documento_docx, documento_kit
from services.docx_minimo import CONTENT_TYPE_DOCX
from services.kit_presentacion import TipoPlantilla
from services.organizations import OrganizationAccessError
from services.pursuits import PursuitNotFoundError
from shared.identity import Principal

router = APIRouter()

#: Solo lo usa la oferta económica; sin él, el IVA y el total salen por completar.
_IvaPct = Annotated[
    Decimal | None,
    Query(ge=0, le=100, max_digits=5, decimal_places=2, description="Tipo de IVA, en %"),
]


@router.get(
    "/pursuits/{pursuit_id}/kit/documentos/{plantilla}.docx",
    response_class=Response,
    summary="Documento del kit prerrellenado, en Word",
    responses={
        200: {"content": {CONTENT_TYPE_DOCX: {}}, "description": "El documento de Word"},
        403: {"description": "La oportunidad es de otra organización"},
        404: {"description": "La oportunidad no existe"},
    },
)
async def get_pursuit_documento_docx(
    pursuit_id: int,
    plantilla: TipoPlantilla,
    iva_pct: _IvaPct = None,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> Response:
    """Texto fijo más los datos guardados; lo que falta va marcado «[Completar: …]»."""
    try:
        docx = await run_db(
            documento_docx,
            int(ctx["user_id"]),
            pursuit_id,
            plantilla,
            iva_pct=iva_pct,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    nombre = f"{plantilla.replace('_', '-')}-oportunidad-{pursuit_id}.docx"
    return Response(
        content=docx,
        media_type=CONTENT_TYPE_DOCX,
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get(
    "/pursuits/{pursuit_id}/kit/documentos/{plantilla}",
    summary="Qué le falta a un documento del kit y si el pliego trae su propio modelo",
    responses={
        403: {"description": "La oportunidad es de otra organización"},
        404: {"description": "La oportunidad no existe"},
    },
)
async def get_pursuit_documento(
    pursuit_id: int,
    plantilla: TipoPlantilla,
    iva_pct: _IvaPct = None,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> DocumentoKit:
    """Los mismos huecos que saldrán marcados en el ``.docx`` con ese ``iva_pct``."""
    try:
        return await run_db(
            documento_kit,
            int(ctx["user_id"]),
            pursuit_id,
            plantilla,
            iva_pct=iva_pct,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
