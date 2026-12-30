"""Tests para db.rate_limits."""

from __future__ import annotations

import time


def test_db_rate_limit_cleanup_expired(tmp_db):
    """Borra lo caducado y respeta lo vigente: borrarlo levantaría un bloqueo de login."""
    from db.rate_limits import cleanup_expired

    db_mod, _ = tmp_db
    ahora = time.time()
    with db_mod.connect() as c:
        for key, ts in (("vieja", ahora - 2 * 86_400), ("vigente", ahora)):
            c.execute("INSERT INTO rate_limits (key, ts) VALUES (%s, %s)", (key, ts))

    assert cleanup_expired() == 1

    with db_mod.connect_read() as c:
        assert c.execute("SELECT key FROM rate_limits").fetchall() == [("vigente",)]


def test_db_record_failed_login_increments(tmp_db):
    from db.rate_limits import is_login_locked_out, record_failed_login

    c1 = record_failed_login("client_x")
    c2 = record_failed_login("client_x")
    assert c2 == c1 + 1
    # Por debajo del máximo no hay bloqueo ni segundos de espera que anunciar.
    assert is_login_locked_out("client_x", max_attempts=5) == (False, 0.0)


def test_db_rate_limit_fail_closed_on_db_error(tmp_db):
    from unittest.mock import patch

    from db.rate_limits import check_rate_limit_db

    with patch("db.rate_limits._connect", side_effect=RuntimeError("db error")):
        result = check_rate_limit_db("test_key", max_calls=5)
    assert result is False
