"""Plan inverso de las ofertas: días laborables disponibles, no horas fichadas."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from graphlib import TopologicalSorter

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.pursuit_tasks import CapacidadRow, TareaRow
from shared.dates import a_fecha, plazo_presentacion

_DIA = timedelta(days=1)
_SEMANAS = 12

#: Horizonte del reparto entre personas: esta semana y las tres siguientes.
SEMANAS_PROXIMAS = 4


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


class OfertaEnCarga(BaseModel):
    """Lo que le queda por hacer a una persona en una oferta."""

    pursuit_id: int
    titulo: str
    cliente: str | None = None
    horas: float
    #: Cierre de la oferta o, si no lo tiene, el último día de esas tareas.
    cierre: date
    dias: int = Field(ge=0)
    #: Las tareas que suman esas horas: pasar la oferta a otra persona es pasarlas.
    tareas: list[int]


class PersonaEnCarga(BaseModel):
    user_id: int
    nombre: str
    #: ``None`` si no ha declarado sus horas: no hay con qué comparar la carga.
    disponibles: float | None
    comprometidas: float
    #: Disponibles menos comprometidas. Negativo si tiene más de lo que le cabe.
    libres: float | None
    #: Por fecha de cierre: la primera es la que antes hay que entregar.
    ofertas: list[OfertaEnCarga]


class CargaProxima(BaseModel):
    """Lo que hay que terminar en las próximas semanas, oferta a oferta."""

    semanas: int
    hasta: date
    personas: list[PersonaEnCarga]
    #: Horas de oferta que no lleva nadie del equipo.
    sin_asignar: list[OfertaEnCarga]
    #: Tareas de esas ofertas que nadie ha estimado, y tareas sin ninguna fecha:
    #: no suman, y se dicen para que la carga no parezca menor de lo que es.
    sin_horas: int = Field(ge=0)
    sin_fecha: int = Field(ge=0)


def carga_proxima(
    plan: PlanCapacidad, hoy: date, ofertas: Mapping[int, tuple[str, str | None]]
) -> CargaProxima:
    """El plan resumido por persona y oferta. ``ofertas`` da título y cliente de cada una.

    Cuenta lo que hay que **terminar** en el horizonte, no lo que se empezaría en
    él: es lo que se puede repartir hoy. Una oferta con el cierre pasado no pide
    trabajo.
    """
    hasta = plan.personas[0].semanas[0].lunes if plan.personas else hoy
    hasta += timedelta(weeks=SEMANAS_PROXIMAS, days=-1)
    activos = {persona.user_id for persona in plan.personas}
    cargas: dict[int | None, dict[int, OfertaEnCarga]] = {uid: {} for uid in (*activos, None)}
    sin_horas = sin_fecha = 0
    for tarea in plan.tareas:
        if tarea.cierre is not None and tarea.cierre < hoy:
            continue
        if tarea.limite is None:
            sin_fecha += 1
            continue
        if tarea.limite > hasta:
            continue
        if tarea.horas is None:
            sin_horas += 1
            continue
        titulo, cliente = ofertas[tarea.pursuit_id]
        cierre = tarea.cierre or max(tarea.limite, hoy)
        suyas = cargas[tarea.user_id if tarea.user_id in activos else None]
        oferta = suyas.setdefault(
            tarea.pursuit_id,
            OfertaEnCarga(
                pursuit_id=tarea.pursuit_id,
                titulo=titulo,
                cliente=cliente,
                horas=0,
                cierre=cierre,
                dias=(cierre - hoy).days,
                tareas=[],
            ),
        )
        oferta.horas = round(oferta.horas + tarea.horas, 2)
        oferta.tareas.append(tarea.tarea_id)
        if cierre > oferta.cierre:
            oferta.cierre, oferta.dias = cierre, (cierre - hoy).days

    def ordenadas(uid: int | None) -> list[OfertaEnCarga]:
        return sorted(cargas[uid].values(), key=lambda o: (o.cierre, o.pursuit_id))

    personas = []
    for persona in plan.personas:
        suyas_ordenadas = ordenadas(persona.user_id)
        comprometidas = round(sum(o.horas for o in suyas_ordenadas), 2)
        disponibles = (
            round(sum(s.disponibles or 0 for s in persona.semanas[:SEMANAS_PROXIMAS]), 2)
            if persona.horas_semanales is not None
            else None
        )
        personas.append(
            PersonaEnCarga(
                user_id=persona.user_id,
                nombre=persona.nombre,
                disponibles=disponibles,
                comprometidas=comprometidas,
                libres=round(disponibles - comprometidas, 2) if disponibles is not None else None,
                ofertas=suyas_ordenadas,
            )
        )
    return CargaProxima(
        semanas=SEMANAS_PROXIMAS,
        hasta=hasta,
        personas=personas,
        sin_asignar=ordenadas(None),
        sin_horas=sin_horas,
        sin_fecha=sin_fecha,
    )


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
