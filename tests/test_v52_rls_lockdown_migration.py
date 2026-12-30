"""Tests unitarios para la migración v52 (RLS lockdown) con ``alembic.op`` mockeado.

No requiere una BD Postgres real: mockea ``op.execute()`` para verificar qué SQL
se ejecuta al subir y al bajar. La aplicación
real de este SQL contra un Postgres vivo se valida por separado (ver
``docs/runbooks/persistence-tripwires.md``, Parte 2), no por esta suite unitaria.
"""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock


def _load_migration():
    return importlib.import_module("db.alembic.versions.v52_rls_lockdown")


def test_upgrade_enables_rls_and_revokes_on_postgres(monkeypatch):
    mod = _load_migration()
    monkeypatch.setattr(mod, "_is_postgres", lambda: True)
    execute_mock = MagicMock()
    monkeypatch.setattr(mod.op, "execute", execute_mock)

    mod.upgrade()

    calls = [c.args[0] for c in execute_mock.call_args_list]
    assert calls == [mod._ENABLE_RLS, mod._REVOKE_EXPOSED_ROLES]


def test_downgrade_regrants_and_disables_rls_on_postgres(monkeypatch):
    """Downgrade reversa al estado inseguro previo -- solo para rollback."""
    mod = _load_migration()
    monkeypatch.setattr(mod, "_is_postgres", lambda: True)
    execute_mock = MagicMock()
    monkeypatch.setattr(mod.op, "execute", execute_mock)

    mod.downgrade()

    calls = [c.args[0] for c in execute_mock.call_args_list]
    assert calls == [mod._REGRANT_EXPOSED_ROLES, mod._DISABLE_RLS]


def test_revoke_sql_guards_role_existence():
    """El REVOKE debe estar guardado por pg_roles (no falla si anon/authenticated no existen)."""
    mod = _load_migration()
    assert "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')" in mod._REVOKE_EXPOSED_ROLES
    assert (
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated')"
        in mod._REVOKE_EXPOSED_ROLES
    )


def test_enable_rls_excludes_alembic_version_table():
    mod = _load_migration()
    assert "tablename <> 'alembic_version'" in mod._ENABLE_RLS
