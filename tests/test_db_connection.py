"""Tests para db/connection.py — helpers de fecha, connect y los pools."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg_pool
import pytest

from config import settings
from db import connection as conn_mod
from db.connection import connect, connect_read, now_utc, now_utc_iso


def test_now_utc_es_el_instante_actual_en_utc():
    antes = datetime.now(UTC)
    ahora, iso = now_utc(), datetime.fromisoformat(now_utc_iso())

    assert ahora.tzinfo == UTC
    assert iso.tzinfo is not None
    assert antes <= ahora <= iso <= datetime.now(UTC)


# ── connect / connect_read / close_pool ──────────────────────────────────────


def test_connect_read_after_write(tmp_db):
    """connect_read() ve los datos escritos con connect()."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO api_keys(name, key_hash, created_at, is_active) VALUES (%s, %s, %s, %s)",
            # Inactiva: una activa sin dueño ni caducidad viola v183.
            ("test-read", "hash-abc", now_utc_iso(), 0),
        )

    with connect_read() as conn:
        row = conn.execute(
            "SELECT name FROM api_keys WHERE key_hash = %s", ("hash-abc",)
        ).fetchone()
        assert row is not None
        assert row[0] == "test-read"


def test_unit_close_pool_closes_pg_pool(tmp_db):
    """close_pool() cierra el pool Postgres compartido y permite reabrirlo."""
    with connect() as c:
        c.execute("SELECT 1")
    assert conn_mod._pg_pool is not None

    tmp_db[0].close_pool()
    assert conn_mod._pg_pool is None

    with connect() as c:
        assert c.execute("SELECT 1").fetchone()[0] == 1


def test_un_proceso_que_no_cierra_el_pool_sale_sin_esperar_a_sus_hilos(tmp_db):
    """Sin el cierre al salir, psycopg_pool espera 5 s a cada hilo y lo avisa por stderr."""
    codigo = "from db.connection import connect\nwith connect() as c: c.execute('SELECT 1')"
    proceso = subprocess.run(
        [sys.executable, "-c", codigo],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "ENV": "dev", "DATABASE_URL": conn_mod._database_url()},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert proceso.returncode == 0, proceso.stderr
    assert "couldn't stop thread" not in proceso.stderr


@pytest.mark.parametrize(
    ("sql", "params"),
    [
        ("SELECT notas FROM extraction_runs WHERE notas LIKE 'daily|%%' LIMIT %s", (10,)),
        ("SELECT notas FROM extraction_runs WHERE notas LIKE 'daily|%'", None),
    ],
    ids=["con-parametros-se-dobla", "sin-parametros-va-tal-cual"],
)
def test_porcentaje_literal_en_un_like(tmp_db, sql, params):
    """Un ``%`` sin doblar en una sentencia CON parámetros se lee como placeholder (ADR-018)."""
    with connect() as c:
        for i, notas in enumerate(("daily|ok", "otro|ok")):
            c.execute(
                "INSERT INTO extraction_runs (run_id, started_at, status, notas) "
                "VALUES (%s, %s, %s, %s)",
                (f"run-{i}", now_utc_iso(), "ok", notas),
            )
        filas = c.execute(sql, params).fetchall()

    assert [f[0] for f in filas] == ["daily|ok"]


# ── Pool Postgres: kwargs, timeouts y redacción del DSN ──────────────────────


@pytest.fixture
def ajustar(monkeypatch):
    """Fija los settings de la conexión: ``ajustar(DB_CONNECT_TIMEOUT=0)`` cambia solo ese."""

    def _ajustar(**cambios: Any) -> None:
        base = {
            "DB_STATEMENT_TIMEOUT_MS": 30_000,
            "DB_IDLE_TX_TIMEOUT_MS": 60_000,
            "DB_CONNECT_TIMEOUT": 10,
            "DATABASE_SSL_ROOT_CERT": "",
        }
        for nombre, valor in {**base, **cambios}.items():
            monkeypatch.setattr(settings, nombre, valor)

    _ajustar()
    return _ajustar


def test_pg_connect_kwargs_defaults(ajustar):
    kwargs = conn_mod._pg_connect_kwargs()
    assert kwargs["options"] == (
        "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=60000"
    )
    assert kwargs["connect_timeout"] == 10
    assert "sslrootcert" not in kwargs


