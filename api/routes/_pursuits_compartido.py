"""Sub-rutas de enlaces compartibles revocables de comité (CU-40, CU-44)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuit_share_links import (
    DEFAULT_DIAS_VALIDEZ,
    MAX_DIAS_VALIDEZ,
    DossierCompartido,
    EnlaceCompartidoCreado,
    EnlaceCompartidoOut,
    crear_enlace,
    leer_dossier_compartido,
    listar_enlaces,
    revocar_enlace,
)
from services.pursuits import PursuitNotFoundError
from shared.dto import StatusOk
from shared.identity import Principal

static_router = APIRouter()
router = APIRouter()


class EnlaceCompartidoIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    etiqueta: str | None = Field(default=None, max_length=120)
    dias_validez: int = Field(default=DEFAULT_DIAS_VALIDEZ, ge=1, le=MAX_DIAS_VALIDEZ)


class EnlacesCompartidosResult(BaseModel):
    items: list[EnlaceCompartidoOut]


@static_router.get(
    "/pursuits/compartido/{token}",
    response_model=DossierCompartido,
    summary="Leer un dossier de comité compartido por enlace temporal (sin costes internos)",
    responses={404: {"description": "Enlace inexistente, caducado o revocado"}},
)
async def get_dossier_compartido(token: str) -> DossierCompartido:
    dossier = await run_db(leer_dossier_compartido, token)
    if dossier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El enlace compartido no es válido o ha caducado.",
        )
    return dossier


@router.get(
    "/pursuits/{pursuit_id}/enlaces-compartidos",
    response_model=EnlacesCompartidosResult,
    summary="Listar los enlaces compartidos de comité de una oportunidad",
)
async def get_pursuit_enlaces_compartidos(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> EnlacesCompartidosResult:
    try:
        items = await run_db(
            listar_enlaces, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
        return EnlacesCompartidosResult(items=items)
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/pursuits/{pursuit_id}/enlaces-compartidos",
    response_model=EnlaceCompartidoCreado,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un enlace compartido de solo lectura para comité o socios de UTE",
)
async def post_pursuit_enlace_compartido(
    pursuit_id: int,
    body: EnlaceCompartidoIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> EnlaceCompartidoCreado:
    try:
        return await run_db(
            crear_enlace,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
            etiqueta=body.etiqueta,
            dias_validez=body.dias_validez,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete(
    "/pursuits/{pursuit_id}/enlaces-compartidos/{link_id}",
    response_model=StatusOk,
    summary="Revocar un enlace compartido de comité",
)
async def delete_pursuit_enlace_compartido(
    pursuit_id: int,
    link_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> StatusOk:
    try:
        ok = await run_db(
            revocar_enlace,
            int(ctx["user_id"]),
            pursuit_id,
            link_id,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="Enlace compartido no encontrado.")
    return StatusOk(status="ok")
