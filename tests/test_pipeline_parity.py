"""El cierre de la pasada recorre los pasos canónicos en su orden (ADR-012).

Que ``run_update``, ``daily_atom`` y ``recent_bulk`` lancen esta misma tubería lo prueban
``test_run_update.py``, ``test_daily_atom.py`` y ``test_recent_bulk.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, call, patch

import pytest

from scheduler import run_update
from scheduler.pipeline_cierre import _run_post_ingestion_steps
from scheduler.pipeline_pasos import _LANE_AWARE_STEPS, CANONICAL_STEPS, LANE_BULK, LANE_DAILY
from scheduler.pipeline_pasos_impl import _run_dlq_retry


@pytest.fixture
def pasos() -> Iterator[MagicMock]:
    """Los pasos canónicos doblados bajo un mismo padre, que apunta en qué orden corren."""
    padre = MagicMock()
    dobles = {f"_run_{paso}": getattr(padre, paso) for paso in CANONICAL_STEPS}
    with patch.multiple("scheduler.pipeline_pasos_impl", **dobles):
        yield padre


def test_los_pasos_corren_en_orden_y_solo_dlq_retry_recibe_el_carril(pasos: MagicMock) -> None:
    results = _run_post_ingestion_steps(lane=LANE_DAILY)

    assert pasos.method_calls == [
        getattr(call, paso)(**({"lane": LANE_DAILY} if paso == "dlq_retry" else {}))
        for paso in CANONICAL_STEPS
    ]
    assert results == dict.fromkeys(CANONICAL_STEPS, "ok")


def test_post_ingestion_step_failure_continues(pasos: MagicMock) -> None:
    # De ``ml_scoring`` no depende ningún otro paso (``STEP_DEPS``).
    pasos.ml_scoring.side_effect = RuntimeError("boom")
    with patch("scheduler.pipeline_cierre._notify_step_failure"):
        results = _run_post_ingestion_steps()

    assert results == dict.fromkeys(CANONICAL_STEPS, "ok") | {"ml_scoring": "error"}


@pytest.mark.parametrize(
    ("kwargs", "include_bulk"),
    [
        ({"lane": LANE_DAILY}, False),
        ({"lane": LANE_BULK}, True),
        # Quien no declare carril no pierde trabajo en silencio.
        ({}, True),
    ],
    ids=["diario", "bulk", "sin_declarar"],
)
def test_solo_el_carril_diario_deja_fuera_los_meses_bulk_de_la_dlq(
    kwargs: dict[str, str], include_bulk: bool
) -> None:
    """Reintentar una entrada ``bulk_YYYYMM`` reprocesa el mes entero: en el carril
    diario se comía su timeout y el job se cancelaba a mitad del cierre."""
    with patch("scheduler.dlq_retry.retry_failed_extractions") as retry:
        _run_dlq_retry(**kwargs)
    retry.assert_called_once_with(include_bulk=include_bulk)


def test_un_paso_que_recibe_el_carril_es_canonico() -> None:
    assert set(CANONICAL_STEPS) >= _LANE_AWARE_STEPS


def test_run_update_pasa_los_meses_pedidos_a_la_tuberia_bulk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bulk = MagicMock(return_value={"status": "ok", "steps": {}})
    monkeypatch.setattr(run_update, "run_bulk_pipeline", bulk)
    monkeypatch.setattr(run_update, "count_licitaciones", lambda **_: 0)
    monkeypatch.setattr("sys.argv", ["run_update", "--months", "6"])

    assert run_update.main() == 0
    bulk.assert_called_once_with(6)
