"""Sub-rutas de las preguntas al órgano (CU-48) bajo ``/pursuits``.

Las tres devuelven la lista entera: la lleva todo el equipo, y la respuesta de
un cambio trae también lo que han anotado los demás.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.preguntas_organo import (
    CambiosPregunta,
    PreguntaOrganoCrear,
    PreguntasOrgano,
    cambiar_pregunta,
    crear_pregunta,
    preguntas_de_pursuit,
)
from services.pursuits import PursuitNotFoundError, PursuitValidationError
from shared.identity import Principal

router = APIRouter()


@router.get(
    "/pursuits/{pursuit_id}/preguntas",
    summary="Preguntas al órgano: las del equipo, las propuestas y el plazo",
    responses={403: {"description": "La oportunidad es de otra organización"}},
)
async def get_pursuit_preguntas(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PreguntasOrgano:
    """Lo anotado por el equipo y las contradicciones del pliego, con sus citas."""
    try:
        return await run_db(
            preguntas_de_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/pursuits/{pursuit_id}/preguntas",
    status_code=status.HTTP_200_OK,
    summary="Anotar una pregunta, o adoptar o descartar una propuesta",
    responses={
        403: {"description": "La oportunidad es de otra organización o tu rol es de lectura"},
        422: {"description": "Falta el texto o la propuesta ya no existe"},
    },
)
async def post_pursuit_pregunta(
    pursuit_id: int,
    body: PreguntaOrganoCrear,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PreguntasOrgano:
    """No envía nada al órgano: queda como borrador del equipo."""
    try:
        return await run_db(
            crear_pregunta,
            int(ctx["user_id"]),
            pursuit_id,
            body,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch(
    "/pursuits/{pursuit_id}/preguntas/{clave}",
    summary="Corregir una pregunta o registrar su envío, su respuesta o su descarte",
    responses={
        403: {"description": "La oportunidad es de otra organización o tu rol es de lectura"},
        422: {"description": "Falta la fecha o la respuesta que pide ese estado"},
    },
)
async def patch_pursuit_pregunta(
    pursuit_id: int,
    clave: str,
    body: CambiosPregunta,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PreguntasOrgano:
    """Cada cambio es un evento más del historial: corregir no borra lo anterior."""
    try:
        return await run_db(
            cambiar_pregunta,
            int(ctx["user_id"]),
            pursuit_id,
            clave,
            body,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
