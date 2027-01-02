"""Certificados ENS de empresas, del registro público del CCN (tabla ``certificados_ens``)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import astuple, dataclass
from datetime import date
from typing import Literal

from db.database import connect, connect_read


@dataclass(frozen=True)
class CertificadoEns:
    """Un sistema certificado. Una empresa puede tener varios."""

    certificado_id: str
    nif: str
    nombre: str
    domicilio: str | None
    localidad: str | None
    web: str | None
    categoria: Literal["BASICA", "MEDIA", "ALTA"]
    concedido_en: date
    caduca_en: date


class LecturaIncompletaError(RuntimeError):
    """El registro trajo tan poco que es más creíble un fallo suyo que tantas bajas."""


def reemplazar(filas: Sequence[CertificadoEns]) -> int:
    """Sustituye todo lo guardado por ``filas``, en una transacción.

    Lanza :class:`LecturaIncompletaError`, sin tocar nada, si no trae ninguna o trae
    menos de la mitad de las que había.
    """
    with connect() as c:
        (habia,) = c.execute("SELECT count(*) FROM certificados_ens").fetchone()
        if not filas or len(filas) * 2 < habia:
            raise LecturaIncompletaError(
                f"El registro ENS trae {len(filas)} certificados y había {habia}: no se toca"
            )
        c.execute("DELETE FROM certificados_ens")
        c.executemany(
            "INSERT INTO certificados_ens (certificado_id, nif, nombre, domicilio, localidad, "
            "web, categoria, concedido_en, caduca_en) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (certificado_id) DO NOTHING",
            [astuple(fila) for fila in filas],
        )
    return len(filas)


def vigentes(nif: str, hoy: date) -> list[CertificadoEns]:
    """Los que no han caducado, primero el que más dura."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT certificado_id, nif, nombre, domicilio, localidad, web, categoria, "
            "concedido_en, caduca_en FROM certificados_ens "
            "WHERE nif = %s AND caduca_en >= %s ORDER BY caduca_en DESC, certificado_id",
            (nif, hoy),
        ).fetchall()
    return [CertificadoEns(*fila) for fila in filas]
