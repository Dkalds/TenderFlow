"""v189: la purga de ``jobs`` recorre ``ix_jobs_terminados``, cuyo predicado es el suyo."""

from __future__ import annotations

import pytest

from db.alembic.versions.v189_jobs_terminados_indice import PREDICADO
from db.retention import _SOLO_SI
from tests.planes import plan


@pytest.mark.usefixtures("tmp_db")
def test_la_purga_de_jobs_recorre_el_indice() -> None:
    assert _SOLO_SI["jobs"] == PREDICADO
    purga = f"SELECT ctid FROM jobs WHERE updated_at < now() AND {PREDICADO} LIMIT 5000"  # noqa: S608 -- constante de db/retention.py
    assert "ix_jobs_terminados" in plan(purga)
