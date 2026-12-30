"""``record_run`` (``services.extraction_runs``) persiste cómo acabó el run."""

from __future__ import annotations

from typing import Any

import pytest

from services.extraction_runs import record_run


def _fila(db_mod: Any) -> tuple[Any, ...]:
    with db_mod.connect() as c:
        return tuple(
            c.execute(
                "SELECT status, months_ok, licitaciones_nuevas FROM extraction_runs "
                "WHERE run_id = 'run'"
            ).fetchone()
        )


@pytest.mark.parametrize(("fallidos", "estado"), [(0, "ok"), (1, "partial")])
def test_record_run_persiste_las_metricas_y_el_estado(tmp_db, fallidos, estado):
    with record_run("run") as m:
        m.months_attempted = 2
        m.months_ok = 2 - fallidos
        m.months_failed = fallidos
        m.licitaciones_nuevas = 5
    assert _fila(tmp_db[0]) == (estado, 2 - fallidos, 5)


def test_record_run_marca_error_y_relanza(tmp_db):
    with pytest.raises(ValueError), record_run("run"):
        raise ValueError("boom")
    assert _fila(tmp_db[0]) == ("error", 0, 0)
