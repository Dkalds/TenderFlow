"""v193: ``acta_extracciones.attempts`` e ``idx_acta_puntuaciones_licitador``.

Lo que se fija: en la base migrada a head existen la columna entera ``NOT NULL``
con ``DEFAULT 0`` y el índice por ``licitador_normalizado``.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from db.database import connect


def test_la_base_migrada_tiene_columna_e_indice(tmp_db: tuple[ModuleType, Path]) -> None:
    # `current_schema()`: con xdist la base tiene un schema por worker además
    # de `public`, y sin acotar `fetchone()` devolvía el de cualquiera.
    with connect() as c:
        columna = c.execute(
            "SELECT is_nullable, column_default FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'acta_extracciones' AND column_name = 'attempts'"
        ).fetchone()
        indice = c.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND indexname = 'idx_acta_puntuaciones_licitador'"
        ).fetchone()
    assert columna is not None
    assert (columna[0], str(columna[1])) == ("NO", "0")
    assert indice is not None
    assert "(licitador_normalizado)" in indice[0]
