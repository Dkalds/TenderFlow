"""El job ``recent_bulk`` y el carril bulk que lanza (ADR-012)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from scheduler import run_update
from scheduler.jobs import recent_bulk
from scheduler.pipeline_runs import run_bulk_pipeline


def _mes(*, fetch_failed: bool = False, nuevas: int = 0) -> SimpleNamespace:
    """Un ``ConnectorRunResult``: ``fetch_failed`` es lo único que decide el estado del mes."""
    return SimpleNamespace(
        source_id="placsp",
        fetch_failed=fetch_failed,
        fetched=0,
        parsed=0,
        nuevas=nuevas,
        actualizadas=0,
        adjudicaciones=0,
        errores=0,
    )


@pytest.fixture
def carril() -> Iterator[SimpleNamespace]:
    """El carril bulk sobre mayo y junio, sin red ni BD."""
    modulo = "scheduler.pipeline_carriles."
    with (
        patch(modulo + "meses_a_procesar", return_value=[(2026, 5), (2026, 6)]),
        patch("observability.bind_run_context", return_value="run-test"),
        patch("services.extraction_runs.record_run", return_value=nullcontext(MagicMock())),
        patch("scraper.pipeline._summarize"),
        patch("scraper.connectors.base.run_connector") as conector,
        patch(modulo + "_run_post_ingestion_steps", return_value={"dlq_retry": "ok"}) as pasos,
        patch(modulo + "_notify_degraded") as aviso,
    ):
        yield SimpleNamespace(conector=conector, pasos=pasos, aviso=aviso)


@pytest.mark.parametrize(("entorno", "meses"), [(None, 3), ("5", 5)])
def test_el_job_lanza_el_carril_bulk_con_sus_meses(
    monkeypatch: pytest.MonkeyPatch, entorno: str | None, meses: int
) -> None:
    monkeypatch.delenv("SCHEDULER_BULK_MONTHS", raising=False)
    if entorno:
        monkeypatch.setenv("SCHEDULER_BULK_MONTHS", entorno)
    ok = {"status": "ok"}
    with patch(
        "scheduler.pipeline_carriles._run_bulk_pipeline_connector", return_value=ok
    ) as bucle:
        recent_bulk.run()
    bucle.assert_called_once_with(meses)


def test_un_mes_fallido_no_aborta_el_cierre_y_queda_degradado(carril: SimpleNamespace) -> None:
    carril.conector.side_effect = [_mes(nuevas=3), _mes(fetch_failed=True)]

    out = run_bulk_pipeline(months=2)

    carril.pasos.assert_called_once()  # dlq_retry etc. sí corren
    carril.aviso.assert_called_once()
    assert out["status"] == "degraded"
    assert [(r["year"], r["month"]) for r in out["failed_months"]] == [(2026, 6)]


def test_si_fallan_todos_los_meses_el_error_llega_a_quien_llama_al_job(
    carril: SimpleNamespace,
) -> None:
    carril.conector.return_value = _mes(fetch_failed=True)

    with pytest.raises(RuntimeError, match=r"bulk refresh.* all 2 month"):
        recent_bulk.run()

    carril.pasos.assert_not_called()  # no hay nada que post-procesar


def test_run_update_devuelve_1_y_no_da_error_fatal_si_el_bulk_queda_degradado() -> None:
    resultado = {
        "status": "degraded",
        "ingestion_results": [{"status": "ok", "nuevas": 1, "actualizadas": 0}],
        "failed_months": [{"year": 2026, "month": 6, "status": "error_descarga"}],
        "steps": {"dlq_retry": "ok"},
    }
    with (
        patch("scheduler.run_update.run_bulk_pipeline", return_value=resultado),
        patch("scheduler.run_update.count_licitaciones", return_value=200),
        patch("scheduler.run_update.notify") as notify,
        patch("sys.argv", ["run_update"]),
    ):
        assert run_update.main() == 1
    notify.assert_not_called()
