"""Siembra y consulta del maestro de empresas para sus tests contra Postgres."""

from __future__ import annotations

from typing import Any

from db.database import connect
from db.upsert import Adjudicacion, Licitacion, replace_adjudicaciones_batch, upsert_licitaciones

#: NIF de sociedades inventadas, con la letra de control correcta.
SL = "B12345674"
OTRA_SL = "B11111119"


def adjudicar(lic: str, *adjudicatarios: tuple[str, str | None], fuente: str = "placsp") -> None:
    """Da de alta la licitación con una adjudicación por cada ``(nombre, nif)``."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic, titulo="Soporte SAP", fecha_publicacion="2026-01-15", fuente=fuente
            )
        ]
    )
    adjudicaciones = [
        Adjudicacion(licitacion_id=lic, nombre=n, nif=nif, importe_adjudicado=1000.0)
        for n, nif in adjudicatarios
    ]
    assert replace_adjudicaciones_batch({lic: adjudicaciones})[2] == 0


def filas(sql: str, *parametros: object) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, parametros).fetchall()]
