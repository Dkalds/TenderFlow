"""Cuánto ocupa la base ahora y cuánto ha crecido desde las fotos diarias.

Las fotos las guarda el healthcheck (``registros_mantenimiento``, ``TAMANO_BASE``). Sin
foto de esa fecha el crecimiento es ``None``: no se sabe, que no es lo mismo que cero.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final

from db import registros_mantenimiento as registros
from db.registros_mantenimiento import Registro
from db.tamano_base import TamanoTabla, medir

TABLAS: Final = 12
#: Días de más que puede tener la foto con la que se compara: un hueco en la serie no
#: convierte el crecimiento de un mes en el de una semana.
_HOLGURA_DIAS: Final = 3


@dataclass(frozen=True)
class TablaMedida:
    nombre: str
    bytes: int
    filas: int | None
    crece_7d: int | None
    crece_30d: int | None


@dataclass(frozen=True)
class TamanoBase:
    total: int
    #: Fecha de la foto con la que se compara cada plazo; ``None`` si no la hay.
    foto_7d: date | None
    foto_30d: date | None
    crece_7d: int | None
    crece_30d: int | None
    tablas: list[TablaMedida]


def _foto_de_hace(fotos: Sequence[Registro], hoy: date, dias: int) -> Registro | None:
    """La foto más reciente de hace ``dias`` días o poco más."""
    hasta = hoy - timedelta(days=dias)
    desde = hasta - timedelta(days=_HOLGURA_DIAS)
    validas = [f for f in fotos if desde.isoformat() <= f.periodo <= hasta.isoformat()]
    return max(validas, key=lambda f: f.periodo, default=None)


def comparar(
    total: int, tablas: Sequence[TamanoTabla], fotos: Sequence[Registro], hoy: date
) -> TamanoBase:
    """Lo que ocupa cada cosa y lo que creció; una tabla que no salía en la foto, ``None``."""
    semana, mes = _foto_de_hace(fotos, hoy, 7), _foto_de_hace(fotos, hoy, 30)

    def crece(tabla: TamanoTabla, foto: Registro | None) -> int | None:
        antes = foto.datos["tablas"].get(tabla.nombre) if foto else None
        return None if antes is None else tabla.bytes - antes

    return TamanoBase(
        total=total,
        foto_7d=date.fromisoformat(semana.periodo) if semana else None,
        foto_30d=date.fromisoformat(mes.periodo) if mes else None,
        crece_7d=total - semana.datos["total"] if semana else None,
        crece_30d=total - mes.datos["total"] if mes else None,
        tablas=[
            TablaMedida(t.nombre, t.bytes, t.filas, crece(t, semana), crece(t, mes)) for t in tablas
        ],
    )


def tamano_base(hoy: date) -> TamanoBase:
    total, tablas = medir(TABLAS)
    desde = hoy - timedelta(days=30 + _HOLGURA_DIAS)
    return comparar(
        total, tablas, registros.todos(registros.TAMANO_BASE, desde=desde.isoformat()), hoy
    )
