"""Sub-rutas del coste y el margen de la oferta (CU-44) bajo ``/pursuits``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from services.coste_oferta import (
    MAX_LINEAS,
    CosteOferta,
    LineaCosteIn,
    coste_de_pursuit,
    guardar_coste,
)
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuits import PursuitConflictError, PursuitNotFoundError
from shared.identity import Principal

router = APIRouter()


class CosteOfertaIn(BaseModel):
    """El conjunto completo de líneas, no un alta suelta."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    lineas: list[LineaCosteIn] = Field(max_length=MAX_LINEAS)


@router.get(
    "/pursuits/{pursuit_id}/costes",
    summary="Coste de la oferta y margen en cada precio",
    responses={403: {"description": "La oportunidad es de otra organización"}},
)
async def get_pursuit_costes(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> CosteOferta:
    """Sin líneas no trae margen: falta el coste. Los importes van sin IVA."""
    try:
        return await run_db(
            coste_de_pursuit, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put(
    "/pursuits/{pursuit_id}/costes",
    summary="Reemplazar las líneas de coste de la oferta",
    responses={
        403: {"description": "La oportunidad es de otra organización, o solo tienes lectura"},
        409: {"description": "Alguien guardó la oportunidad antes"},
    },
)
async def put_pursuit_costes(
    pursuit_id: int,
    body: CosteOfertaIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> CosteOferta:
    try:
        return await run_db(
            guardar_coste,
            int(ctx["user_id"]),
            pursuit_id,
            lineas=body.lineas,
            expected_version=body.expected_version,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PursuitConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
