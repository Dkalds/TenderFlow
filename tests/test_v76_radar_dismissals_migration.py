"""Regresión unitaria de la migración v76 (``radar_dismissals``).

La base de tests se copia sin permisos (``tests/conftest.py``), así que quién
puede leer la tabla no se ve con BD: se llama a ``upgrade()`` con un ``op`` de
mentira y se mira el SQL.
"""

from __future__ import annotations

import importlib
from typing import Any


class _RecordingOp:
    """``op`` de mentira: anota qué SQL se ejecuta."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def create_table(self, name: str, *columns: Any) -> None:
        return None

    def execute(self, statement: Any) -> None:
        self.statements.append(str(statement))


def test_v76_cierra_la_data_api_sobre_la_tabla(monkeypatch) -> None:
    """Tabla per-user: sin esto queda expuesta a ``anon``/``authenticated``."""
    migration = importlib.import_module("db.alembic.versions.v76_radar_dismissals")
    monkeypatch.setattr(migration, "_is_postgres", lambda: True)
    fake_op = _RecordingOp()
    monkeypatch.setattr(migration, "op", fake_op)

    migration.upgrade()

    sql = "\n".join(fake_op.statements)
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "REVOKE ALL ON TABLE radar_dismissals FROM anon" in sql
    assert "REVOKE ALL ON TABLE radar_dismissals FROM authenticated" in sql
    assert "TO tenderflow_app" in sql
