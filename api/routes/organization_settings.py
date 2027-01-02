"""Configuración de producto por organización.

Vive aparte de ``api/routes/organizations.py`` —donde están el resto de rutas
de organizaciones— porque es la única superficie que escribe en
``organizations.settings_json`` y conviene que su contrato se lea entero en un
sitio.

Dos cosas, con dos almacenes distintos y a propósito:

- ``/organizations/{id}/settings`` — las familias del diccionario que vende la
  organización, en ``organizations.settings_json``.
- ``/organizations/{id}/report-schedule`` — cuándo sale el informe semanal
  (T6), en su propia tabla (``organization_report_schedules``, v132). No entra
  en ``settings_json`` porque el scheduler la consulta por día y hora en cada
  pasada: buscar dentro de un JSON de todas las organizaciones para saber a
  quién le toca el lunes sería un escaneo completo cada cuatro horas.
- ``/organizations/{id}/plantilla-tareas`` — las tareas que se crean al pasar
  una oportunidad a ``preparing`` (F4.6), en ``plantillas_organizacion``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from api.routes.organizations_capacidad import invalidar_ranking
from db.audit import log_event
from services.informes import guardar_programacion, leer_programacion, vista_previa
from services.organizations import get_settings, update_settings
from services.plantilla_tareas import (
    PlantillaTareas,
    PlantillaTareasOut,
    guardar_plantilla,
    leer_plantilla,
)
from shared.audit_events import ORG_SETTINGS_UPDATED
from shared.dto import (
    OrganizationSettings,
    OrganizationSettingsOut,
    ReportSchedule,
    ReportScheduleOut,
    VistaInformeOut,
)
from shared.identity import Principal

router = APIRouter(tags=["pursuits"])


def _para(ctx: Principal, ajustes: OrganizationSettingsOut) -> OrganizationSettingsOut:
    """Sin ``datos_licitador`` si llama una clave: nombre y contacto de quien firma.

    Las claves que ya leían esta ruta se concedieron antes de que lo llevara.
    """
    if ctx["auth_method"] == "session":
        return ajustes
    return ajustes.model_copy(update={"datos_licitador": None})


@router.get(
    "/organizations/{organization_id}/settings",
    response_model=OrganizationSettingsOut,
    summary="Configuración de la organización (familias tecnológicas)",
)
async def get_organization_settings(
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> OrganizationSettingsOut:
    return _para(ctx, await run_db(get_settings, int(ctx["user_id"]), organization_id))


@router.put(
    "/organizations/{organization_id}/settings",
    response_model=OrganizationSettingsOut,
    summary="Cambiar la configuración de la organización (owner/admin)",
)
async def put_organization_settings(
    organization_id: int,
    body: OrganizationSettings,
    objetivo_anio: int | None = Query(
        default=None,
        ge=1,
        description="De qué año es el `objetivo_anual_eur` del cuerpo: este o el pasado. "
        "Sin él, el año en curso.",
    ),
    ctx: Principal = Depends(require_any_auth),
) -> OrganizationSettingsOut:
    """Cambia solo las claves que vienen en el cuerpo; las demás se quedan como están.

    Para vaciar una se manda vacía (`[]`, `{}` o `null`). Corregir el objetivo del año
    pasado (`objetivo_anio`) no cambia el vigente, que es el que devuelve la respuesta.
    """
    if ctx["auth_method"] != "session":
        # Una clave lo lee vacío: si devuelve lo que leyó, no puede borrarlo.
        body = OrganizationSettings.model_validate(
            body.model_dump(exclude={"datos_licitador"}, exclude_unset=True)
        )
    try:
        guardados = await run_db(
            update_settings,
            int(ctx["user_id"]),
            organization_id,
            body,
            objetivo_anio=objetivo_anio,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await invalidar_ranking(organization_id)
    # Qué claves se tocaron, no su contenido: el rastro dice «cambió la
    # estrategia» y la configuración vigente ya la sirve el GET.
    await run_db(
        log_event,
        event_type=ORG_SETTINGS_UPDATED,
        user_id=int(ctx["user_id"]),
        resource=f"org:{organization_id}",
        detail={
            "organization_id": organization_id,
            "campos": sorted(body.model_fields_set),
            # Corregir un año cerrado no es cambiar el objetivo vigente.
            **({"objetivo_anio": objetivo_anio} if objetivo_anio else {}),
        },
    )
    return _para(ctx, guardados)


# ── Informe semanal programado (T6) ──────────────────────────────────────────


@router.get(
    "/organizations/{organization_id}/report-schedule",
    response_model=ReportScheduleOut,
    summary="Cuándo sale el informe semanal de esta organización",
)
async def get_report_schedule(
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> ReportScheduleOut:
    """Devuelve los valores por defecto cuando todavía no hay programación.

    No crea la fila: quien sólo abre la pantalla a mirar no debería dejar nada
    escrito.
    """
    fila = await run_db(leer_programacion, int(ctx["user_id"]), organization_id)
    return ReportScheduleOut.model_validate(fila)


@router.get(
    "/organizations/{organization_id}/report-schedule/vista-previa",
    response_model=VistaInformeOut,
    summary="Lo que contaría el informe semanal si saliera ahora (owner/admin)",
)
async def get_report_preview(
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> VistaInformeOut:
    """Las cifras del correo, sin enviarlo ni sellar la semana."""
    return await run_db(vista_previa, int(ctx["user_id"]), organization_id)


@router.put(
    "/organizations/{organization_id}/report-schedule",
    response_model=ReportScheduleOut,
    summary="Programar el informe semanal (owner/admin)",
    responses={403: {"description": "El informe lo programa quien puede ver Dirección"}},
)
async def put_report_schedule(
    organization_id: int,
    body: ReportSchedule,
    ctx: Principal = Depends(require_any_auth),
) -> ReportScheduleOut:
    """Activa, cambia el día y la hora, o fija la lista de destinatarios.

    Cambiar la programación **no** reenvía el informe de esta semana: el
    repositorio no toca ``ultimo_envio_at``. Mover el informe del lunes al
    martes es cambiar de día, no pedir dos.
    """
    fila = await run_db(
        guardar_programacion,
        int(ctx["user_id"]),
        organization_id,
        activo=body.activo,
        dia_semana=body.dia_semana,
        hora_utc=body.hora_utc,
        destinatarios=[str(c) for c in (body.destinatarios or [])],
    )
    # Qué se cambió, no a quién se le manda: la lista de destinatarios son
    # correos de personas y el rastro de auditoría no es sitio para copiarlos.
    await run_db(
        log_event,
        event_type=ORG_SETTINGS_UPDATED,
        user_id=int(ctx["user_id"]),
        resource=f"org:{fila['organization_id']}",
        detail={
            "organization_id": fila["organization_id"],
            "campos": ["report_schedule"],
            "activo": body.activo,
            "dia_semana": body.dia_semana,
            "hora_utc": body.hora_utc,
            "destinatarios": len(body.destinatarios or []),
        },
    )
    return ReportScheduleOut.model_validate(fila)


# ── Plantilla de tareas por etapa (F4.6) ─────────────────────────────────────


@router.get(
    "/organizations/{organization_id}/plantilla-tareas",
    response_model=PlantillaTareasOut,
    summary="Tareas que se crean al pasar una oportunidad a «preparando oferta»",
)
async def get_plantilla_tareas(
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> PlantillaTareasOut:
    """Cualquier miembro la lee; `puede_editar` dice si además la cambia."""
    return await run_db(leer_plantilla, int(ctx["user_id"]), organization_id)


@router.put(
    "/organizations/{organization_id}/plantilla-tareas",
    response_model=PlantillaTareasOut,
    summary="Cambiar la plantilla de tareas (owner/admin)",
    responses={403: {"description": "Solo owner o admin cambian la plantilla"}},
)
async def put_plantilla_tareas(
    organization_id: int,
    body: PlantillaTareas,
    ctx: Principal = Depends(require_any_auth),
) -> PlantillaTareasOut:
    """Sustituye la plantilla entera. No toca las tareas ya creadas."""
    guardada = await run_db(guardar_plantilla, int(ctx["user_id"]), organization_id, body)
    # Cuántas tareas, no cuáles: los títulos son el método del equipo y el
    # rastro de auditoría sólo necesita saber que cambió.
    await run_db(
        log_event,
        event_type=ORG_SETTINGS_UPDATED,
        user_id=int(ctx["user_id"]),
        resource=f"org:{guardada.organization_id}",
        detail={
            "organization_id": guardada.organization_id,
            "campos": ["plantilla_tareas"],
            "tareas": len(guardada.tareas),
        },
    )
    return guardada