def test_pg_connect_kwargs_zero_disables_timeouts(ajustar):
    """0 = sin límite: la opción correspondiente no debe incluirse."""
    ajustar(DB_STATEMENT_TIMEOUT_MS=0, DB_IDLE_TX_TIMEOUT_MS=0, DB_CONNECT_TIMEOUT=0)

    kwargs = conn_mod._pg_connect_kwargs()
    assert "options" not in kwargs
    assert "connect_timeout" not in kwargs


def test_pg_connect_kwargs_includes_sslrootcert_when_set(ajustar):
    ajustar(DATABASE_SSL_ROOT_CERT="  db/certs/prod-ca-2021.crt  ")
    assert conn_mod._pg_connect_kwargs()["sslrootcert"] == "db/certs/prod-ca-2021.crt"


def test_get_pg_pool_creates_pool_with_kwargs(monkeypatch, ajustar):
    ajustar(DB_POOL_SIZE=5)
    monkeypatch.setattr(conn_mod, "_pg_pool", None)
    monkeypatch.setattr(conn_mod, "_database_url", lambda: "postgresql://u:p@h:5432/d")
    creado: dict[str, Any] = {}
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", lambda **kw: creado.update(kw) or "pool")

    assert conn_mod._get_pg_pool() == "pool"
    assert creado["max_size"] == 5
    assert "statement_timeout=30000" in creado["kwargs"]["options"]


def test_get_pg_pool_wraps_connection_error_without_leaking_dsn(monkeypatch):
    """Si ConnectionPool() falla, el error no debe filtrar la password del DSN."""
    fake_dsn = "postgresql://u:s3cr3tpw@h:5432/d"  # pragma: allowlist secret
    monkeypatch.setattr(conn_mod, "_pg_pool", None)
    monkeypatch.setattr(conn_mod, "_database_url", lambda: fake_dsn)

    def _falla(**_kwargs: Any) -> None:
        raise RuntimeError(f"connect failed: {fake_dsn}")

    monkeypatch.setattr(psycopg_pool, "ConnectionPool", _falla)

    with pytest.raises(RuntimeError, match="No se pudo crear el pool Postgres") as exc_info:
        conn_mod._get_pg_pool()
    assert "s3cr3tpw" not in str(exc_info.value)


class _FakeConn:
    """Conexión (y su cursor) que anota los ``set_config`` y los commits."""

    def __init__(self, *, autocommit: bool) -> None:
        self.autocommit = autocommit
        self.ajustes: dict[str, str] = {}
        self.commits = 0

    def cursor(self) -> _FakeConn:
        return self

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, _sql: str, params: tuple[str, str] | None = None) -> None:
        if params:
            self.ajustes[params[0]] = params[1]

    def commit(self) -> None:
        self.commits += 1


_TIMEOUTS = {"statement_timeout": "30000", "idle_in_transaction_session_timeout": "60000"}
#: No dependen de ningún setting. Supabase sirve ``extra_float_digits = 0`` (los ``real``
#: llegarían con 6 cifras) y ``hnsw.iterative_scan = off`` (la búsqueda filtrada saldría corta).
_SIEMPRE = {
    "extra_float_digits": "3",
    "hnsw.iterative_scan": "strict_order",
    "hnsw.max_scan_tuples": "400",
}


@pytest.mark.parametrize(
    ("read_only", "cambios", "esperado"),
    [
        (False, {}, {**_TIMEOUTS, **_SIEMPRE}),
        (True, {}, {**_TIMEOUTS, **_SIEMPRE, "default_transaction_read_only": "on"}),
        # 0 = sin límite: no se emite ningún timeout.
        (False, {"DB_STATEMENT_TIMEOUT_MS": 0, "DB_IDLE_TX_TIMEOUT_MS": 0}, _SIEMPRE),
    ],
    ids=["escritura", "lectura", "sin-limite"],
)
def test_configure_fija_los_ajustes_con_set(ajustar, read_only, cambios, esperado):
    """Van con ``set_config`` además de por ``options``: el pooler descarta este último."""
    ajustar(**cambios)
    conn = _FakeConn(autocommit=read_only)

    conn_mod._make_pg_configure(read_only=read_only)(conn)

    assert conn.ajustes == esperado
    # Sin autocommit el `set_config` abrió transacción: sin commit, el reset del
    # pool haría rollback y los ajustes se perderían.
    assert conn.commits == (0 if read_only else 1)
