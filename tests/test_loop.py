"""Tests para scheduler/loop.py y scheduler/jobs/ — funciones internas del scheduler."""

from __future__ import annotations

import functools
import os
import signal
import time
from pathlib import Path
from unittest.mock import MagicMock, patch


def _job_colgado(pid_file: Path) -> None:
    """Job pesado que se cuelga: deja su pid y duerme más que cualquier timeout."""
    pid_file.write_text(str(os.getpid()))
    time.sleep(30)


def _logging_configurado() -> bool:
    from observability import logging as obs_logging

    return obs_logging._configured


def _proceso_vivo(pid: int) -> bool:
    """El pid existe y no es un zombi a la espera de que lo recojan."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    # Si el proceso muere entre el `kill` y la lectura, Linux responde ESRCH al
    # leer `/proc/<pid>/stat` (CI, 2026-12-01), no ENOENT.
    except (FileNotFoundError, ProcessLookupError):
        return False


class TestEnvInt:
    def test_returns_default_when_not_set(self):
        from scheduler.loop import _env_int

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEST_VAR_XYZ", None)
            assert _env_int("TEST_VAR_XYZ", 42) == 42

    def test_returns_env_value(self):
        from scheduler.loop import _env_int

        with patch.dict(os.environ, {"TEST_VAR_XYZ": "10"}):
            assert _env_int("TEST_VAR_XYZ", 42) == 10

    def test_invalid_value_returns_default(self):
        from scheduler.loop import _env_int

        with patch.dict(os.environ, {"TEST_VAR_XYZ": "not_a_number"}):
            assert _env_int("TEST_VAR_XYZ", 42) == 42

    def test_enforces_min_value(self):
        from scheduler.loop import _env_int

        with patch.dict(os.environ, {"TEST_VAR_XYZ": "0"}):
            assert _env_int("TEST_VAR_XYZ", 5, min_value=1) == 1

    def test_negative_clamped_to_min(self):
        from scheduler.loop import _env_int

        with patch.dict(os.environ, {"TEST_VAR_XYZ": "-5"}):
            assert _env_int("TEST_VAR_XYZ", 10, min_value=1) == 1

    def test_default(self) -> None:
        from scheduler.loop import _env_int

        assert _env_int("NONEXISTENT_VAR_12345", 99) == 99

    def test_from_env(self) -> None:
        from scheduler.loop import _env_int

        with patch.dict("os.environ", {"TEST_INT_VAR": "42"}):
            assert _env_int("TEST_INT_VAR", 10) == 42

    def test_invalid_value(self) -> None:
        from scheduler.loop import _env_int

        with patch.dict("os.environ", {"TEST_INT_VAR": "abc"}):
            assert _env_int("TEST_INT_VAR", 10) == 10

    def test_min_value(self) -> None:
        from scheduler.loop import _env_int

        with patch.dict("os.environ", {"TEST_INT_VAR": "0"}):
            assert _env_int("TEST_INT_VAR", 10, min_value=5) == 5


class TestRunJob:
    def test_calls_function_and_logs(self):
        from scheduler.loop import _run_job

        fn = MagicMock(return_value={"status": "ok"})
        with patch("scheduler.loop.log") as mock_log:
            _run_job("test_job", fn)
        fn.assert_called_once()
        mock_log.info.assert_called_once()

    def test_exception_is_caught_and_notified(self):
        from scheduler.loop import _run_job

        fn = MagicMock(side_effect=RuntimeError("boom"))
        with patch("scheduler.loop.log") as mock_log, patch("scheduler.loop.notify") as mock_notify:
            _run_job("test_job", fn)  # should not raise
        mock_notify.assert_called_once()
        mock_log.error.assert_called_once()
        assert mock_log.error.call_args.kwargs["exc_info"][1].args == ("boom",)

    def test_heavy_flag_delegates_to_run_heavy_job(self):
        from scheduler.loop import _run_job

        fn = MagicMock()
        with (
            patch("scheduler.loop._run_heavy_job", return_value=True) as mock_heavy,
            patch("scheduler.loop.log"),
        ):
            result = _run_job("test_heavy", fn, heavy=True, timeout_s=900)
        mock_heavy.assert_called_once_with("test_heavy", fn, timeout_s=900)
        assert result is True

    def test_timeout_propio_del_job_gana_al_global(self):
        """Un job con presupuesto propio no hereda el tope global de 600 s.

        Con el global, la ingesta diaria (45 min solo para PLACSP en
        scrape-daily.yml) se daba por colgada en cada pasada.
        """
        from scheduler.loop import _job_timeout_s

        with patch.dict(os.environ, {"SCHEDULER_JOB_TIMEOUT_SECONDS": "600"}):
            assert _job_timeout_s(7200) == 7200
            assert _job_timeout_s(None) == 600

    def test_el_hilo_espera_el_presupuesto_del_job(self):
        from scheduler.loop import _run_job

        with (
            patch("scheduler.loop.threading.Thread") as thread_cls,
            patch("scheduler.loop.log"),
        ):
            thread_cls.return_value.is_alive.return_value = False
            _run_job("test_presupuesto", lambda: None, timeout_s=1234)
        thread_cls.return_value.join.assert_called_once_with(timeout=1234)

    def test_los_jobs_que_vienen_de_actions_declaran_su_presupuesto(self):
        """Cada job ``plane="actions"`` lleva el ``timeout-minutes`` de su workflow."""
        from scheduler.jobs import build_default_registry

        sin_presupuesto = [
            job.name
            for job in build_default_registry()
            if job.plane == "actions" and job.timeout_seconds is None
        ]
        assert sin_presupuesto == []

    @patch("observability.runtime_metrics.scheduler_job_duration_seconds")
    @patch("observability.runtime_metrics.scheduler_job_total")
    def test_success_records_metrics(self, mock_total: MagicMock, mock_dur: MagicMock) -> None:
        from scheduler.loop import _consecutive_failures, _run_job

        _consecutive_failures.pop("test_light", None)
        result = _run_job("test_light", lambda: "ok")
        assert result is True

    @patch("observability.runtime_metrics.scheduler_job_duration_seconds")
    @patch("observability.runtime_metrics.scheduler_job_total")
    @patch("scheduler.loop.notify")
    def test_failure_records_metrics(
        self, mock_notify: MagicMock, mock_dur: MagicMock, mock_total: MagicMock
    ) -> None:
        from scheduler.loop import _consecutive_failures, _run_job

        def _fail():
            raise RuntimeError("boom")

        result = _run_job("test_fail_job", _fail)
        assert result is False
        assert _consecutive_failures.get("test_fail_job", 0) >= 1
        _consecutive_failures.pop("test_fail_job", None)

    def test_overlap_skipped(self) -> None:
        from scheduler.loop import _active_jobs, _run_job

        fake_thread = MagicMock()
        fake_thread.is_alive.return_value = True
        _active_jobs["test_overlap"] = fake_thread

        result = _run_job("test_overlap", lambda: None)
        assert result is False
        del _active_jobs["test_overlap"]

    def test_timeout_de_job_pesado_mata_el_proceso(self, tmp_path: Path) -> None:
        """Un job pesado que excede su tope no sigue corriendo en un proceso huérfano.

        ``shutdown(cancel_futures=True)`` solo cancela lo que no ha empezado: el
        worker colgado seguía vivo (con su conexión a la BD) mientras el pool
        nuevo arrancaba otro. Como en ``main()``, hay un handler de SIGTERM
        instalado.
        """
        from scheduler import loop

        pid_file = tmp_path / "pid"
        previo = signal.signal(signal.SIGTERM, lambda signum, frame: None)
        try:
            with patch("scheduler.loop.notify"), patch("scheduler.loop.log"):
                ok = loop._run_heavy_job(
                    "test_heavy_colgado", functools.partial(_job_colgado, pid_file), timeout_s=1
                )
        finally:
            signal.signal(signal.SIGTERM, previo)
        loop._consecutive_failures.pop("test_heavy_colgado", None)
        loop._active_heavy_futures.pop("test_heavy_colgado", None)

        assert ok is False
        pid = int(pid_file.read_text())
        limite = time.monotonic() + 10
        while _proceso_vivo(pid) and time.monotonic() < limite:
            time.sleep(0.02)
        assert not _proceso_vivo(pid)

    def test_el_worker_pesado_configura_su_logging(self) -> None:
        """El worker no hereda el logging de ``main()``, que es quien redacta secretos."""
        from scheduler import loop

        with loop._nuevo_pool() as pool:
            assert pool.submit(_logging_configurado).result(timeout=60) is True

    def test_el_worker_pesado_usa_el_formato_y_el_servicio_de_main(self) -> None:
        from scheduler import loop

        with (
            patch.dict(os.environ, {"LOG_FORMAT": "json"}),
            patch("scheduler.loop.configure_logging") as logging_,
            patch("scheduler.loop.configure_sentry") as sentry,
        ):
            loop._preparar_worker()
        logging_.assert_called_once_with(json_logs=True)
        sentry.assert_called_once_with(service="scheduler")


class TestBackoff:
    def test_no_failures_returns_base(self):
        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures.pop("test_job", None)
        from datetime import timedelta

        base = timedelta(minutes=60)
        assert _backoff_interval("test_job", base) == base

    def test_one_failure_doubles(self):
        from datetime import timedelta

        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures["test_backoff"] = 1
        base = timedelta(minutes=60)
        with patch("scheduler.loop.log"):
            result = _backoff_interval("test_backoff", base)
        assert result == timedelta(minutes=120)
        _consecutive_failures.pop("test_backoff", None)

    def test_max_backoff_capped(self):
        from datetime import timedelta

        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures["test_cap"] = 100
        base = timedelta(minutes=60)
        with patch("scheduler.loop.log"):
            result = _backoff_interval("test_cap", base)
        # MAX_BACKOFF_MULTIPLIER = 8
        assert result == timedelta(minutes=480)
        _consecutive_failures.pop("test_cap", None)

    def test_no_failures(self) -> None:
        from datetime import timedelta

        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures.pop("test_job", None)
        result = _backoff_interval("test_job", timedelta(minutes=10))
        assert result == timedelta(minutes=10)

    def test_with_failures(self) -> None:
        from datetime import timedelta

        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures["test_job_bo"] = 2
        result = _backoff_interval("test_job_bo", timedelta(minutes=10))
        assert result == timedelta(minutes=40)
        _consecutive_failures.pop("test_job_bo", None)

    def test_max_backoff(self) -> None:
        from datetime import timedelta

        from scheduler.loop import _backoff_interval, _consecutive_failures

        _consecutive_failures["test_job_max"] = 100
        result = _backoff_interval("test_job_max", timedelta(minutes=10))
        assert result == timedelta(minutes=80)
        _consecutive_failures.pop("test_job_max", None)


class TestJobRegistry:
    def test_build_default_registry_returns_all_jobs(self):
        from scheduler.jobs import build_default_registry

        registry = build_default_registry()
        names = [j.name for j in registry]
        assert "daily_atom" in names
        assert "recent_bulk" in names
        assert "retention_cleanup" in names
        assert "faiss_rebuild" not in names
        assert "dlq_retry" in names
        assert "digest_daily" in names
        assert "anomaly_checks" in names
        assert "drift_report" in names
        # wal_checkpoint se eliminó: `PRAGMA wal_checkpoint` es SQLite-only y
        # el backend de producción es Postgres (ADR-016).
        assert "wal_checkpoint" not in names
        assert "ml_scoring_baja" in names
        assert "ml_retrain_baja" in names
        assert "documentos_embeddings" in names
        assert "watchlist_rules" in names
        assert "llm_tech_labeling" in names
        assert "llm_models_canary" in names
        # 13 -> 14 con `webhook_reintentos` (C2.4): hasta entonces
        # `trigger_event` no dejaba nada `pending` y ningún job leía la cola,
        # así que un endpoint caído perdía la entrega en el primer fallo.
        assert "webhook_reintentos" in names
        # 14 -> 15 con `event_dispatch` (ADR-027): el despachador del outbox
        # solo vivía como paso del cierre y el plano APScheduler no lo corría.
        assert "event_dispatch" in names
        assert len(registry) == 15

    def test_heavy_jobs_marked_correctly(self):
        from scheduler.jobs import build_default_registry

        registry = build_default_registry()
        heavy_names = {j.name for j in registry if j.heavy}
        assert heavy_names == {
            "daily_atom",
            "recent_bulk",
            "retention_cleanup",
            "ml_scoring_baja",
            "ml_retrain_baja",
            "documentos_embeddings",
        }

    def test_all_jobs_have_callable_fn(self):
        from scheduler.jobs import build_default_registry

        for job in build_default_registry():
            assert callable(job.fn), f"{job.name}.fn is not callable"

    def test_all_jobs_have_unique_names(self):
        from scheduler.jobs import build_default_registry

        registry = build_default_registry()
        names = [j.name for j in registry]
        assert len(names) == len(set(names)), "Duplicate job names found"

    def test_scheduled_job_dataclass(self):
        from scheduler.jobs._base import ScheduledJob

        job = ScheduledJob(
            name="test",
            fn=lambda: None,
            interval_env="TEST_INTERVAL",
            default_interval_minutes=60,
            initial_offset_minutes=5,
            heavy=True,
        )
        assert job.name == "test"
        assert job.heavy is True
        assert job.initial_offset_minutes == 5


class TestResolveInterval:
    def test_minutes_env_var(self):
        from scheduler.jobs._base import ScheduledJob
        from scheduler.loop import _resolve_interval

        job = ScheduledJob(
            name="test",
            fn=lambda: None,
            interval_env="TEST_INTERVAL_MINUTES",
            default_interval_minutes=120,
        )
        with patch.dict(os.environ, {"TEST_INTERVAL_MINUTES": "30"}):
            from datetime import timedelta

            assert _resolve_interval(job) == timedelta(minutes=30)

    def test_hours_env_var(self):
        from scheduler.jobs._base import ScheduledJob
        from scheduler.loop import _resolve_interval

        job = ScheduledJob(
            name="test",
            fn=lambda: None,
            interval_env="TEST_INTERVAL_HOURS",
            default_interval_minutes=360,
        )
        with patch.dict(os.environ, {"TEST_INTERVAL_HOURS": "2"}):
            from datetime import timedelta

            assert _resolve_interval(job) == timedelta(hours=2)

    def test_default_when_env_missing(self):
        from scheduler.jobs._base import ScheduledJob
        from scheduler.loop import _resolve_interval

        job = ScheduledJob(
            name="test",
            fn=lambda: None,
            interval_env="NONEXISTENT_ENV_VAR_MINUTES",
            default_interval_minutes=90,
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NONEXISTENT_ENV_VAR_MINUTES", None)
            from datetime import timedelta

            assert _resolve_interval(job) == timedelta(minutes=90)


class TestMain:
    def test_main_runs_one_iteration_then_stops(self):
        """main() ejecuta al menos una iteración antes de ser interrumpido."""
        from scheduler.loop import _stop_event, main

        call_count = {"n": 0}

        original_wait = _stop_event.wait

        def fake_wait(timeout=None):
            call_count["n"] += 1
            return True  # simula señal de parada → salida limpia del bucle

        with (
            patch.dict(os.environ, {"SCHEDULER_PLANE": "docker"}),
            patch("scheduler.loop.configure_logging"),
            patch("scheduler.loop._run_job"),
            patch("scheduler.loop.log"),
        ):
            _stop_event.wait = fake_wait
            try:
                result = main()
            finally:
                _stop_event.wait = original_wait
                _stop_event.clear()

        assert call_count["n"] >= 1
        assert result == 0

    @patch("scheduler.loop._stop_event")
    @patch("scheduler.loop.configure_logging")
    def test_immediate_stop(self, mock_log_cfg: MagicMock, mock_stop: MagicMock) -> None:
        from scheduler.loop import main

        mock_stop.wait.return_value = True

        with (
            patch.dict(os.environ, {"SCHEDULER_PLANE": "docker"}),
            patch("scheduler.loop._run_job", return_value=True),
        ):
            result = main()

        assert result == 0
