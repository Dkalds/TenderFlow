"""``db.sessions.validate_session_principal``: quién es el principal y qué sesiones no valen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.sessions import _hash_token, create_session, revoke_session, validate_session_principal
from tests.usuarios import crear_usuario


@pytest.fixture(autouse=True)
def _tmp_db(tmp_db):
    """Schema Postgres aislado por test."""


def _ejecutar(sql: str, *params: object) -> None:
    with connect() as c:
        c.execute(sql, params)


@pytest.mark.parametrize("admin", [0, 1])
def test_returns_session_user_and_mfa_state(admin: int) -> None:
    user_id = crear_usuario("user@example.com", "Nombre Visible")
    _ejecutar("UPDATE users SET is_admin = %s WHERE id = %s", admin, user_id)

    principal = validate_session_principal(create_session(user_id, ip="10.0.0.1"))

    assert principal is not None
    assert principal["user_id"] == principal["id"] == user_id
    assert principal["email"] == "user@example.com"
    assert principal["display_name"] == "Nombre Visible"
    assert principal["is_admin"] is bool(admin)
    assert principal["mfa_required"] is False
    assert principal["ip"] == "10.0.0.1"
    assert principal["authenticated_at"]


@pytest.mark.parametrize("confirmado", [True, False])
def test_solo_un_totp_confirmado_exige_mfa(confirmado: bool) -> None:
    from db.totp import save_totp_secret

    user_id = crear_usuario("user@example.com")
    token = create_session(user_id)  # antes del TOTP: también vale para una sesión ya abierta
    save_totp_secret(user_id, "SECRETO-BASE32", confirmed=confirmado)

    principal = validate_session_principal(token)
    assert principal is not None
    assert principal["mfa_required"] is confirmado


def test_unknown_revoked_or_deactivated_returns_none() -> None:
    assert validate_session_principal("token-que-no-existe") is None

    user_id = crear_usuario("user@example.com")
    revocada, viva = create_session(user_id), create_session(user_id)
    revoke_session(revocada)
    assert validate_session_principal(revocada) is None
    assert validate_session_principal(viva) is not None

    ahora = datetime.now(UTC).isoformat()
    _ejecutar("UPDATE users SET deactivated_at = %s WHERE id = %s", ahora, user_id)
    assert validate_session_principal(viva) is None


def test_idle_session_is_revoked_and_rejected() -> None:
    """El plazo de inactividad es ``expires_at``: la fila queda como tras dos días sin uso."""
    token = create_session(crear_usuario("user@example.com"))
    ahora = datetime.now(UTC)
    _ejecutar(
        "UPDATE sessions SET last_seen_at = %s, expires_at = %s WHERE token_hash = %s",
        (ahora - timedelta(days=2)).isoformat(),
        (ahora - timedelta(days=1)).isoformat(),
        _hash_token(token),
    )

    assert validate_session_principal(token) is None

    with connect() as c:
        row = c.execute(
            "SELECT revoked FROM sessions WHERE token_hash = %s", (_hash_token(token),)
        ).fetchone()
    assert row[0], "la sesión inactiva debe quedar revocada"
