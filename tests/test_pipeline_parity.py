"""Tests de la pipeline canónica (ADR-012).

Verifica que ``run_update --months`` pasa por ella, que el cierre ejecuta todos
sus pasos en orden y que el carril solo llega a los pasos que lo aceptan. Los
otros puntos de entrada (``run_update --daily``, ``daily_atom`` y
``recent_bulk``) lo comprueban en su propio fichero.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def _pasos_falsos() -> dict[str, MagicMock]:
    """``{_run_<paso>: mock}`` de cada paso canónico: uno nuevo entra solo."""
    from scheduler.pipeline_runs import CANONICAL_STEPS

    return {f"_run_{nombre}": MagicMock() for nombre in CANONICAL_STEPS}


class TestBulkPipelineParity:
    """run_update --months invoca la secuencia canónica."""

    def test_run_update_bulk_delegates_to_canonical(self) -> None:
        """run_update --months calls run_bulk_pipeline from pipeline_runs."""
        with (
            patch("scheduler.run_update.run_bulk_pipeline") as mock_pipeline,
            patch("scheduler.run_update.count_licitaciones", return_value=0),
        ):
            mock_pipeline.return_value = {
                "status": "ok",
                "ingestion_results": [{"status": "ok", "nuevas": 5, "actualizadas": 2}],
                "steps": {},
            }
            from scheduler.run_update import main

            # 5 y no 3, que es el valor por defecto de ``--months``.
            with patch("sys.argv", ["run_update", "--months", "5"]):
                result = main()

            mock_pipeline.assert_called_once_with(5)
            assert result == 0


class TestCanonicalPipelineSteps:
    """La pipeline canónica ejecuta todos los pasos en el orden correcto."""

    def test_post_ingestion_steps_order(self) -> None:
        """_run_post_ingestion_steps calls all steps in the canonical order."""
        from scheduler.pipeline_cierre import _run_post_ingestion_steps
        from scheduler.pipeline_runs import CANONICAL_STEPS

        pasos = _pasos_falsos()
        called: list[str] = []
        for nombre, paso in pasos.items():
            paso.side_effect = lambda *_, _n=nombre.removeprefix("_run_"), **__: called.append(_n)

        with patch.multiple("scheduler.pipeline_pasos_impl", **pasos):
            results = _run_post_ingestion_steps()

        assert called == CANONICAL_STEPS
        assert results == dict.fromkeys(CANONICAL_STEPS, "ok")

    def test_post_ingestion_step_failure_continues(self) -> None:
        """A failing step is recorded as 'error' but does not stop other steps."""
        from scheduler.pipeline_cierre import _run_post_ingestion_steps
        from scheduler.pipeline_runs import CANONICAL_STEPS

        # De ``ml_scoring`` no depende ningún otro paso (``STEP_DEPS``).
        pasos = _pasos_falsos()
        pasos["_run_ml_scoring"].side_effect = RuntimeError("boom")
        with (
            patch.multiple("scheduler.pipeline_pasos_impl", **pasos),
            patch("scheduler.pipeline_cierre._notify_step_failure"),
        ):
            results = _run_post_ingestion_steps()

        assert results == dict.fromkeys(CANONICAL_STEPS, "ok") | {"ml_scoring": "error"}


class TestLaneAwareSteps:
    """El carril diario y el bulk no hacen el mismo trabajo en cada paso.

    Reintentar una entrada DLQ ``bulk_YYYYMM`` es reprocesar el mes entero.
    Hacerlo dentro del carril diario se comía su timeout y GitHub cancelaba el
    job a mitad de la cadena post-ingesta (runs de 2026-08-01/03).
    """

    def test_daily_lane_skips_bulk_months_in_dlq(self) -> None:
        from scheduler.pipeline_pasos_impl import _run_dlq_retry
        from scheduler.pipeline_runs import LANE_DAILY

        with patch("scheduler.dlq_retry.retry_failed_extractions") as retry:
            _run_dlq_retry(lane=LANE_DAILY)

        retry.assert_called_once_with(include_bulk=False)

    def test_bulk_lane_retries_bulk_months(self) -> None:
        from scheduler.pipeline_pasos_impl import _run_dlq_retry
        from scheduler.pipeline_runs import LANE_BULK

        with patch("scheduler.dlq_retry.retry_failed_extractions") as retry:
            _run_dlq_retry(lane=LANE_BULK)

        retry.assert_called_once_with(include_bulk=True)

    def test_default_lane_is_the_permissive_one(self) -> None:
        """Un caller que no declare carril no pierde trabajo en silencio."""
        from scheduler.pipeline_pasos_impl import _run_dlq_retry

        with patch("scheduler.dlq_retry.retry_failed_extractions") as retry:
            _run_dlq_retry()

        retry.assert_called_once_with(include_bulk=True)

    def test_post_ingestion_forwards_lane_only_to_lane_aware_steps(self) -> None:
        """``lane`` llega a dlq_retry y a nadie más: el resto no lo acepta."""
        from scheduler.pipeline_cierre import _run_post_ingestion_steps
        from scheduler.pipeline_runs import LANE_DAILY

        pasos = _pasos_falsos()
        with patch.multiple("scheduler.pipeline_pasos_impl", **pasos):
            _run_post_ingestion_steps(lane=LANE_DAILY)

        pasos.pop("_run_dlq_retry").assert_called_once_with(lane=LANE_DAILY)
        for paso in pasos.values():
            paso.assert_called_once_with()

    def test_lane_aware_steps_all_have_an_implementation(self) -> None:
        """Si un paso sale de CANONICAL_STEPS, no puede quedar en la frozenset."""
        from scheduler.pipeline_pasos import _LANE_AWARE_STEPS, CANONICAL_STEPS

        assert set(CANONICAL_STEPS) >= _LANE_AWARE_STEPS
