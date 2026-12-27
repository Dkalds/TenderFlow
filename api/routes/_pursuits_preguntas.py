"""Sub-rutas de las preguntas al órgano (CU-48) bajo ``/pursuits``.

Leer el pliego va en ``run_db`` y contrastarlo en ``run_cpu``: son cientos de
páginas y no deben retener una conexión. Las escrituras devuelven solo la
pregunta que cambian, así que no vuelven a leer el pliego; adoptar una propuesta
sí, porque su texto lo pone el servidor.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.concurrency import run_cpu, run_db
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.preguntas_organo import (
    CambiosPregunta,
    PreguntaOrgano,
    PreguntaOrganoCrear,
    PreguntasOrgano,
    cambiar_pregunta,
    crear_pregunta,
    leer_preguntas,
    revisar_preguntas,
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
        lectura = await run_db(
            leer_preguntas, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
        return await run_cpu(revisar_preguntas, lectura)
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
) -> PreguntaOrgano:
    """No envía nada al órgano: queda como borrador del equipo."""
    user_id = int(ctx["user_id"])
    try:
        revision = None
        if body.propuesta is not None:
            lectura = await run_db(
                leer_preguntas, user_id, pursuit_id, organization_id=organization_id
            )
            revision = await run_cpu(revisar_preguntas, lectura)
        return await run_db(
            crear_pregunta,
            user_id,
            pursuit_id,
            body,
            revision,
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
) -> PreguntaOrgano:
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
