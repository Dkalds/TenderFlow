"""``db.job_locks`` (ADR-012, ADR-022) contra Postgres: exclusión, TTL y holder."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.job_locks import acquire, release, release_many, renew, visto_desde

pytestmark = pytest.mark.usefixtures("tmp_db")


def is_held(name: str) -> bool:
    """True si el lock está tomado y no ha expirado (lectura directa de la tabla)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM job_locks WHERE name = %s AND expires_at > %s",
            (name, datetime.now(UTC).isoformat()),
        ).fetchone()
    return row is not None


def test_dentro_del_ttl_solo_lo_toma_el_primero() -> None:
    assert acquire("job", ttl_seconds=60, holder="plane_a") is True
    assert acquire("job", ttl_seconds=60, holder="plane_a") is False
    assert acquire("job", ttl_seconds=60, holder="plane_b") is False
    with connect() as conn:
        row = conn.execute("SELECT holder FROM job_locks WHERE name = 'job'").fetchone()
    assert row[0] == "plane_a"


def test_sin_holder_se_toma_se_suelta_y_no_se_suelta_dos_veces() -> None:
    assert acquire("job", ttl_seconds=60) is True
    assert is_held("job") is True
    assert release("job") is True
    assert is_held("job") is False
    assert release("job") is False


def test_quien_excede_su_ttl_no_suelta_ni_renueva_el_lock_de_quien_lo_relevo() -> None:
    assert acquire("job", ttl_seconds=0, holder="worker_a") is True
    assert acquire("job", ttl_seconds=600, holder="worker_b") is True

    assert renew("job", holder="worker_a", ttl_seconds=600) is False
    assert release("job", holder="worker_a") is False
    assert is_held("job") is True

    assert release("job", holder="worker_b") is True
    assert is_held("job") is False


def test_renew_extiende_el_ttl_del_dueno() -> None:
    assert acquire("job", ttl_seconds=0, holder="worker_a") is True
    assert is_held("job") is False

    assert renew("job", holder="worker_a", ttl_seconds=600) is True
    assert is_held("job") is True


def test_release_many_borra_de_una_vez_solo_los_del_holder() -> None:
    acquire("alert:a", ttl_seconds=60, holder="alertas")
    acquire("alert:b", ttl_seconds=60, holder="alertas")
    acquire("job_c", ttl_seconds=60, holder="otro")

    assert release_many([], holder="alertas") == 0
    assert is_held("alert:a") is True

    assert release_many(["alert:a", "alert:b", "job_c", "no_existe"], holder="alertas") == 2
    assert is_held("alert:a") is False
    assert is_held("alert:b") is False
    assert is_held("job_c") is True


def test_visto_desde_conserva_la_primera_vez_mientras_se_sigue_viendo() -> None:
    primera = visto_desde("aviso", ttl_seconds=60)

    assert visto_desde("aviso", ttl_seconds=60) == primera
    assert is_held("aviso")


def test_visto_desde_cuenta_como_nuevo_si_caduco() -> None:
    antes = datetime.now(UTC) - timedelta(days=30)
    with connect() as conn:
        conn.execute(
            "INSERT INTO job_locks (name, acquired_at, expires_at, holder) "
            "VALUES ('aviso', %s, %s, 'healthcheck')",
            (antes.isoformat(), (antes + timedelta(days=7)).isoformat()),
        )

    assert visto_desde("aviso", ttl_seconds=60) > antes.isoformat()
