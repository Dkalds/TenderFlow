"""Huellas de los secretos por plano (v214): desde cuándo se ve cada valor.

Solo SQL. Qué se vigila y cuándo se avisa lo decide ``services/secretos_edad.py``.
"""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict

from db.database import connect, connect_read


class EdadSecreto(TypedDict):
    """Una fila sin la huella: lo que necesita quien avisa."""

    plano: str
    nombre: str
    vista_desde: datetime
    #: Primera huella: el secreto ya existía y su edad real se desconoce.
    estrenada: bool
    comprobada_en: datetime


def huellas(plano: str) -> dict[str, str]:
    """``nombre → huella`` de un plano."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT nombre, huella FROM secretos_huellas WHERE plano = %s", (plano,)
        ).fetchall()
    return {str(f[0]): str(f[1]) for f in filas}


def marcar_comprobada(plano: str, nombre: str) -> None:
    """El valor es el de la última vez: solo se anota que se miró."""
    with connect() as c:
        c.execute(
            "UPDATE secretos_huellas SET comprobada_en = now() WHERE plano = %s AND nombre = %s",
            (plano, nombre),
        )


def guardar_nueva(plano: str, nombre: str, huella: str) -> None:
    """Primera huella de un secreto, o valor nuevo: la edad empieza ahora."""
    with connect() as c:
        c.execute(
            "INSERT INTO secretos_huellas (plano, nombre, huella) VALUES (%s, %s, %s) "
            "ON CONFLICT (plano, nombre) DO UPDATE SET huella = excluded.huella, "
            "vista_desde = now(), estrenada = false, comprobada_en = now()",
            (plano, nombre, huella),
        )


def edades() -> list[EdadSecreto]:
    """Todas las filas, sin la huella."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT plano, nombre, vista_desde, estrenada, comprobada_en "
            "FROM secretos_huellas ORDER BY vista_desde, plano, nombre"
        ).fetchall()
    return [
        EdadSecreto(
            plano=str(f[0]),
            nombre=str(f[1]),
            vista_desde=f[2],
            estrenada=bool(f[3]),
            comprobada_en=f[4],
        )
        for f in filas
    ]
