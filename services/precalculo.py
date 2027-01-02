"""Resultados de ``services/`` que solo cambian con la ingesta, hechos al acabarla.

Una pantalla que recorre ``licitaciones`` entera para dar cifras que solo se
mueven cuando entran datos hacía pagar ese recorrido al primero que la abría
después de cada ingesta: 8,1 s «Verdad del dato», 5,7 s «Calidad»
(producción, 2026-12-25). :class:`Precalculo` declara una de esas piezas: el
paso ``kpi_precompute`` la calcula una vez por ciclo con **la misma función**
que la calcula en vivo y la guarda en ``kpi_snapshots``; quien la pide la lee de
ahí y, si no está o caducó, la calcula como siempre.

Es la misma idea que las métricas de ``db/repositories/kpi_snapshots.py``, para
piezas que son de ``services/`` y que ``db/`` no puede importar. No sirve para
nada que dependa de quién pregunta ni de una acción del usuario: eso cambia sin
que haya ingesta.

Añadir una es declararla junto a su cálculo y sumarla a ``_filas_de_servicios``
en ``scheduler/kpi_precompute.py``. Si cambia **cómo** se calcula y no la forma del
resultado, hay que cambiarle el nombre a la métrica: nada más distingue la fila
que escribió el código anterior, y se serviría hasta la siguiente ingesta.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from pydantic import BaseModel, TypeAdapter

from db.repositories.kpi_snapshots import (
    DEFAULT_MAX_AGE_S,
    FilaOverview,
    fila_json,
    leer_con_fecha,
    olvidar,
    reescribir,
)
from observability.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class Precalculo[T]:
    """Una pieza cara: cómo se llama en ``kpi_snapshots``, su forma y su cálculo.

    ``forma`` valida lo leído: una fila escrita por otra versión del código que
    ya no encaja cuenta como ausente y se vuelve al cálculo en vivo. Protege lo
    que la forma declare: con un ``dict`` suelto, cualquier objeto encaja.
    """

    metrica: str
    forma: TypeAdapter[T]
    calcular: Callable[[], T]
    #: Segundos que vale lo guardado.
    caduca_s: int = DEFAULT_MAX_AGE_S

    def leer(self) -> tuple[str, T] | None:
        """``(cuándo se calculó, valor)`` del último ciclo, o ``None`` si no sirve."""
        return leer_con_fecha(self.metrica, self.forma, max_age_seconds=self.caduca_s)

    def leer_de_hoy(self) -> T | None:
        """Lo precalculado, si es de este día UTC.

        Para lo que cuenta desde ``CURRENT_DATE`` (plazos, vencimientos): lo calculado
        ayer no vale hoy, aunque el snapshot no haya caducado.
        """
        leido = self.leer()
        if leido is None or leido[0][:10] != datetime.now(UTC).date().isoformat():
            return None
        return leido[1]

    def obtener(self) -> T:
        """El valor precalculado o, si no hay uno utilizable, el calculado ahora."""
        leido = self.leer()
        return self.calcular() if leido is None else leido[1]

    def olvidar(self) -> None:
        """Tira lo guardado, que dejó de ser cierto sin que hubiera ingesta."""
        olvidar(self.metrica)

    def rehacer(self) -> None:
        """Pone al día lo guardado, para el job que cambia lo que se calculó entre dos pasadas."""
        # shortcut: si coincide con una pasada que calculó antes y guarda después, gana la
        # suya hasta la siguiente; subirlo si los dos jobs se solapan a menudo.
        leido = self.leer()
        if leido is not None:
            [fila] = self.filas()
            reescribir(fila, computed_at=leido[0])

    def filas(self) -> list[FilaOverview]:
        """La fila de ``kpi_snapshots`` con el valor calculado ahora."""
        return [_fila(self.metrica, self.calcular())]


@dataclass(frozen=True)
class PrecalculoPorDimension[T]:
    """Como :class:`Precalculo`, con un valor por clave y una fila para cada uno.

    Para lo que se pide de uno en uno —el segmento de un CPV— y junto pesaría
    demasiado para leerlo en cada petición.
    """

    metrica: str
    forma: TypeAdapter[T]
    calcular: Callable[[], Mapping[str, T]]

    def leer(self, dimension: str) -> T | None:
        """El valor de ``dimension`` en el último ciclo, o ``None`` si no lo hay."""
        leido: tuple[str, T] | None = leer_con_fecha(self.metrica, self.forma, dimension=dimension)
        return None if leido is None else leido[1]

    def filas(self) -> list[FilaOverview]:
        return [_fila(self.metrica, valor, dimension=d) for d, valor in self.calcular().items()]


def _fila(metrica: str, valor: object, *, dimension: str = "global") -> FilaOverview:
    if isinstance(valor, BaseModel):
        valor = valor.model_dump(mode="json")
    return fila_json(metrica, valor, dimension=dimension)


class _Pieza(Protocol):
    """Un precálculo de la forma que sea."""

    @property
    def metrica(self) -> str: ...
    def filas(self) -> list[FilaOverview]: ...


def filas_precalculadas(precalculos: Iterable[_Pieza]) -> list[FilaOverview]:
    """Calcula cada pieza y devuelve sus filas, listas para ``kpi_snapshots``.

    La que falla se registra y se omite: quien la lee sabe calcularla en vivo, y
    un extra no puede dejar la pasada sin sus métricas globales. De todas se registra
    cuánto tardan, también de la que falla.
    """
    filas: list[FilaOverview] = []
    for precalculo in precalculos:
        inicio = time.monotonic()
        try:
            filas.extend(precalculo.filas())
        except Exception:
            log.warning("precalculo_fallido", metrica=precalculo.metrica, exc_info=True)
        log.info(
            "precalculo_medido",
            metrica=precalculo.metrica,
            elapsed_ms=int((time.monotonic() - inicio) * 1000),
        )
    return filas
