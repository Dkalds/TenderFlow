"""v189: ``ix_jobs_terminados`` sobre ``jobs(updated_at)`` para la purga.

Lo que se fija: el predicado del índice es el de la purga
(``db.retention._SOLO_SI["jobs"]``) y la purga de ``jobs`` lo recorre en la base
migrada.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v189_jobs_terminados_indice import PREDICADO
from db.database import connect
from db.retention import _SOLO_SI


def test_el_predicado_es_el_de_la_purga() -> None:
    assert _SOLO_SI["jobs"] == PREDICADO


@pytest.mark.usefixtures("tmp_db")
def test_la_purga_de_jobs_recorre_el_indice() -> None:
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        plan = "\n".join(
            str(f[0])
            for f in c.execute(
                # S608 no aplica: el predicado es una constante de db/retention.py.
                "EXPLAIN SELECT ctid FROM jobs WHERE updated_at < now() AND "  # noqa: S608
                + _SOLO_SI["jobs"]
                + " LIMIT 5000"
            ).fetchall()
        )
    assert "ix_jobs_terminados" in plan
