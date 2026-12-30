"""Tests for db/feature_flags.py."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def db(tmp_db):
    yield tmp_db[0]


def _flag(name: str) -> dict[str, Any] | None:
    """La fila del flag tal como la lista Administración (``list_flags``)."""
    from db.feature_flags import list_flags

    return next((f for f in list_flags() if f["name"] == name), None)


# ── set_flag ──────────────────────────────────────────────────────────────────


def test_set_flag_creates_new_flag(db):
    from db.feature_flags import set_flag

    set_flag("my_flag", enabled=True, rollout_pct=100)
    row = _flag("my_flag")
    assert row is not None
    assert row["name"] == "my_flag"
    assert row["enabled"] == 1


def test_set_flag_updates_existing_flag(db):
    from db.feature_flags import set_flag

    set_flag("flag_a", enabled=True, rollout_pct=100)
    set_flag("flag_a", enabled=False, rollout_pct=0)
    row = _flag("flag_a")
    assert row is not None
    assert row["enabled"] == 0
    assert row["rollout_pct"] == 0


# ── is_enabled ────────────────────────────────────────────────────────────────


def test_is_enabled_returns_false_for_missing_flag(db):
    from db.feature_flags import is_enabled

    assert is_enabled("does_not_exist") is False


def test_is_enabled_returns_false_when_disabled(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("disabled_flag", enabled=False, rollout_pct=100)
    assert is_enabled("disabled_flag") is False


def test_is_enabled_returns_true_when_pct_100(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("full_rollout", enabled=True, rollout_pct=100)
    assert is_enabled("full_rollout") is True


def test_is_enabled_returns_false_when_pct_0(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("zero_pct", enabled=True, rollout_pct=0)
    assert is_enabled("zero_pct") is False


def test_is_enabled_user_email_in_allowlist(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("allowlist_flag", enabled=True, rollout_pct=0, user_emails="allowed@test.com")
    assert is_enabled("allowlist_flag", user_email="allowed@test.com") is True


def test_is_enabled_user_email_not_in_allowlist(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("allowlist_flag2", enabled=True, rollout_pct=0, user_emails="other@test.com")
    assert is_enabled("allowlist_flag2", user_email="notlisted@test.com") is False


def test_is_enabled_email_case_insensitive(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("case_flag", enabled=True, rollout_pct=0, user_emails="User@Test.COM")
    assert is_enabled("case_flag", user_email="user@test.com") is True


def test_is_enabled_partial_rollout_deterministic(db):
    """Cada correo cae siempre en el mismo cubo: subir el porcentaje añade, no quita."""
    from db.feature_flags import is_enabled, set_flag

    # sha256("partial_flag:<correo>") % 100
    cubos = {"test@example.com": 42, "luis@example.com": 60, "ana@example.com": 71}
    # 42 y 60 son también los bordes: el cubo N entra a partir de N + 1 %.
    for pct in (42, 43, 60, 65):
        set_flag("partial_flag", enabled=True, rollout_pct=pct)
        activos = {correo for correo in cubos if is_enabled("partial_flag", user_email=correo)}
        assert activos == {correo for correo, cubo in cubos.items() if cubo < pct}, pct


def test_is_enabled_partial_rollout_without_email(db):
    from db.feature_flags import is_enabled, set_flag

    set_flag("partial_no_email", enabled=True, rollout_pct=50)
    # Without email, rollout_pct > 0 but < 100 → False (needs email for deterministic hash)
    assert is_enabled("partial_no_email") is False


# ── list_flags ────────────────────────────────────────────────────────────────


def test_list_flags_sorted_by_name(db):
    from db.feature_flags import list_flags, set_flag

    set_flag("zzz_flag")
    set_flag("aaa_flag")
    names = [f["name"] for f in list_flags()]
    aaa_idx = names.index("aaa_flag")
    zzz_idx = names.index("zzz_flag")
    assert aaa_idx < zzz_idx
