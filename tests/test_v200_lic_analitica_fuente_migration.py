"""v200: ``idx_lic_analitica`` incluye ``fuente``.

Qué columnas tiene que cubrir lo fija ``tests/test_v144_indices_analitica.py``
contra las consultas, a partir de ``COLUMNAS_CUBIERTAS``. Aquí, que el índice de
la base migrada es uno, válido y lleva justo esas columnas.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v200_lic_analitica_fuente import COLUMNAS_CUBIERTAS
from db.database import connect


@pytest.mark.usefixtures("tmp_db")
def test_en_la_base_migrada_queda_un_solo_indice_valido_con_la_columna() -> None:
    with connect() as c:
        filas = c.execute(
            "SELECT c.relname, i.indisvalid, pg_get_indexdef(i.indexrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            # Los tests en paralelo comparten catálogo: solo el schema de este.
            "WHERE c.relname LIKE 'idx_lic_analitica%' "
            "AND c.relnamespace = current_schema()::regnamespace"
        ).fetchall()
    [(nombre, valido, definicion)] = [tuple(f) for f in filas]
    assert nombre == "idx_lic_analitica"
    assert valido
    assert definicion.endswith(f"(fecha_publicacion) INCLUDE ({', '.join(COLUMNAS_CUBIERTAS)})")
