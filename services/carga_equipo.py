"""Carga del equipo: quién tiene qué abierto hoy, y qué de eso pide atención.

Es la pregunta de Dirección que el cuadro de resultados no responde: «¿el
equipo está trabajando lo que dijimos que íbamos a trabajar?». Los resultados
miran al pasado (qué se ganó); esto es la foto de hoy (qué hay encima de la
mesa de cada persona), y por eso vive en su propia vista y no en una tarjeta
más.

Cada cifra es un recuento de oportunidades **abiertas**, agregado aquí y no en
la pantalla (ADR-014). Lo que se cuenta como «pide atención» excluye las
presentadas: una oferta entregada espera un resultado, no trabajo de oferta, y
contarla en «sin próxima acción» acusaría a quien ya hizo su parte.

Mismo permiso que el cuadro (owner y admin), comprobado en el servicio con
:func:`services.direccion.direccion_resuelta`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from db.connection import lecturas_agrupadas
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services.direccion import direccion_resuelta
from services.organizations import OrganizationAccessError
from services.plan_capacidad import (
    CargaProxima,
    Disponibilidad,
    PlanCapacidad,
    TramoOferta,
    carga_proxima,
    planificar,
)
from shared.dates import a_fecha, hoy_peninsular, plazo_presentacion

#: Horizonte de «plazo próximo». Catorce días, el mismo que el informe semanal
#: (``services.informes.DIAS_VENCIMIENTO``): preparar una oferta lleva más de
#: una semana.
HORIZONTE_CARGA_DIAS = 14

#: Techo de oportunidades abiertas que lee la carga. Si una organización lo
#: supera, la respuesta lo dice (``truncado``) en vez de enseñar cargas bajas.
CARGA_MAX_OPORTUNIDADES = 500


class CargaResponsable(BaseModel):
    """Lo que tiene abierto una persona, y lo que de eso pide atención."""

    model_config = ConfigDict(extra="forbid")

    #: `None` = oportunidades sin responsable asignado.
    user_id: int | None = None
    nombre: str | None = None
    #: Abiertas en cualquier etapa, presentadas incluidas.
    abiertas: int = Field(default=0, ge=0)
    #: Presentadas, esperando resultado: ya no piden trabajo de oferta.
    presentadas: int = Field(default=0, ge=0)
    #: Importe de licitación de las que están sin presentar: cinco expedientes
    #: pequeños y uno grande no son la misma carga. Suma sólo los publicados.
    importe_en_preparacion_eur: float = Field(default=0, ge=0)
    #: Sin presentar y sin importe publicado: no están en la suma de arriba.
    sin_importe: int = Field(default=0, ge=0)
    #: Sin presentar y con el plazo de presentación dentro del horizonte.
    plazos_proximos: int = Field(default=0, ge=0)
    #: Sin presentar y con el plazo ya pasado: el tablero las arrastra.
    plazos_vencidos: int = Field(default=0, ge=0)
    #: Sin presentar y sin próxima acción: nadie ha dicho qué toca.
    sin_proxima_accion: int = Field(default=0, ge=0)
    #: Sin presentar y con la próxima acción ya vencida.
    acciones_vencidas: int = Field(default=0, ge=0)


class CargaEquipo(BaseModel):
    """Carga del equipo: quién tiene qué abierto hoy."""

    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    hoy: date
    horizonte_dias: int = Field(ge=1)
    total_abiertas: int = Field(default=0, ge=0)
    #: Una fila por miembro activo —también los que no tienen nada: que
    #: alguien esté libre es parte de la respuesta— y una para «sin
    #: responsable» si hay oportunidades sin asignar.
    responsables: list[CargaResponsable] = Field(default_factory=list)
    #: `True` si había más de `CARGA_MAX_OPORTUNIDADES` abiertas y la carga se
    #: calculó sobre las primeras: las cifras son un mínimo, no el total.
    truncado: bool = False
    plan: PlanCapacidad | None = None
    #: El plan de las próximas semanas por persona y oferta. Llega con `plan`.
    proxima: CargaProxima | None = None


def construir_carga(
    organization_id: int,
    filas: Sequence[Mapping[str, Any]],
    miembros: Sequence[Mapping[str, Any]],
    *,
    hoy: date,
    truncado: bool = False,
) -> CargaEquipo:
    """Agrega las oportunidades abiertas por responsable. Función pura."""
    limite = hoy + timedelta(days=HORIZONTE_CARGA_DIAS)
    cargas: dict[int | None, CargaResponsable] = {}
    for miembro in miembros:
        if str(miembro.get("status") or "active") != "active":
            continue
        user_id = int(miembro["user_id"])
        cargas[user_id] = CargaResponsable(
            user_id=user_id,
            nombre=str(miembro.get("display_name") or miembro.get("email") or "") or None,
        )

    for fila in filas:
        responsable = fila.get("responsible_user_id")
        clave = int(responsable) if responsable is not None else None
        carga = cargas.get(clave)
        if carga is None:
            # Un responsable que ya no es miembro activo sigue teniendo las
            # oportunidades a su nombre: se enseña, con el nombre que traiga.
            nombre = fila.get("responsible_name")
            carga = CargaResponsable(user_id=clave, nombre=str(nombre) if nombre else None)
            cargas[clave] = carga
        carga.abiertas += 1
        if fila.get("status") == "submitted":
            carga.presentadas += 1
            continue
        importe = fila.get("importe_eur")
        if importe is None:
            carga.sin_importe += 1
        else:
            carga.importe_en_preparacion_eur += float(importe)
        plazo = plazo_presentacion(fila.get("tender_deadline"), hoy=hoy)
        if plazo.vencido:
            carga.plazos_vencidos += 1
        elif plazo.fecha is not None and plazo.fecha <= limite:
            carga.plazos_proximos += 1
        if not str(fila.get("next_action") or "").strip():
            carga.sin_proxima_accion += 1
        vence = a_fecha(fila.get("next_action_due"))
        if vence is not None and vence < hoy:
            carga.acciones_vencidas += 1

    responsables = sorted(
        cargas.values(),
        # Sin responsable al final; el resto por carga y, a igualdad, por nombre.
        key=lambda c: (c.user_id is None, -c.abiertas, (c.nombre or "").lower()),
    )
    return CargaEquipo(
        organization_id=organization_id,
        hoy=hoy,
        horizonte_dias=HORIZONTE_CARGA_DIAS,
        total_abiertas=len(filas),
        responsables=responsables,
        truncado=truncado,
    )


def guardar_disponibilidad(
    user_id: int, organization_id: int, datos: Disponibilidad
) -> Disponibilidad:
    with direccion_resuelta(user_id, organization_id) as org:
        datos.ausencias = sorted(set(datos.ausencias))
        if not PursuitTasksRepository().guardar_capacidad(
            org, datos.user_id, datos.horas_semanales, datos.ausencias
        ):
            raise OrganizationAccessError("Selecciona una persona activa del equipo.")
        return datos


def carga_del_equipo(
    user_id: int,
    organization_id: int | None,
    *,
    incluir_plan: bool = True,
    simulacion: TramoOferta | None = None,
) -> CargaEquipo:
    """Quién tiene qué abierto. Mismo permiso que el cuadro: owner y admin.

    El ``with`` envuelve las dos lecturas: el ámbito de tenencia (ADR-034)
    tiene que seguir abierto donde están las consultas.
    """
    with direccion_resuelta(user_id, organization_id) as resuelta, lecturas_agrupadas():
        filas, truncado = PursuitRepository().agenda_rows(resuelta, limit=CARGA_MAX_OPORTUNIDADES)
        miembros = OrganizationRepository().list_members(resuelta)
        # El día peninsular, como el filtro del tablero: cada cifra enlaza allí.
        carga = construir_carga(resuelta, filas, miembros, hoy=hoy_peninsular(), truncado=truncado)
        if incluir_plan:
            activos = {
                m["user_id"]: str(m["display_name"] or m["email"] or f"Usuario #{m['user_id']}")
                for m in miembros
                if m["status"] == "active"
            }
            if simulacion and simulacion.user_id not in activos:
                raise OrganizationAccessError("Selecciona una persona activa del equipo.")
            cierres = {
                f["pursuit_id"]: f["tender_deadline"] for f in filas if f["status"] != "submitted"
            }
            repo = PursuitTasksRepository()
            carga.plan = planificar(
                carga.hoy,
                activos,
                repo.capacidades(resuelta),
                repo.para_planificar(resuelta, list(cierres)),
                cierres,
                simulacion,
            )
            titulos = {f["pursuit_id"]: f["titulo"] for f in filas}
            for tarea in carga.plan.tareas:
                tarea.oportunidad = titulos[tarea.pursuit_id]
            carga.proxima = carga_proxima(
                carga.plan,
                carga.hoy,
                {
                    f["pursuit_id"]: (
                        f["titulo"],
                        f["organo"],
                        f["responsible_user_id"],
                        f["version"],
                    )
                    for f in filas
                },
            )
        return carga
