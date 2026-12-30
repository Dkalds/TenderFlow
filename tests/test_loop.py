"""Funciones internas de scheduler/loop.py y el registro de scheduler/jobs/."""

from __future__ import annotations

import functools
import os
import signal
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import structlog

from scheduler import loop
from scheduler.jobs import build_default_registry
from scheduler.jobs._base import ScheduledJob


@pytest.fixture
def fallos(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """El contador de fallos consecutivos, vacío y propio del test."""
    contador: dict[str, int] = {}
    monkeypatch.setattr(loop, "_consecutive_failures", contador)
    return contador


@pytest.mark.parametrize(
    ("valor", "opciones", "esperado"),
    [
        (None, {}, 42),
        ("10", {}, 10),
        ("not_a_number", {}, 42),
        ("0", {"min_value": 5}, 5),
        ("-5", {"min_value": 1}, 1),
    ],
)
def test_env_int(monkeypatch, valor: str | None, opciones: dict[str, int], esperado: int) -> None:
    monkeypatch.delenv("TEST_VAR_XYZ", raising=False)
    if valor is not None:
        monkeypatch.setenv("TEST_VAR_XYZ", valor)
    assert loop._env_int("TEST_VAR_XYZ", 42, **opciones) == esperado


class TestRunJob:
    def test_calls_function_and_logs(self, fallos) -> None:
        fallos["test_job"] = 2
        fn = MagicMock(return_value={"status": "ok"})
        with patch("scheduler.loop.log") as mock_log:
            assert loop._run_job("test_job", fn) is True
        fn.assert_called_once()
        mock_log.info.assert_called_once()
        assert fallos == {}, "un éxito pone a cero el backoff"

    def test_exception_is_caught_counted_and_notified(self, fallos) -> None:
        fn = MagicMock(side_effect=RuntimeError("boom"))
        with patch("scheduler.loop.log") as mock_log, patch("scheduler.loop.notify") as mock_notify:
            assert loop._run_job("test_job", fn) is False
        mock_notify.assert_called_once()
        mock_log.error.assert_called_once()
        assert mock_log.error.call_args.kwargs["exc_info"][1].args == ("boom",)
        assert fallos == {"test_job": 1}

    def test_heavy_flag_delegates_to_run_heavy_job(self) -> None:
        fn = MagicMock()
        with patch("scheduler.loop._run_heavy_job", return_value=True) as mock_heavy:
            assert loop._run_job("test_heavy", fn, heavy=True, timeout_s=900) is True
        mock_heavy.assert_called_once_with("test_heavy", fn, timeout_s=900)

    def test_timeout_propio_del_job_gana_al_global(self, monkeypatch) -> None:
        """La ingesta diaria (45 min solo para PLACSP) no hereda el tope global de 600 s."""
        monkeypatch.setenv("SCHEDULER_JOB_TIMEOUT_SECONDS", "600")
        assert loop._job_timeout_s(7200) == 7200
        assert loop._job_timeout_s(None) == 600

    def test_el_hilo_espera_el_presupuesto_del_job(self) -> None:
        with patch("scheduler.loop.threading.Thread") as thread_cls:
            thread_cls.return_value.is_alive.return_value = False
            loop._run_job("test_presupuesto", lambda: None, timeout_s=1234)
        thread_cls.return_value.join.assert_called_once_with(timeout=1234)

    def test_overlap_skipped(self, monkeypatch) -> None:
        fn = MagicMock()
        hilo_vivo = MagicMock(**{"is_alive.return_value": True})
        monkeypatch.setitem(loop._active_jobs, "test_overlap", hilo_vivo)

        assert loop._run_job("test_overlap", fn) is False
        fn.assert_not_called()


def _job_colgado(pid_file: Path) -> None:
    """Job pesado que se cuelga: deja su pid y duerme más que cualquier timeout."""
    pid_file.write_text(str(os.getpid()))
    time.sleep(30)


def _proceso_vivo(pid: int) -> bool:
    """El pid existe y no es un zombi a la espera de que lo recojan."""
    try:
        os.kill(pid, 0)
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    # Si muere entre el `kill` y la lectura, Linux responde ESRCH y no ENOENT.
    except (FileNotFoundError, ProcessLookupError):
        return False


def test_timeout_de_job_pesado_mata_el_proceso(tmp_path: Path, fallos) -> None:
    """Un job pesado que excede su tope no sigue corriendo en un proceso huérfano.

    ``shutdown(cancel_futures=True)`` solo cancela lo que no ha empezado. Como en
    ``main()``, hay un handler de SIGTERM instalado.
    """
    pid_file = tmp_path / "pid"
    previo = signal.signal(signal.SIGTERM, lambda signum, frame: None)
    try:
        with patch("scheduler.loop.notify"), patch("scheduler.loop.log"):
            ok = loop._run_heavy_job(
                "test_heavy_colgado", functools.partial(_job_colgado, pid_file), timeout_s=3
            )
    finally:
        signal.signal(signal.SIGTERM, previo)
    loop._active_heavy_futures.pop("test_heavy_colgado", None)

    assert ok is False
    pid = int(pid_file.read_text())
    limite = time.monotonic() + 10
    while _proceso_vivo(pid) and time.monotonic() < limite:
        time.sleep(0.02)
    assert not _proceso_vivo(pid)


def test_el_worker_pesado_configura_su_logging() -> None:
    """El worker no hereda el logging de ``main()``, que es quien redacta secretos."""
    with loop._nuevo_pool() as pool:
        assert pool.submit(structlog.is_configured).result(timeout=60) is True


def test_el_worker_pesado_usa_el_formato_y_el_servicio_de_main(monkeypatch) -> None:
    monkeypatch.setenv("LOG_FORMAT", "json")
    with (
        patch("scheduler.loop.configure_logging") as logging_,
        patch("scheduler.loop.configure_sentry") as sentry,
    ):
        loop._preparar_worker()
    logging_.assert_called_once_with(json_logs=True)
    sentry.assert_called_once_with(service="scheduler")


@pytest.mark.parametrize(("n_fallos", "minutos"), [(None, 60), (1, 120), (2, 240), (100, 480)])
def test_backoff_se_duplica_por_fallo_con_techo_de_ocho(
    fallos, n_fallos: int | None, minutos: int
) -> None:
    if n_fallos is not None:
        fallos["test_job"] = n_fallos
    assert loop._backoff_interval("test_job", timedelta(minutes=60)) == timedelta(minutes=minutos)


class TestJobRegistry:
    def test_build_default_registry_returns_all_jobs(self) -> None:
        """La lista exacta: un job que se cae o se repite no se ve de otra forma."""
        assert sorted(j.name for j in build_default_registry()) == [
            "anomaly_checks",
            "daily_atom",
            "digest_daily",
            "dlq_retry",
            "documentos_embeddings",
            "drift_report",
            "event_dispatch",
            "llm_models_canary",
            "llm_tech_labeling",
            "ml_retrain_baja",
            "ml_scoring_baja",
            "recent_bulk",
            "retention_cleanup",
            "watchlist_rules",
            "webhook_reintentos",
        ]

    def test_heavy_jobs_marked_correctly(self) -> None:
        assert {j.name for j in build_default_registry() if j.heavy} == {
            "daily_atom",
            "recent_bulk",
            "retention_cleanup",
            "ml_scoring_baja",
            "ml_retrain_baja",
            "documentos_embeddings",
        }

    def test_all_jobs_have_callable_fn(self) -> None:
        assert [j.name for j in build_default_registry() if not callable(j.fn)] == []

    def test_los_jobs_que_vienen_de_actions_declaran_su_presupuesto(self) -> None:
        """Cada job ``plane="actions"`` lleva el ``timeout-minutes`` de su workflow."""
        sin_presupuesto = [
            j.name
            for j in build_default_registry()
            if j.plane == "actions" and j.timeout_seconds is None
        ]
        assert sin_presupuesto == []


@pytest.mark.parametrize(
    ("variable", "valor", "esperado"),
    [
        ("TEST_INTERVAL_MINUTES", "30", timedelta(minutes=30)),
        ("TEST_INTERVAL_HOURS", "2", timedelta(hours=2)),
        ("TEST_INTERVAL_MINUTES", None, timedelta(minutes=90)),
    ],
)
def test_resolve_interval(
    monkeypatch, variable: str, valor: str | None, esperado: timedelta
) -> None:
    monkeypatch.delenv(variable, raising=False)
    if valor is not None:
        monkeypatch.setenv(variable, valor)
    job = ScheduledJob(
        name="test", fn=lambda: None, interval_env=variable, default_interval_minutes=90
    )
    assert loop._resolve_interval(job) == esperado


def test_main_sale_limpio_al_recibir_la_parada(monkeypatch) -> None:
    monkeypatch.setenv("SCHEDULER_PLANE", "docker")
    with (
        patch("scheduler.loop.configure_logging"),
        patch("scheduler.loop._run_job", return_value=True),
        patch("scheduler.loop._stop_event") as parada,
    ):
        parada.wait.return_value = True
        assert loop.main() == 0
    parada.wait.assert_called_once()
