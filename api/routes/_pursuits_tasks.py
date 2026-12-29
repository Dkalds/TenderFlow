"""Sub-rutas de tareas de oportunidad (C6.1) bajo ``/pursuits``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.concurrency import run_db
from api.routes._pursuits_schemas import PursuitTaskCreate, PursuitTaskOut, PursuitTaskPatch
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuits import PursuitNotFoundError
from shared.identity import Principal

#: Rutas estáticas (deben declararse antes de ``/pursuits/{pursuit_id}``).
static_router = APIRouter()
router = APIRouter()


@static_router.get("/pursuits/tasks/agenda", response_model=list[PursuitTaskOut])
async def get_tasks_agenda(
    organization_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: Principal = Depends(require_any_auth),
) -> list[PursuitTaskOut]:
    """Tareas abiertas de la organización por urgencia (Mi Pipeline → Agenda)."""
    from services.pursuit_tasks import agenda

    try:
        filas = await run_db(
            agenda, int(ctx["user_id"]), organization_id=organization_id, limit=limit
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return [PursuitTaskOut.model_validate(f) for f in filas]


@router.get("/pursuits/{pursuit_id}/tasks", response_model=list[PursuitTaskOut])
async def get_pursuit_tasks(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> list[PursuitTaskOut]:
    """Tareas de la oportunidad: abiertas primero y por vencimiento."""
    from services.pursuit_tasks import list_tasks

    try:
        filas = await run_db(
            list_tasks, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [PursuitTaskOut.model_validate(f) for f in filas]


@router.post(
    "/pursuits/{pursuit_id}/tasks",
    response_model=PursuitTaskOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_pursuit_task(
    pursuit_id: int,
    body: PursuitTaskCreate,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitTaskOut:
    """Crea una tarea y recalcula `next_action`, que pasa a derivarse de estas."""
    from services.pursuit_tasks import create_task

    try:
        fila = await run_db(
            create_task,
            int(ctx["user_id"]),
            pursuit_id,
            titulo=body.titulo,
            horas_estimadas=body.horas_estimadas,
            dependencias=body.dependencias,
            responsable_user_id=body.responsable_user_id,
            vence=body.vence,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PursuitTaskOut.model_validate(fila)


@router.patch("/pursuits/{pursuit_id}/tasks/{task_id}", response_model=PursuitTaskOut)
async def patch_pursuit_task(
    pursuit_id: int,
    task_id: int,
    body: PursuitTaskPatch,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitTaskOut:
    from services.pursuit_tasks import PursuitTaskNotFoundError, update_task

    try:
        fila = await run_db(
            update_task,
            int(ctx["user_id"]),
            pursuit_id,
            task_id,
            organization_id=organization_id,
            titulo=body.titulo,
            horas_estimadas=body.horas_estimadas,
            dependencias=body.dependencias,
            limpiar_horas=bool(body.limpiar_horas),
            responsable_user_id=body.responsable_user_id,
            vence=body.vence,
            estado=body.estado,
            limpiar_responsable=body.limpiar_responsable,
            limpiar_vence=body.limpiar_vence,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PursuitNotFoundError, PursuitTaskNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PursuitTaskOut.model_validate(fila)


@router.delete(
    "/pursuits/{pursuit_id}/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_pursuit_task(
    pursuit_id: int,
    task_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> None:
    from services.pursuit_tasks import PursuitTaskNotFoundError, delete_task

    try:
        await run_db(
            delete_task,
            int(ctx["user_id"]),
            pursuit_id,
            task_id,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PursuitNotFoundError, PursuitTaskNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
