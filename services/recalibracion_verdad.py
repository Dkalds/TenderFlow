"""La memoria de los umbrales de ``services/verdad_dominio.py`` (ADR-049).

La auditoría mide una vez al día y no recuerda nada; aquí se guarda, por umbral, la serie
de las últimas semanas, su valor vigente y si ya se avisó. Con eso:

- **avisa una vez por cambio**: al salirse, si empeora mucho estando fuera
  (:func:`_otro_aviso`), al volver y al recalibrar hacia arriba. Un aviso que no llegó a
  salir no cuenta (:func:`sin_avisar`);
- **se endurece solo**: una semana entera mejor que lo calibrado baja el límite;
- **se afloja solo si cambió el corpus**, y solo los que vigilan. La diferencia con un dato
  que empeora está en las filas, no en el porcentaje: una purga quita filas y las malas no
  crecen; una degradación las hace crecer. Por eso hacen falta las dos cosas (menos filas
  que cuando estaba en rango y no más filas malas que en su mejor día) y una semana quieta.
  Ante la duda no se afloja: un aviso de más cuesta menos que un fallo tapado.

Lo que no distingue: un defecto que añade cada día menos filas malas de las que quita la
purga. El aviso lleva las cifras de antes y de después para que se vea.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from typing import Any, Final

from pydantic import TypeAdapter

from db import registros_mantenimiento as registros
from services.verdad_dominio import TODOS_LOS_UMBRALES, Medida, Umbral, medidas, sin_medir

#: Mediciones de una semana, que es lo que se exige para mover un límite.
_SEMANA: Final = 7
#: Cuántas se guardan: tiene que caber una purga por tandas y la semana de después.
_MUESTRAS: Final = 45
#: El corpus cambió si quedan como mucho estas filas de las que había.
_CAIDA: Final = 0.8
#: Una semana está quieta si sus totales y sus valores no se separan más que esto.
_QUIETO: Final = 1.1
#: Días seguidos en rango para dar por acabada una violación: no parpadea.
_DE_VUELTA: Final = 3


@dataclass(frozen=True, slots=True)
class Muestra:
    dia: str
    valor: float
    afectadas: int | None = None
    total: int | None = None


@dataclass(frozen=True, slots=True)
class Estado:
    medido: float
    fecha: str
    muestras: tuple[Muestra, ...] = ()
    #: Día en que se salió del límite; ``None``, está en rango.
    fuera_desde: str | None = None
    #: El valor del último aviso.
    avisado: float | None = None
    #: Día en que se aflojó solo por última vez.
    aflojado: str | None = None


_ESTADO: Final = TypeAdapter(Estado)


def estados() -> dict[str, Estado]:
    """Lo guardado de cada umbral, por nombre. Los que nunca se midieron no están."""
    return {r.periodo: _ESTADO.validate_python(r.datos) for r in registros.todos(registros.UMBRAL)}


def guardar(nuevos: Mapping[str, Estado]) -> None:
    for nombre, estado in nuevos.items():
        registros.registrar(
            registros.UMBRAL, nombre, ok=estado.fuera_desde is None, datos=asdict(estado)
        )


def _aplicar(umbral: Umbral, estado: Estado | None) -> Umbral:
    # Un valor escrito en el código después de guardar este manda: lo recalibró alguien.
    # También el mismo día: solo no se recalibra hasta una semana después.
    if estado is None or estado.fecha <= umbral.fecha:
        return umbral
    return replace(umbral, medido=estado.medido, fecha=estado.fecha)


def vigentes(guardados: Mapping[str, Estado] | None = None) -> dict[str, Umbral]:
    """Los umbrales con los que se evalúa hoy, por nombre."""
    guardados = estados() if guardados is None else guardados
    return {u.nombre: _aplicar(u, guardados.get(u.nombre)) for u in TODOS_LOS_UMBRALES}


def _endurecido(umbral: Umbral, semana: tuple[Muestra, ...]) -> float | None:
    peor = max(m.valor for m in semana)
    return peor if peor < umbral.medido * (1 - umbral.margen_pct / 100.0) else None


def _en_rango(umbral: Umbral, muestras: tuple[Muestra, ...]) -> list[Muestra]:
    """Cómo era el corpus de antes: lo medido en rango, fuera de la última semana."""
    return [
        m
        for m in muestras[:-_SEMANA]
        if m.total and m.afectadas is not None and m.valor <= umbral.limite
    ]


def _aflojado(muestras: tuple[Muestra, ...], antes: list[Muestra]) -> float | None:
    """El valor nuevo si lo que cambió es el corpus; ``None`` si puede ser el dato."""
    ancla = max(antes, key=lambda m: m.total or 0)
    desde_el_ancla = [m for m in muestras if m.dia > ancla.dia]
    techo = (ancla.total or 0) * _CAIDA
    tras_la_caida = [m for m in desde_el_ancla if m.total and m.total <= techo]
    semana = muestras[-_SEMANA:]
    if any(m not in tras_la_caida for m in semana):
        return None
    # Contra el mejor día, no contra el del corpus más grande: entre medias se pudo reparar.
    malas = [m.afectadas for m in desde_el_ancla if m.afectadas is not None]
    mejor_dia = min(m.afectadas or 0 for m in antes)
    if len(malas) < len(desde_el_ancla) or max(malas) > mejor_dia:
        return None
    # Desde el ancla y no desde la caída: una purga por tandas no hace crecer las malas.
    if max(malas[-_SEMANA:]) > min(malas) * _QUIETO:
        return None
    totales = [m.total or 0 for m in semana]
    peor = max(m.valor for m in semana)
    quieta = max(totales) <= min(totales) * _QUIETO
    # Contra todo lo visto desde la caída: subir poco a poco también es empeorar.
    if not quieta or peor > min(m.valor for m in tras_la_caida) * _QUIETO:
        return None
    return peor


def _otro_aviso(umbral: Umbral, avisado: float, valor: float) -> bool:
    """Si ``valor`` empeora lo bastante desde el último aviso.

    El doble, o la mitad de lo que falta hasta el tope: un 72 % no puede doblarse.
    """
    peor = 2 * avisado
    if umbral.tope is not None:
        peor = min(peor, (avisado + umbral.tope) / 2)
    return valor > avisado and valor >= peor


def decidir(medida: Medida, estado: Estado | None, dia: str) -> tuple[Estado, str | None]:
    """El estado que queda tras la medición de ``dia`` y, si algo cambió, qué decir.

    ``medida.umbral`` es el vigente. Repetir el mismo día sustituye su medición.
    """
    umbral = medida.umbral
    if estado is None or (estado.medido, estado.fecha) != (umbral.medido, umbral.fecha):
        estado = Estado(umbral.medido, umbral.fecha)
    hoy = Muestra(dia, medida.valor, medida.afectadas, medida.total)
    muestras = (*(m for m in estado.muestras if m.dia != dia), hoy)[-_MUESTRAS:]
    estado = replace(estado, muestras=muestras)

    if umbral.margen_pct and len(muestras) >= _SEMANA:
        if (menor := _endurecido(umbral, muestras[-_SEMANA:])) is not None:
            return replace(estado, medido=menor, fecha=dia, fuera_desde=None, avisado=None), None
        antes = _en_rango(umbral, muestras) if umbral.consecuencia.tipo == "vigilar" else []
        if medida.supera and antes:
            nuevo = _aflojado(muestras, antes)
            if nuevo is not None:
                ancla = max(antes, key=lambda m: m.total or 0)
                ajustado = replace(umbral, medido=nuevo, fecha=dia)
                # Solo la semana nueva: el corpus de antes no puede justificar otro ajuste.
                return Estado(nuevo, dia, muestras[-_SEMANA:], aflojado=dia), (
                    f"{umbral.nombre}: límite ajustado de {umbral.limite} a {ajustado.limite} "
                    f"{umbral.unidad} porque cambió el corpus, no el dato: el {ancla.dia} había "
                    f"{ancla.afectadas} filas malas de {ancla.total} y ahora hay "
                    f"{medida.afectadas} de {medida.total}, estables una semana."
                )

    if medida.supera:
        avisado = estado.avisado
        if avisado is None or _otro_aviso(umbral, avisado, medida.valor):
            peor = "" if avisado is None else f"Peor que en el último aviso ({avisado}). "
            return (
                replace(estado, fuera_desde=estado.fuera_desde or dia, avisado=medida.valor),
                peor + medida.frase,
            )
        return estado, None
    if estado.fuera_desde and all(m.valor <= umbral.limite for m in muestras[-_DE_VUELTA:]):
        return replace(estado, fuera_desde=None, avisado=None), (
            f"{umbral.nombre}: de vuelta en rango ({medida.valor} {umbral.unidad}, límite "
            f"{umbral.limite}); estaba fuera desde el {estado.fuera_desde}."
        )
    return estado, None


def repasar(
    datos: dict[str, Any],  # Any: las secciones de `medir_bd`
    guardados: Mapping[str, Estado],
    dia: str | None = None,
) -> tuple[dict[str, Estado], list[str]]:
    """Los estados tras esta medición y lo que hay que avisar. No escribe nada.

    Una sección que no pudo medirse avisa cada día: es un control apagado.
    """
    dia = dia or datetime.now(UTC).date().isoformat()
    nuevos: dict[str, Estado] = {}
    avisos: list[str] = []
    for medida in medidas(datos, vigentes(guardados)):
        nombre = medida.umbral.nombre
        nuevos[nombre], aviso = decidir(medida, guardados.get(nombre), dia)
        if aviso:
            avisos.append(aviso)
    return nuevos, avisos + sin_medir(datos)


def sin_avisar(nuevos: Mapping[str, Estado], guardados: Mapping[str, Estado]) -> dict[str, Estado]:
    """Lo que se guarda si el aviso no salió: lo medido y desde cuándo falla, nada más.

    Lo decidido hoy se olvida, para que mañana se decida y se avise otra vez.
    """
    pendientes: dict[str, Estado] = {}
    for nombre, nuevo in nuevos.items():
        anterior = guardados.get(nombre) or replace(nuevo, avisado=None)
        hoy = nuevo.muestras[-1]
        # La serie de antes entera: el estado de un ajuste solo se queda con la última semana.
        serie = (*(m for m in anterior.muestras if m.dia != hoy.dia), hoy)[-_MUESTRAS:]
        pendientes[nombre] = replace(
            anterior, muestras=serie, fuera_desde=anterior.fuera_desde or nuevo.fuera_desde
        )
    return pendientes


def falla_desde(reparacion: str) -> date | None:
    """Desde cuándo está fuera de rango lo que arregla ``reparacion``; ``None``, no lo está."""
    guardados = estados()
    dias = [
        e.fuera_desde
        for u in TODOS_LOS_UMBRALES
        if (u.consecuencia.tipo, u.consecuencia.detalle) == ("reparar", reparacion)
        and (e := guardados.get(u.nombre)) is not None
        and e.fuera_desde
    ]
    return max((date.fromisoformat(d) for d in dias), default=None)
