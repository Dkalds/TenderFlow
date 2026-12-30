"""v187: ``tender_fact_sheets.attempts``.

Lo que se fija: en la base migrada a head la columna existe, es ``NOT NULL`` y
nace a cero.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from db.database import connect


def test_la_base_migrada_tiene_la_columna(tmp_db: tuple[ModuleType, Path]) -> None:
    with connect() as c:
        fila = c.execute(
            "SELECT is_nullable, column_default FROM information_schema.columns "
            # Sin el schema, la fila puede ser la de otro worker de la misma base.
            "WHERE table_schema = current_schema() "
            "AND table_name = 'tender_fact_sheets' AND column_name = 'attempts'"
        ).fetchone()
    assert fila is not None
    assert fila[0] == "NO"
    assert str(fila[1]) == "0"
