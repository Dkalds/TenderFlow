"""``scheduler/drift_monitor.py``: severidad y ciclo ``run_once``."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pytest

from scheduler import drift_monitor
from scheduler.jobs import build_default_registry


@pytest.mark.parametrize(
    ("psi", "f1_drop", "severidad"),
    [
        (0.0, 0.0, "ok"),
        (0.12, 0.0, "warn"),
        (0.0, 0.05, "warn"),
        (0.30, 0.0, "crit"),
        (0.0, 0.15, "crit"),
    ],
)
def test_run_once_clasifica_y_avisa_solo_si_degrada(monkeypatch, psi, f1_drop, severidad):
    notify = MagicMock()
    monkeypatch.setattr("scheduler.concept_drift.compute_psi", lambda: psi)
    monkeypatch.setattr("scheduler.drift_report.compute_f1_drop", lambda _modelo: f1_drop)
    monkeypatch.setattr("observability.alerts.notify", notify)

    status = drift_monitor.run_once("m")

    assert (status.psi, status.f1_drop, status.severity) == (psi, f1_drop, severidad)
    avisos = [llamada.kwargs["level"] for llamada in notify.call_args_list]
    assert avisos == ([] if severidad == "ok" else [severidad])


def test_sin_los_detectores_no_hay_drift(monkeypatch):
    monkeypatch.setitem(sys.modules, "scheduler.concept_drift", None)
    monkeypatch.setitem(sys.modules, "scheduler.drift_report", None)
    status = drift_monitor.run_once()
    assert (status.psi, status.f1_drop, status.severity) == (0.0, 0.0, "ok")


def test_sin_canal_de_alertas_no_lanza(monkeypatch):
    monkeypatch.setattr("scheduler.concept_drift.compute_psi", lambda: 0.30)
    monkeypatch.setattr("scheduler.drift_report.compute_f1_drop", lambda _modelo: 0.0)
    monkeypatch.setitem(sys.modules, "observability.alerts", None)
    assert drift_monitor.run_once().severity == "crit"


def test_run_drift_checks_llama_al_informe_y_despues_al_monitor(monkeypatch):
    """Es también la entrada del job: con solo el informe, el que alerta no correría."""
    orden: list[str] = []
    monkeypatch.setattr("scheduler.drift_report.run_drift_report", lambda: orden.append("informe"))
    monkeypatch.setattr(drift_monitor, "run_once", lambda: orden.append("monitor"))
    drift_monitor.run_drift_checks()
    assert orden == ["informe", "monitor"]

    job = next(j for j in build_default_registry() if j.name == "drift_report")
    assert job.fn is drift_monitor.run_drift_checks
