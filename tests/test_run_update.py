"""``scheduler/run_update.py``: qué tubería lanza cada modo y con qué código sale."""

from __future__ import annotations

from typing import Any
from unittest.mock import ANY, MagicMock, call

import pytest

from observability import AlertLevel
from scheduler import run_update


@pytest.fixture
def lanzadas(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Las cuatro tuberías y ``notify``, sin ejecutar nada; ``mock_calls`` dice cuáles corrieron."""
    lanzadas = MagicMock()
    for nombre in (
        "run_daily_pipeline",
        "run_bulk_pipeline",
        "run_backfill_pipeline",
        "run_post_ingestion_only",
    ):
        getattr(lanzadas, nombre).return_value = {"status": "ok", "steps": {}}
        monkeypatch.setattr(run_update, nombre, getattr(lanzadas, nombre))
    monkeypatch.setattr(run_update, "notify", lanzadas.notify)
    monkeypatch.setattr(run_update, "count_licitaciones", lambda **_: 100)
    return lanzadas


def _main(monkeypatch: pytest.MonkeyPatch, argumentos: str) -> int:
    monkeypatch.setattr("sys.argv", ["run_update", *argumentos.split()])
    return run_update.main()


@pytest.mark.parametrize(
    ("argumentos", "tuberia", "args", "kwargs"),
    [
        # Sin declarar fase, la pasada diaria lleva el cierre.
        pytest.param("--daily", "run_daily_pipeline", (), {"con_cierre": True}, id="diaria"),
        pytest.param(
            "--daily --fase ingesta",
            "run_daily_pipeline",
            (),
            {"con_cierre": False},
            id="solo-ingesta",
        ),
        pytest.param(
            "--daily --fase cierre",
            "run_post_ingestion_only",
            (),
            {"lane": "daily"},
            id="solo-cierre",
        ),
        pytest.param("", "run_bulk_pipeline", (3,), {}, id="reciente"),
        pytest.param(
            "--backfill 2024 1",
            "run_backfill_pipeline",
            (2024, 1),
            {"hasta": None, "solo_cpv": ()},
            id="backfill",
        ),
        pytest.param(
            "--backfill 2025 1 --hasta 2025 2",
            "run_backfill_pipeline",
            (2025, 1),
            {"hasta": (2025, 2), "solo_cpv": ()},
            id="backfill-de-un-tramo",
        ),
        pytest.param(
            "--backfill 2025 1 --solo-cpv 32",
            "run_backfill_pipeline",
            (2025, 1),
            {"hasta": None, "solo_cpv": ("32",)},
            id="backfill-de-una-familia",
        ),
    ],
)
def test_cada_modo_lanza_solo_su_tuberia(
    monkeypatch: pytest.MonkeyPatch,
    lanzadas: MagicMock,
    argumentos: str,
    tuberia: str,
    args: tuple[int, ...],
    kwargs: dict[str, Any],
) -> None:
    assert _main(monkeypatch, argumentos) == 0
    assert lanzadas.mock_calls == [getattr(call, tuberia)(*args, **kwargs)]


@pytest.mark.parametrize(
    ("argumentos", "tuberia"), [("--daily", "run_daily_pipeline"), ("", "run_bulk_pipeline")]
)
def test_si_la_tuberia_revienta_sale_con_1_y_avisa(
    monkeypatch: pytest.MonkeyPatch, lanzadas: MagicMock, argumentos: str, tuberia: str
) -> None:
    getattr(lanzadas, tuberia).side_effect = RuntimeError("boom")

    assert _main(monkeypatch, argumentos) == 1
    lanzadas.notify.assert_called_once_with(AlertLevel.CRITICAL, ANY, body="boom")


def test_el_cierre_sale_con_1_si_un_paso_falla(
    monkeypatch: pytest.MonkeyPatch, lanzadas: MagicMock
) -> None:
    lanzadas.run_post_ingestion_only.return_value = {
        "status": "degraded",
        "steps": {"kpi_precompute": "ok", "aggregates_precompute": "error"},
    }
    assert _main(monkeypatch, "--daily --fase cierre") == 1


@pytest.mark.parametrize("argumentos", ["--solo-cpv 32", "--hasta 2025 2"])
def test_acotar_sin_backfill_es_error_de_uso(
    monkeypatch: pytest.MonkeyPatch, argumentos: str
) -> None:
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, argumentos)
    assert exc.value.code == 2


@pytest.mark.parametrize("modificadas", [["LIC-002", "LIC-003"], []])
def test_el_resumen_diario_avisa_solo_si_hay_modificaciones(
    monkeypatch: pytest.MonkeyPatch, lanzadas: MagicMock, modificadas: list[str]
) -> None:
    lanzadas.run_daily_pipeline.return_value = {
        "ingestion_result": {"status": "ok", "inserted": ["LIC-001"], "modified": modificadas},
    }
    assert _main(monkeypatch, "--daily") == 0
    assert [c.args[0] for c in lanzadas.notify.call_args_list] == [AlertLevel.INFO] * bool(
        modificadas
    )
