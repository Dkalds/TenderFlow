"""Reparto por turnos de un cupo o un tiempo que comparten varias cuentas."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from operator import itemgetter
from typing import TypeVar

T = TypeVar("T")


def por_turnos(cosas: Iterable[T], de_quien: Callable[[T], Hashable]) -> list[T]:
    """Lo primero de cada cual, luego lo segundo de cada cual, y así.

    Dentro de cada ronda, y para cada cual, se conserva el orden en que llegan.
    """
    vistas: Counter[Hashable] = Counter()
    con_ronda: list[tuple[int, T]] = []
    for cosa in cosas:
        quien = de_quien(cosa)
        con_ronda.append((vistas[quien], cosa))
        vistas[quien] += 1
    return [cosa for _, cosa in sorted(con_ronda, key=itemgetter(0))]
