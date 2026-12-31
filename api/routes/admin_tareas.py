"""Admin — las tareas automáticas, qué versión hay en producción y lanzar una a mano.

- ``GET /admin/tareas``: cada workflow programado con su última ejecución, y el commit
  que sirven la API y el MCP frente al último integrado. El de la web lo sabe ella.
- ``POST /admin/tareas/{workflow}/lanzar``: encola uno de una lista cerrada en
  ``master``, sin entradas. Queda en ``audit_log`` (``task.launched``).

Solo administradores de la plataforma: las tareas son comunes a todas las organizaciones.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, Field

from api.concurrency import run_db, run_io
from api.routes.dual_auth import require_admin
from db.audit import log_event
from observability.logging import get_logger
from services import tareas_automaticas as tareas
from shared.audit_events import TASK_LAUNCHED
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/admin/tareas", tags=["admin"])

Resultado = Literal["bien", "fallo", "cancelada", "omitida"]


class TareaAutomatica(BaseModel):
    """Un workflow programado y lo que se sabe de él."""

    #: Nombre del fichero; identifica la tarea al lanzarla.
    workflow: str
    nombre: str
    que_hace: str
    #: Cada cuánto debería correr, en claro («cada 4 horas»).
    cada: str
    lanzable: bool
    leida: bool = Field(description="False si GitHub no contestó por esta: no se sabe nada más.")
    deshabilitada: bool
    atrasada: bool = Field(description="Lleva más de lo esperado sin correr.")
    en_curso_desde: datetime | None = None
    ultima_at: datetime | None = Field(
        None, description="La última que terminó. Leída y sin fecha: aún no ha corrido."
    )
    resultado: Resultado | None = Field(
        None, description="`omitida`: se saltaron todas las que se han leído."
    )
    texto_si_falla: str | None = Field(
        None, description="Qué decir de un `fallo` que puede no ser de la tarea. Sin él, «Falló»."
    )
    #: La ejecución en GitHub: la que está en curso o, si no, la última.
    url: str | None = None


class EntregaProduccion(BaseModel):
    """La última entrega a producción que llegó a arrancar."""

    commit: str | None = None
    at: datetime
    en_curso: bool
    resultado: Resultado | None = None
    url: str


class VersionesServidas(BaseModel):
    """Commits cortos. ``None`` es «sin dato», no «al día»."""

    api: str | None = None
    mcp: str | None = None
    integrado: str | None = Field(None, description="El último commit integrado en `master`.")
    entrega: EntregaProduccion | None = None


class TareasResumen(BaseModel):
    github: Literal["ok", "sin_conexion", "sin_respuesta"] = Field(
        description="`sin_conexion`: falta la credencial. `sin_respuesta`: no contestó o no la aceptó."
    )
    consultado_at: datetime
    tareas: list[TareaAutomatica]
    versiones: VersionesServidas


class TareaLanzada(BaseModel):
    workflow: str
    detalle: str


def _tarea(estado: tareas.EstadoTarea) -> TareaAutomatica:
    return TareaAutomatica(
        workflow=estado.tarea.workflow,
        nombre=estado.tarea.nombre,
        que_hace=estado.tarea.que_hace,
        cada=estado.tarea.cada,
        lanzable=estado.tarea.lanzable,
        leida=estado.leida,
        deshabilitada=estado.deshabilitada,
        atrasada=estado.atrasada,
        en_curso_desde=estado.en_curso_desde,
        ultima_at=estado.ultima_at,
        resultado=estado.resultado,
        texto_si_falla=estado.tarea.texto_si_falla,
        url=estado.url,
    )


@router.get("", response_model=TareasResumen, summary="Tareas automáticas y versiones servidas")
async def listar_tareas(_admin: Principal = Depends(require_admin)) -> TareasResumen:
    tablero = await run_io(tareas.tablero)
    versiones = tablero.versiones
    return TareasResumen(
        github=tablero.github,
        consultado_at=tablero.consultado_at,
        tareas=[_tarea(estado) for estado in tablero.tareas],
        versiones=VersionesServidas(
            api=versiones.api,
            mcp=versiones.mcp,
            integrado=versiones.integrado,
            entrega=EntregaProduccion.model_validate(versiones.entrega, from_attributes=True)
            if versiones.entrega
            else None,
        ),
    )


_RECHAZOS: dict[tareas.Lanzamiento, tuple[int, str]] = {
    "en_curso": (
        status.HTTP_409_CONFLICT,
        "Ya hay una en marcha o esperando su turno, de esta tarea o de otra que usa la misma "
        "cola. Espera a que acabe.",
    ),
    "deshabilitada": (
        status.HTTP_409_CONFLICT,
        "Está desactivada en GitHub. Actívala allí antes de lanzarla.",
    ),
    "hace_un_momento": (
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Se acaba de intentar lanzar esta tarea u otra de su misma cola. Espera un minuto.",
    ),
    "sin_conexion": (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "La consola no está conectada con GitHub, así que no puede lanzar tareas.",
    ),
    "sin_respuesta": (
        status.HTTP_502_BAD_GATEWAY,
        "GitHub no responde o no acepta la credencial de la consola. No se ha lanzado nada.",
    ),
    "rechazada": (
        status.HTTP_502_BAD_GATEWAY,
        "GitHub no ha aceptado el lanzamiento. Puede que la aplicación de GitHub no tenga "
        "permiso para lanzar tareas.",
    ),
}


@router.post(
    "/{workflow}/lanzar",
    response_model=TareaLanzada,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Lanzar a mano una tarea automática",
    responses={
        404: {"description": "No existe o no se lanza desde aquí"},
        409: {"description": "Hay una sin terminar en su cola, o está desactivada"},
        429: {"description": "Se intentó lanzar algo de su cola hace menos de un minuto"},
        502: {"description": "GitHub no responde, o no acepta la credencial o el lanzamiento"},
        503: {"description": "Sin credencial de GitHub"},
    },
)
async def lanzar_tarea(
    workflow: str = Path(max_length=100),
    admin: Principal = Depends(require_admin),
) -> TareaLanzada:
    """También con la clave de API de un administrador: el alcance lo limita la lista cerrada."""
    tarea = next((t for t in tareas.TAREAS if t.lanzable and t.workflow == workflow), None)
    if tarea is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Esa tarea no se lanza desde aquí."
        )
    resultado = await run_io(tareas.lanzar, tarea)
    if resultado in ("lanzada", "rechazada"):
        await run_db(
            log_event,
            event_type=TASK_LAUNCHED,
            actor=str(admin.get("user_id", "")),
            user_id=int(admin["user_id"]) if admin.get("user_id") is not None else None,
            resource=f"workflow:{tarea.workflow}",
            outcome="success" if resultado == "lanzada" else "failure",
        )
    log.info("tarea_lanzada_a_mano", workflow=tarea.workflow, resultado=resultado)
    if resultado != "lanzada":
        codigo, detalle = _RECHAZOS[resultado]
        raise HTTPException(
            status_code=codigo,
            detail=detalle,
            headers={"Retry-After": str(tareas.SEGUNDOS_ENTRE_LANZAMIENTOS)}
            if codigo == status.HTTP_429_TOO_MANY_REQUESTS
            else None,
        )
    return TareaLanzada(
        workflow=tarea.workflow,
        detalle=f"«{tarea.nombre}» está en la cola de GitHub. Aparecerá en marcha en unos segundos.",
    )
