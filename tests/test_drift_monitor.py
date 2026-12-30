"""Tests para scheduler/drift_monitor.py — clasificación de severidad y ciclo run_once."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from services.ml.thresholds import F1_DROP_CRIT, F1_DROP_WARN, PSI_CRIT, PSI_WARN


@pytest.mark.parametrize(
    ("psi", "f1_drop", "severidad"),
    [
        pytest.param(0.0, 0.0, "ok", id="ok"),
        pytest.param(0.12, 0.0, "warn", id="warn-psi"),
        pytest.param(0.0, 0.05, "warn", id="warn-f1"),
        pytest.param(0.30, 0.0, "crit", id="crit-psi"),
        pytest.param(0.0, 0.15, "crit", id="crit-f1"),
        # El umbral exacto ya cuenta.
        pytest.param(PSI_WARN, 0.0, "warn", id="frontera-warn-psi"),
        pytest.param(0.0, F1_DROP_WARN, "warn", id="frontera-warn-f1"),
        pytest.param(PSI_CRIT, 0.0, "crit", id="frontera-crit-psi"),
        pytest.param(0.0, F1_DROP_CRIT, "crit", id="frontera-crit-f1"),
    ],
)
def test_classify(psi, f1_drop, severidad):
    from scheduler.drift_monitor import _classify

    assert _classify(psi, f1_drop)[0] == severidad


class TestRunOnce:
    @patch("scheduler.drift_monitor.log")
    def test_ok_no_alert(self, mock_log):
        with patch.dict(
            "sys.modules",
            {
                "scheduler.concept_drift": MagicMock(compute_psi=MagicMock(return_value=0.01)),
                "scheduler.drift_report": MagicMock(compute_f1_drop=MagicMock(return_value=0.001)),
            },
        ):
            from scheduler.drift_monitor import run_once

            status = run_once("test_model")
            assert status.severity == "ok"
            assert status.psi == pytest.approx(0.01)

    @pytest.mark.parametrize(("psi", "severidad"), [(0.15, "warn"), (0.30, "crit")])
    @patch("scheduler.drift_monitor.log")
    def test_el_drift_avisa_con_su_severidad(self, mock_log, psi, severidad):
        mock_notify = MagicMock()
        with patch.dict(
            "sys.modules",
            {
                "scheduler.concept_drift": MagicMock(compute_psi=MagicMock(return_value=psi)),
                "scheduler.drift_report": MagicMock(compute_f1_drop=MagicMock(return_value=0.0)),
                "observability.alerts": MagicMock(notify=mock_notify),
            },
        ):
            from scheduler.drift_monitor import run_once

            status = run_once("m")

        assert status.severity == severidad
        mock_notify.assert_called_once()
        assert mock_notify.call_args.kwargs["level"] == severidad

    @patch("scheduler.drift_monitor.log")
    def test_import_error_psi(self, mock_log):
        """When concept_drift import fails, psi defaults to 0."""
        import sys

        # Remove module so import fails inside run_once
        saved_cd = sys.modules.pop("scheduler.concept_drift", None)
        saved_dr = sys.modules.pop("scheduler.drift_report", None)
        try:
            with patch.dict(
                "sys.modules",
                {
                    "scheduler.concept_drift": None,  # force ImportError
                    "scheduler.drift_report": None,
                },
            ):
                # Need to reimport to trigger the lazy imports inside run_once
                from scheduler.drift_monitor import run_once

                # The function catches ImportError internally
                status = run_once()
                assert status.psi == 0.0
                assert status.f1_drop == 0.0
                assert status.severity == "ok"
        finally:
            if saved_cd:
                sys.modules["scheduler.concept_drift"] = saved_cd
            if saved_dr:
                sys.modules["scheduler.drift_report"] = saved_dr

    @patch("scheduler.drift_monitor.log")
    def test_notify_import_error_handled(self, mock_log):
        """When observability.alerts import fails, it logs warning."""
        with patch.dict(
            "sys.modules",
            {
                "scheduler.concept_drift": MagicMock(compute_psi=MagicMock(return_value=0.30)),
                "scheduler.drift_report": MagicMock(compute_f1_drop=MagicMock(return_value=0.0)),
                "observability.alerts": None,  # force ImportError
            },
        ):
            from scheduler.drift_monitor import run_once

            status = run_once()
            assert status.severity == "crit"
            # Should not raise despite alerts import failure


class TestRunDriftChecks:
    """El paso ``drift_checks`` y el job ``drift_report`` comparten entrada:
    el job llamaba solo al informe y el monitor PSI/F1 (el que alerta) no
    corría en ese plano."""

    def test_llama_al_informe_y_despues_al_monitor(self):
        from scheduler import drift_monitor

        orden: list[str] = []
        with (
            patch(
                "scheduler.drift_report.run_drift_report",
                side_effect=lambda: orden.append("informe"),
            ),
            patch.object(drift_monitor, "run_once", side_effect=lambda: orden.append("monitor")),
        ):
            drift_monitor.run_drift_checks()

        assert orden == ["informe", "monitor"]

    def test_el_job_drift_report_del_registro_la_usa(self):
        from scheduler.drift_monitor import run_drift_checks
        from scheduler.jobs import build_default_registry

        job = next(j for j in build_default_registry() if j.name == "drift_report")
        assert job.fn is run_drift_checks
