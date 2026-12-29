"""Sub-rutas de dirección y actividad del equipo bajo ``/pursuits``."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from api.routes.dual_auth import require_any_auth
from services.carga_equipo import CargaEquipo, guardar_disponibilidad
from services.direccion import CuadroDireccion, FeedActividad
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.plan_capacidad import Disponibilidad, TramoOferta
from services.pursuits import PursuitValidationError
from shared.identity import Principal

router = APIRouter()


@router.get(
    "/pursuits/direccion",
    summary="Cuadro de mando de dirección (F4.2) — solo owner y admin",
    responses={403: {"description": "Dirección es para owner y admin"}},
)
async def get_direccion(
    organization_id: int | None = Query(default=None, ge=1),
    period_from: datetime | None = Query(
        default=None, description="Inicio de la ventana de **cierres** (incluido)"
    ),
    period_to: datetime | None = Query(
        default=None, description="Fin de la ventana de cierres (excluido); sin él, ahora"
    ),
    ctx: Principal = Depends(require_any_auth),
) -> CuadroDireccion:
    """El control de rol está **en el servicio**, no en el rail.

    Un `member` que teclee la URL recibe 403, no una pantalla sin enlace: un
    rail sin enlace es una sugerencia, esto es un permiso.

    Cada tarjeta lleva universo, `n` y mínimo; por debajo del mínimo sale sin
    `valor` y con la `nota` que dice por qué, nunca con un número inventado.
    Con ventana, cada tarjeta trae además la del mismo periodo de hace un año
    y la diferencia (`anterior`, `delta`). Los datos de preventa, como los
    costes de la oferta, solo se muestran con sesión personal.
    """
    from api.routes import pursuits as _facade

    try:
        cuadro = await _facade.run_db(
            _facade.cuadro_de_direccion,
            int(ctx["user_id"]),
            organization_id,
            period_from=period_from,
            period_to=period_to,
        )
        if ctx.get("auth_method") == "api_key":
            return cuadro.model_copy(
                update={
                    "preventa": None,
                    "margen_ponderado_eur": None,
                    "con_margen_ponderado": 0,
                    "ofertas_abiertas": 0,
                    "retrospectiva": [],
                }
            )
        return cuadro
    except OrganizationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/pursuits/direccion/carga",
    summary="Carga del equipo: abiertas y avisos por responsable — solo owner y admin",
    responses={403: {"description": "Dirección es para owner y admin"}},
)
async def get_direccion_carga(
    organization_id: int | None = Query(default=None, ge=1),
    simular_persona: int | None = Query(default=None, ge=1),
    simular_horas: float | None = Query(default=None, gt=0, le=10000, multiple_of=0.01),
    simular_cierre: date | None = Query(default=None),
    ctx: Principal = Depends(require_any_auth),
) -> CargaEquipo:
    """Quién tiene qué abierto hoy y qué de eso pide atención.

    Mismo permiso que el cuadro, comprobado en el servicio. Una fila por
    miembro activo, también los que no tienen nada abierto. Con sesión personal
    incluye planificación y admite simular una oferta sin guardar cambios.
    """
    from api.routes import pursuits as _facade

    personal = ctx.get("auth_method") != "api_key"

    def _carga() -> CargaEquipo:
        simulacion = None
        if any(v is not None for v in (simular_persona, simular_horas, simular_cierre)):
            if not personal:
                raise HTTPException(status_code=403, detail="Necesitas una sesión personal.")
            if None in (simular_persona, simular_horas, simular_cierre):
                raise HTTPException(status_code=422, detail="Indica persona, horas y cierre.")
            simulacion = TramoOferta(
                user_id=simular_persona, horas=simular_horas, limite=simular_cierre
            )
        return _facade.carga_del_equipo(
            int(ctx["user_id"]),
            organization_id,
            incluir_plan=personal,
            simulacion=simulacion,
        )

    try:
        return await _facade.run_db(_carga)
    except (OrganizationPermissionError, OrganizationAccessError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.put(
    "/pursuits/direccion/carga",
    summary="Disponibilidad semanal y días de ausencia de un miembro",
    responses={403: {"description": "Solo dirección con sesión personal y miembro activo"}},
)
async def put_direccion_carga(
    body: Disponibilidad,
    organization_id: int = Query(ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> Disponibilidad:
    from api.routes import pursuits as _facade

    if ctx.get("auth_method") == "api_key":
        raise HTTPException(status_code=403, detail="Necesitas una sesión personal.")
    try:
        return await _facade.run_db(
            guardar_disponibilidad, int(ctx["user_id"]), organization_id, body
        )
    except (OrganizationPermissionError, OrganizationAccessError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get(
    "/pursuits/actividad",
    summary="Feed de lo que hizo el equipo (F4.5)",
    responses={403: {"description": "No perteneces a esa organización"}},
)
async def get_actividad(
    organization_id: int | None = Query(default=None, ge=1),
    antes_de_id: int | None = Query(
        default=None, ge=1, description="Cursor: id del último evento de la página anterior"
    ),
    usuario: int | None = Query(default=None, ge=1, description="Filtrar por quién lo hizo"),
    limit: int = Query(50, ge=1, le=200),
    ctx: Principal = Depends(require_any_auth),
) -> FeedActividad:
    """Paginado **por cursor de id** y no por `offset`.

    El ledger es append-only, así que el id ya es el orden temporal; con
    `created_at` dos eventos del mismo segundo podrían repetirse o perderse
    entre páginas.

    Un `member` recibe el feed acotado a los eventos que puede ver, y la
    respuesta lo declara (`filtrado_por_rol`) en vez de dejarle creer que no
    ha pasado nada.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.actividad_de_organizacion,
            int(ctx["user_id"]),
            organization_id=organization_id,
            antes_de_id=antes_de_id,
            solo_usuario=usuario,
            limit=limit,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
