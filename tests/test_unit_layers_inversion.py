"""Inversión de capas entre ``observability/`` y las capas superiores (``db/``, ``shared/``).

Verifica los cuatro registros que eliminan las últimas entradas de
``scripts/check_layers.py`` (4 → 0):

1. ``observability.ops_events.register_pg_config`` ← ``db.connection``
2. ``observability.runtime_metrics.register_pool_stats_provider`` ← ``db.connection``
3. ``observability.alerts.register_cooldown_locks`` ← ``db.job_locks``
4. ``observability.mailer.register_https_transport`` ← ``shared.outbound_http``

Sin BD ni red: comprueba registro por defecto, resolución dinámica frente a
monkeypatch en el módulo proveedor, y degradación sin lanzar cuando no hay
colaborador registrado.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

import db.connection as db_conn
import db.job_locks as job_locks
import shared.outbound_http as outbound_http
from observability import alerts, mailer, ops_events, runtime_metrics


def _restaurar_locks(anterior: object) -> None:
    if anterior is None:
        alerts.register_cooldown_locks()
    else:
        alerts.register_cooldown_locks(
            acquire=anterior.acquire,
            release=anterior.release,
            release_many=anterior.release_many,
        )


# ── 1. ops_events ← db.connection ────────────────────────────────────────────


def test_ops_events_usa_proveedores_registrados_y_respeta_monkeypatch(monkeypatch) -> None:
    import psycopg

    monkeypatch.setattr(db_conn, "_database_url", lambda: "postgresql://u:p@localhost:5432/tf")
    monkeypatch.setattr(
        db_conn,
        "_pg_connect_kwargs",
        lambda url: {"sslrootcert": "db/certs/test-ca.crt", "options": f"-c app={url[:10]}"},
    )
    conectar = MagicMock()
    monkeypatch.setattr(psycopg, "connect", conectar)

    ops_events._flush_postgres([{"ts": "t", "event_type": "e", "value": None}])

    conectar.assert_called_once()
    assert conectar.call_args.args == ("postgresql://u:p@localhost:5432/tf",)
    assert conectar.call_args.kwargs["sslrootcert"] == "db/certs/test-ca.crt"
    assert conectar.call_args.kwargs["connect_timeout"] == 5


def test_ops_events_degrada_sin_proveedor_registrado(monkeypatch) -> None:
    import psycopg

    conectar = MagicMock()
    monkeypatch.setattr(psycopg, "connect", conectar)
    log = MagicMock()
    monkeypatch.setattr(ops_events, "log", log)

    anterior = ops_events.register_pg_config(None, None)
    try:
        ops_events.record_event("sin_config")
        ops_events.flush_events()
    finally:
        ops_events.register_pg_config(*anterior)

    conectar.assert_not_called()
    log.debug.assert_called_with("ops_events_pg_config_not_registered")


# ── 2. runtime_metrics ← db.connection ───────────────────────────────────────


def test_runtime_metrics_respeta_monkeypatch_sobre_pool_stats(monkeypatch) -> None:
    llamadas: list[str] = []

    def _stats_falso() -> dict[str, dict[str, int]]:
        llamadas.append("ok")
        return {
            "inversion_test": {
                "pool_max": 7,
                "pool_size": 4,
                "pool_available": 3,
                "requests_waiting": 0,
            }
        }

    monkeypatch.setattr(db_conn, "pool_stats", _stats_falso)
    runtime_metrics.refresh_db_pool_metrics()

    assert llamadas == ["ok"]
    assert runtime_metrics.db_pool_size.labels(pool="inversion_test")._value.get() == 7.0
    assert (
        runtime_metrics.db_pool_connections.labels(pool="inversion_test", state="used")._value.get()
        == 1.0
    )


def test_runtime_metrics_degrada_sin_proveedor_registrado(monkeypatch) -> None:
    log = MagicMock()
    monkeypatch.setattr(runtime_metrics, "log", log)

    anterior = runtime_metrics.register_pool_stats_provider(None)
    try:
        runtime_metrics.refresh_db_pool_metrics()
    finally:
        runtime_metrics.register_pool_stats_provider(anterior)

    log.debug.assert_called_once_with("db_pool_metrics_provider_not_registered")


# ── 3. alerts ← db.job_locks ─────────────────────────────────────────────────


def test_alerts_usa_job_locks_dinamicamente_con_monkeypatch(monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", "warn")
    adquiridos: list[tuple[str, int, str]] = []
    soltados: list[tuple[str, str]] = []
    lotes: list[tuple[list[str], str]] = []

    def _acquire(name: str, ttl_seconds: int = 600, holder: str = "") -> bool:
        adquiridos.append((name, ttl_seconds, holder))
        return len(adquiridos) == 1

    def _release(name: str, holder: str = "") -> bool:
        soltados.append((name, holder))
        return True

    def _release_many(names, holder: str = "") -> int:
        lotes.append((list(names), holder))
        return len(names)

    monkeypatch.setattr(job_locks, "acquire", _acquire)
    monkeypatch.setattr(job_locks, "release", _release)
    monkeypatch.setattr(job_locks, "release_many", _release_many)
    monkeypatch.setattr(alerts, "_send_smtp", lambda *_a, **_k: False)

    primera = alerts.notify("error", "Fallo", dedup_key="inv:1", cooldown_s=120)
    segunda = alerts.notify("error", "Fallo", dedup_key="inv:1", cooldown_s=120)
    alerts.cerrar_ventanas(["inv:1", "inv:2"])

    assert primera == "enviada"
    assert segunda == "suprimida_cooldown"
    assert adquiridos[0] == ("alert:inv:1", 120, "observability.alerts")
    assert soltados == [("alert:inv:1", "observability.alerts")]
    assert lotes == [(["alert:inv:1", "alert:inv:2"], "observability.alerts")]


def test_alerts_degrada_fail_open_sin_locks_registrados(monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", "warn")
    enviados: list[str] = []
    monkeypatch.setattr(
        alerts, "_send_smtp", lambda _lvl, title, *_a, **_k: enviados.append(title) or True
    )
    log = MagicMock()
    monkeypatch.setattr(alerts, "log", log)

    anterior = alerts.register_cooldown_locks()
    try:
        resultado = alerts.notify("error", "Sin locks", dedup_key="inv:failopen", cooldown_s=60)
        alerts._soltar_ventana("alert:inv:failopen")
        alerts.cerrar_ventanas(["inv:failopen"])
    finally:
        _restaurar_locks(anterior)

    assert resultado == "enviada"
    assert enviados == ["Sin locks"]
    assert log.warning.call_args.args[0] == "alert_cooldown_unavailable"


def test_alerts_rechaza_registro_parcial() -> None:
    with pytest.raises(ValueError, match="tres colaboradores"):
        alerts.register_cooldown_locks(acquire=job_locks.acquire)


# ── 4. mailer ← shared.outbound_http ─────────────────────────────────────────


class _RespuestaFalsa:
    def __init__(self, status: int, cuerpo: bytes) -> None:
        self.status_code = status
        self._cuerpo = cuerpo

    def iter_content(self):
        yield self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def test_mailer_tiene_transporte_registrado_y_respeta_ambos_monkeypatches(monkeypatch) -> None:
    assert mailer.pinned_https_request is not None
    llamadas_outbound: list[str] = []
    llamadas_mailer: list[str] = []

    def _falso_outbound(method, url, *, headers, body, timeout_seconds, allowed_hosts):
        llamadas_outbound.append(url)
        return _RespuestaFalsa(200, json.dumps({"id": "out-1"}).encode())

    def _falso_mailer(method, url, *, headers, body, timeout_seconds, allowed_hosts):
        llamadas_mailer.append(url)
        return _RespuestaFalsa(200, json.dumps({"id": "mail-1"}).encode())

    ns = SimpleNamespace(
        EMAIL_BACKEND="resend",
        EMAIL_FROM="no-reply@tenderflow.es",
        EMAIL_FROM_NAME="TenderFlow",
        EMAIL_REPLY_TO="",
        EMAIL_API_KEY=SecretStr("re_test"),
        ALERT_SMTP_USER="",
        ALERT_SMTP_PASSWORD=SecretStr(""),
        ALERT_SMTP_HOST="",
        ALERT_SMTP_PORT=587,
    )
    monkeypatch.setattr("config.settings", ns)

    # 1) Parche sobre shared.outbound_http.pinned_https_request (lookup dinámico)
    monkeypatch.setattr(outbound_http, "pinned_https_request", _falso_outbound)
    r1 = mailer.enviar(mailer.Mensaje(to="ana@example.com", subject="s", text="t"))
    assert r1.ok and r1.provider_id == "out-1"
    assert llamadas_outbound == ["https://api.resend.com/emails"]

    # 2) Parche directo sobre observability.mailer.pinned_https_request (tests/test_mailer.py)
    monkeypatch.setattr(mailer, "pinned_https_request", _falso_mailer)
    r2 = mailer.enviar(mailer.Mensaje(to="ana@example.com", subject="s", text="t"))
    assert r2.ok and r2.provider_id == "mail-1"
    assert llamadas_mailer == ["https://api.resend.com/emails"]


def test_mailer_sin_transporte_registrado_no_propaga(monkeypatch) -> None:
    ns = SimpleNamespace(
        EMAIL_BACKEND="resend",
        EMAIL_FROM="no-reply@tenderflow.es",
        EMAIL_FROM_NAME="TenderFlow",
        EMAIL_REPLY_TO="",
        EMAIL_API_KEY=SecretStr("re_test"),
        ALERT_SMTP_USER="",
        ALERT_SMTP_PASSWORD=SecretStr(""),
        ALERT_SMTP_HOST="",
        ALERT_SMTP_PORT=587,
    )
    monkeypatch.setattr("config.settings", ns)

    anterior = mailer.register_https_transport(None)
    try:
        resultado = mailer.enviar(mailer.Mensaje(to="ana@example.com", subject="s", text="t"))
    finally:
        mailer.register_https_transport(anterior)

    assert resultado.ok is False
    assert resultado.motivo == "network"
    assert "no registrado" in (resultado.error or "")


def test_worker_y_run_update_registran_transporte_https(monkeypatch) -> None:
    """Un worker autónomo o run_update recién arrancado registra el transporte HTTPS."""
    import sys

    from scheduler import run_update
    from scheduler import worker as worker_mod

    anterior = mailer.register_https_transport(None)
    try:
        assert mailer.pinned_https_request is None
        worker_mod.registrar_colaboradores_extraccion()
        assert mailer.pinned_https_request is not None

        # arrancar_en_hilo también garantiza el registro antes de lanzar hilos
        mailer.register_https_transport(None)
        monkeypatch.setenv("JOBS_CONSUMIDORES", "1")
        monkeypatch.setattr(worker_mod.Worker, "run_forever", lambda self, **_k: None)
        w = worker_mod.arrancar_en_hilo()
        w.detener()
        assert mailer.pinned_https_request is not None

        # main() del worker garantiza el registro antes de ejecutar el bucle
        mailer.register_https_transport(None)
        monkeypatch.setattr("db.database.init_db", lambda: None)
        monkeypatch.setattr(worker_mod.signal, "signal", lambda *_a: None)
        assert worker_mod.main() == 0
        assert mailer.pinned_https_request is not None

        # run_update.main() garantiza el transporte HTTPS antes de correr el pipeline
        mailer.register_https_transport(None)
        monkeypatch.setattr(sys, "argv", ["run_update", "--daily", "--fase", "cierre"])
        monkeypatch.setattr(
            run_update,
            "run_post_ingestion_only",
            lambda *, lane: {"status": "ok", "steps": {}},
        )
        assert run_update.main() == 0
        assert mailer.pinned_https_request is not None
    finally:
        mailer.register_https_transport(anterior)
