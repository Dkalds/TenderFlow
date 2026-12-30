"""Plan inverso de las ofertas: días laborables disponibles, no horas fichadas."""

from __future__ import annotations

from datetime import date, timedelta
from graphlib import TopologicalSorter

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.pursuit_tasks import CapacidadRow, TareaRow
from shared.dates import a_fecha, plazo_presentacion

_DIA = timedelta(days=1)
_SEMANAS = 12


class Disponibilidad(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0, le=2147483647)
    horas_semanales: float | None = Field(ge=0, le=120, multiple_of=0.01)
    ausencias: list[date] = Field(max_length=366)


class SemanaCarga(BaseModel):
    lunes: date
    disponibles: float | None
    comprometidas: float
    adicionales: float
    sin_cabida: float


class PersonaPlan(Disponibilidad):
    nombre: str
    semanas: list[SemanaCarga]


class TramoOferta(BaseModel):
    user_id: int | None
    horas: float | None
    limite: date | None
    inicio: date | None = None
    fin: date | None = None
    sin_cabida: float | None = None
    conflicto: str | None = None


class TareaPlan(TramoOferta):
    pursuit_id: int
    tarea_id: int
    titulo: str
    #: Título del expediente. Lo pone quien tiene las oportunidades; el plan no lo usa.
    oportunidad: str | None = None
    cierre: date | None


class PlanCapacidad(BaseModel):
    hasta: date
    personas: list[PersonaPlan]
    tareas: list[TareaPlan]
    simulacion: TramoOferta | None


def _reservar(
    tramo: TramoOferta,
    libres: dict[int, dict[date, int]],
    personas: dict[int, PersonaPlan],
    hoy: date,
    hasta: date,
) -> None:
    """Reparte centésimas de hora hacia atrás, sin sobreescribir reservas previas."""
    uid, horas, limite = tramo.user_id, tramo.horas, tramo.limite
    if uid is None:
        tramo.conflicto = "Sin responsable"
    elif horas is None:
        tramo.conflicto = "Sin estimación"
    elif limite is None:
        tramo.conflicto = "Sin fecha de tarea ni cierre"
    elif limite > hasta:
        tramo.conflicto = "Fuera del horizonte de planificación"
    elif uid not in libres:
        tramo.conflicto = "Sin disponibilidad declarada o miembro inactivo"
    else:
        semanas = personas[uid].semanas
        lunes = semanas[0].lunes
        faltan = round(horas * 100)
        dia = limite
        while faltan and dia >= hoy:
            reserva = min(libres[uid].get(dia, 0), faltan)
            if reserva:
                libres[uid][dia] -= reserva
                semana = semanas[(dia - lunes).days // 7]
                if isinstance(tramo, TareaPlan):
                    semana.comprometidas = round(semana.comprometidas + reserva / 100, 2)
                else:
                    semana.adicionales = round(semana.adicionales + reserva / 100, 2)
                faltan -= reserva
                tramo.fin = tramo.fin or dia
                tramo.inicio = dia
            dia -= _DIA
        tramo.sin_cabida = faltan / 100
        if faltan:
            tramo.conflicto = "Plazo vencido" if limite < hoy else "Faltan horas antes del plazo"
            if isinstance(tramo, TareaPlan):
                semana = semanas[(max(limite, hoy) - lunes).days // 7]
                semana.sin_cabida = round(semana.sin_cabida + tramo.sin_cabida, 2)


def planificar(
    hoy: date,
    miembros: dict[int, str],
    capacidades: list[CapacidadRow],
    tareas: list[TareaRow],
    cierres: dict[int, str | None],
    simulacion: TramoOferta | None = None,
) -> PlanCapacidad:
    lunes = hoy - hoy.weekday() * _DIA
    hasta = lunes + (_SEMANAS * 7 - 1) * _DIA
    datos = {fila["user_id"]: fila for fila in capacidades}
    personas: dict[int, PersonaPlan] = {}
    libres: dict[int, dict[date, int]] = {}
    for uid, nombre in miembros.items():
        fila = datos.get(uid)
        horas = fila["horas_semanales"] if fila else None
        ausencias = set(fila["ausencias"]) if fila else set()
        persona = PersonaPlan(
            user_id=uid,
            nombre=nombre,
            horas_semanales=horas,
            ausencias=sorted(ausencias),
            semanas=[],
        )
        personas[uid] = persona
        for i in range(_SEMANAS):
            inicio = lunes + timedelta(weeks=i)
            disponibles = None
            if horas is not None:
                jornada, resto = divmod(round(horas * 100), 5)
                semana = {
                    dia: jornada + (j < resto)
                    for j in range(5)
                    if (dia := inicio + j * _DIA) >= hoy and dia not in ausencias
                }
                libres.setdefault(uid, {}).update(semana)
                disponibles = sum(semana.values()) / 100
            persona.semanas.append(
                SemanaCarga(
                    lunes=inicio,
                    disponibles=disponibles,
                    comprometidas=0,
                    adicionales=0,
                    sin_cabida=0,
                )
            )

    # Una tarea debe terminar antes del primer día de todas sus sucesoras.
    tramos: dict[int, TareaPlan] = {}
    sucesoras: dict[int, list[int]] = {t["id"]: [] for t in tareas}
    con_previas: set[int] = set()
    for tarea in tareas:
        pid, tid = tarea["pursuit_id"], tarea["id"]
        plazo = plazo_presentacion(cierres[pid], hoy=hoy)
        cierre = plazo.fecha
        # Con hora de corte no se presupone que haya una jornada entera ese día.
        tope = cierre - _DIA if cierre and plazo.hora and cierre > date.min else cierre
        vence = a_fecha(tarea["vence"])
        tramos[tid] = TareaPlan(
            tarea_id=tid,
            titulo=tarea["titulo"],
            pursuit_id=pid,
            user_id=tarea["responsable_user_id"],
            horas=tarea["horas_estimadas"],
            cierre=cierre,
            limite=min((f for f in (tope, vence) if f), default=None),
        )
        for previa in tarea["dependencias"]:
            if previa in sucesoras:
                sucesoras[previa].append(tid)
                con_previas.add(tid)
    orden = TopologicalSorter(sucesoras)
    orden.prepare()
    while orden.is_active():
        disponibles_ids = orden.get_ready()
        for tid in disponibles_ids:
            tramo = tramos[tid]
            for siguiente in sucesoras[tid]:
                inicio_siguiente = tramos[siguiente].inicio
                if inicio_siguiente and inicio_siguiente > date.min:
                    tramo.limite = min(tramo.limite or date.max, inicio_siguiente - _DIA)
                if tramos[siguiente].conflicto:
                    tramo.conflicto = "No se puede garantizar la tarea posterior"
        # A igual cierre, deja los últimos días a las tareas que necesitan días anteriores.
        for tid in sorted(
            disponibles_ids,
            key=lambda t: (tramos[t].limite or date.max, t in con_previas),
            reverse=True,
        ):
            _reservar(tramos[tid], libres, personas, hoy, hasta)
        orden.done(*disponibles_ids)

    if simulacion:
        simulacion = simulacion.model_copy()
        _reservar(simulacion, libres, personas, hoy, hasta)
    return PlanCapacidad(
        hasta=hasta,
        personas=list(personas.values()),
        tareas=sorted(tramos.values(), key=lambda t: t.inicio or date.max),
        simulacion=simulacion,
    )
