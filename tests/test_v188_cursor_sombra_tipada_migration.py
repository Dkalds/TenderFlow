"""v188: ``idx_lic_cursor_ts`` sobre ``(fecha_publicacion_ts DESC, id_externo DESC)``.

Lo que se fija: el keyset del listado por cursor puede recorrerlo en orden, sin
ordenar.
"""

from __future__ import annotations

import pytest

from db.database import connect


@pytest.mark.usefixtures("tmp_db")
def test_el_keyset_tipado_recorre_el_indice() -> None:
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        c.execute("SET enable_sort = off")
        # Si no, el índice simple de v134 más un incremental sort también sirve.
        c.execute("SET enable_incremental_sort = off")
        plan = "\n".join(
            str(fila[0])
            for fila in c.execute(
                "EXPLAIN SELECT id_externo FROM licitaciones "
                "ORDER BY fecha_publicacion_ts DESC, id_externo DESC LIMIT 20"
            ).fetchall()
        )
    assert "idx_lic_cursor_ts" in plan
