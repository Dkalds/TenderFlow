"""El pulso del equipo: quién lleva cada oferta abierta y si se está moviendo.

Lo leen dos pestañas de Equipo: Personas (cuántas ofertas lleva cada quien y qué
hay que pasar si se va) y Actividad (qué se movió estos días y qué lleva quieto).

A diferencia de ``services/carga_equipo.py``, que es de Dirección y habla de
horas, esto lo ve cualquiera del equipo: es lo mismo que ya enseña el tablero.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta

from pydantic import BaseModel, ConfigDict, Field

from db.connection import lecturas_agrupadas
from db.repositories.pulso import MovimientoRow, movimientos
from db.repositories.pursuit_tasks import PursuitTasksRepository, TareaRow
from db.repositories.pursuits import AgendaPursuitRow, PursuitRepository
from services.direccion import CambioActividad, cambios_de_evento
from services.organizations import alcance_resuelto
from shared.dates import hoy_peninsular, instante_utc
from shared.dto import PgDateTime, PursuitStatus

#: Días que dibuja el pulso, hoy incluido.
VENTANA_DIAS = 14
#: Sin un solo movimiento en este tiempo, la oferta está quieta. Una presentada
#: no: espera un resultado, no trabajo.
DIAS_QUIETA = 7
#: Mismo techo que la carga de Dirección; si se supera, ``truncado`` lo dice.
MAX_OFERTAS = 500

#: Lo que más pesa del día es lo que se enseña.
_FUERTE, _MEDIO, _LEVE = 3, 2, 1
_LEVES = frozenset({"comentario", "tarea_creada"})


class MomentoPulso(BaseModel):
    """Lo más importante que pasó un día en una oferta."""

    model_config = ConfigDict(extra="forbid")

    #: Posición del día en la ventana: 0 es el más antiguo; el último, hoy.
    dia: int = Field(ge=0, lt=VENTANA_DIAS)
    cuando: PgDateTime
    #: Tipo del ledger, o ``comentario``, ``tarea_creada`` y ``tarea_hecha``.
    evento: str
    cambios: list[CambioActividad] = Field(default_factory=list)
    #: Título de la tarea.
    detalle: str | None = None
    #: ``None`` si no consta quién fue.
    actor_user_id: int | None = None
    actor: str | None = None
    fuerza: int = Field(ge=_LEVE, le=_FUERTE)
    #: Cuántos movimientos hubo ese día, este incluido.
    movimientos: int = Field(ge=1)


class TareasDe(BaseModel):
    """Tareas abiertas de una persona en una oferta."""

    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(ge=1)
    tarea_ids: list[int]


class OfertaPulso(BaseModel):
    """Una oferta abierta: de quién es, cuándo cierra y cómo se ha movido."""

    model_config = ConfigDict(extra="forbid")

    pursuit_id: int = Field(ge=1)
    licitacion_id: str
    titulo: str
    organo: str | None = None
    status: PursuitStatus
    plazo: PgDateTime | None = None
    responsable_user_id: int | None = None
    responsable: str | None = None
    #: Del más antiguo al más reciente, uno por día con movimiento.
    momentos: list[MomentoPulso] = Field(default_factory=list)
    ultimo_movimiento: PgDateTime | None = None
    #: Días desde el último movimiento, aunque caiga fuera de la ventana.
    dias_sin_moverse: int = Field(default=0, ge=0)
    quieta: bool = False
    tareas: list[TareasDe] = Field(default_factory=list)


class PersonaPulso(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(ge=1)
    #: Abiertas a su nombre.
    ofertas: int = Field(ge=0)


class PulsoEquipo(BaseModel):
    """Las ofertas abiertas de la organización y sus últimos días."""

    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    desde: date
    hasta: date
    #: Las que se mueven primero por plazo; las quietas, al final.
    ofertas: list[OfertaPulso] = Field(default_factory=list)
    #: Ofertas con algún movimiento en los últimos siete días.
    movidas_semana: int = Field(default=0, ge=0)
    quietas: int = Field(default=0, ge=0)
    #: Solo quien lleva alguna, también si ya no está en el equipo.
    personas: list[PersonaPulso] = Field(default_factory=list)
    truncado: bool = False


def _fuerza(tipo: str, cambios: Sequence[CambioActividad]) -> int:
    if tipo in _LEVES:
        return _LEVE
    if tipo == "pursuit.created" or cambios:
        return _FUERTE
    return _MEDIO


def _momentos(filas: Sequence[MovimientoRow], desde: date) -> list[MomentoPulso]:
    """Uno por día: el más fuerte y, a igual fuerza, el último."""
    por_dia: dict[int, list[MomentoPulso]] = {}
    for fila in filas:
        instante = instante_utc(fila["created_at"])
        if instante is None:
            continue
        dia = (hoy_peninsular(instante) - desde).days
        if not 0 <= dia < VENTANA_DIAS:
            continue
        cambios = cambios_de_evento(fila["payload_json"])
        por_dia.setdefault(dia, []).append(
            MomentoPulso(
                dia=dia,
                cuando=instante,
                evento=fila["tipo"],
                cambios=cambios,
                detalle=fila["detalle"],
                actor_user_id=fila["actor_user_id"],
                actor=fila["actor"],
                fuerza=_fuerza(fila["tipo"], cambios),
                movimientos=1,
            )
        )
    salida = []
    for dia in sorted(por_dia):
        del_dia = por_dia[dia]
        mayor = max(del_dia, key=lambda m: (m.fuerza, m.cuando))
        salida.append(mayor.model_copy(update={"movimientos": len(del_dia)}))
    return salida


def construir_pulso(
    organization_id: int,
    abiertas: Sequence[AgendaPursuitRow],
    filas: Sequence[MovimientoRow],
    ultimos: Mapping[int, str],
    tareas: Sequence[TareaRow],
    *,
    hoy: date,
    truncado: bool = False,
) -> PulsoEquipo:
    """Junta las lecturas. Función pura."""
    desde = hoy - timedelta(days=VENTANA_DIAS - 1)
    por_oferta: dict[int, list[MovimientoRow]] = {}
    for fila in filas:
        por_oferta.setdefault(fila["pursuit_id"], []).append(fila)
    de_quien: dict[int, dict[int, list[int]]] = {}
    for tarea in tareas:
        if tarea["responsable_user_id"] is not None:
            suyas = de_quien.setdefault(tarea["pursuit_id"], {})
            suyas.setdefault(tarea["responsable_user_id"], []).append(tarea["id"])

    ofertas: list[OfertaPulso] = []
    for abierta in abiertas:
        pursuit_id = abierta["pursuit_id"]
        ultimo = instante_utc(ultimos.get(pursuit_id))
        dias = max(0, (hoy - hoy_peninsular(ultimo)).days) if ultimo else 0
        ofertas.append(
            OfertaPulso.model_validate(
                {
                    "pursuit_id": pursuit_id,
                    "licitacion_id": abierta["licitacion_id"],
                    "titulo": abierta["titulo"],
                    "organo": abierta["organo"],
                    "status": abierta["status"],
                    "plazo": abierta["tender_deadline"],
                    "responsable_user_id": abierta["responsible_user_id"],
                    "responsable": abierta["responsible_name"],
                    "momentos": _momentos(por_oferta.get(pursuit_id, []), desde),
                    "ultimo_movimiento": ultimo,
                    "dias_sin_moverse": dias,
                    "quieta": dias >= DIAS_QUIETA and abierta["status"] != "submitted",
                    "tareas": [
                        {"user_id": user_id, "tarea_ids": ids}
                        for user_id, ids in de_quien.get(pursuit_id, {}).items()
                    ],
                }
            )
        )
    ofertas.sort(key=lambda o: (o.quieta, o.plazo is None, str(o.plazo), o.pursuit_id))
    a_su_nombre = Counter(
        o.responsable_user_id for o in ofertas if o.responsable_user_id is not None
    )
    return PulsoEquipo(
        organization_id=organization_id,
        desde=desde,
        hasta=hoy,
        ofertas=ofertas,
        movidas_semana=sum(1 for o in ofertas if o.momentos and o.dias_sin_moverse < DIAS_QUIETA),
        quietas=sum(1 for o in ofertas if o.quieta),
        personas=[PersonaPulso(user_id=u, ofertas=n) for u, n in sorted(a_su_nombre.items())],
        truncado=truncado,
    )


def pulso_del_equipo(user_id: int, organization_id: int | None = None) -> PulsoEquipo:
    """Las ofertas abiertas con sus últimos catorce días. Lo ve todo el equipo."""
    hoy = hoy_peninsular()
    # Un día de margen: la medianoche peninsular cae en la víspera en UTC.
    corte = datetime.combine(hoy - timedelta(days=VENTANA_DIAS), time.min, tzinfo=UTC)
    with alcance_resuelto(user_id, organization_id) as (resuelta, _), lecturas_agrupadas():
        abiertas, truncado = PursuitRepository().agenda_rows(resuelta, limit=MAX_OFERTAS)
        ids = [fila["pursuit_id"] for fila in abiertas]
        filas, ultimos = movimientos(resuelta, ids, desde_iso=corte.isoformat())
        tareas = PursuitTasksRepository().para_planificar(resuelta, ids)
        return construir_pulso(
            resuelta, abiertas, filas, ultimos, tareas, hoy=hoy, truncado=truncado
        )
