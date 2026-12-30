"""Bucle por meses del carril bulk/backfill sobre conectores, sin BD.

Se intercepta ``run_connector`` y se afirma sobre los meses con los que se
construyeron los conectores.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from typing import Any
from unittest.mock import ANY, MagicMock, patch

import pytest

from scheduler.dlq_retry import dispatch_retry
from scheduler.pipeline_carriles import _run_bulk_pipeline_connector
from scheduler.pipeline_runs import meses_a_procesar, run_backfill_pipeline, run_bulk_pipeline

_SEP_2026 = date(2026, 9, 15)
_FEB_2026 = date(2026, 2, 3)


@pytest.mark.parametrize(
    ("args", "kwargs", "meses"),
    [
        # Bulk, descendente: si el job se corta, lo que entró es lo reciente.
        pytest.param((3,), {"hoy": _SEP_2026}, [(2026, 9), (2026, 8), (2026, 7)], id="bulk"),
        pytest.param(
            (4,),
            {"hoy": _FEB_2026},
            [(2026, 2), (2026, 1), (2025, 12), (2025, 11)],
            id="bulk-cruza-el-fin-de-ano",
        ),
        # Backfill, ascendente: el ZIP mensual no trae ``<updated>`` por entry, así que
        # entre dos apariciones de un expediente gana el mes escrito en último lugar.
        pytest.param(
            (),
            {"desde": (2026, 7), "hoy": _SEP_2026},
            [(2026, 7), (2026, 8), (2026, 9)],
            id="backfill",
        ),
        pytest.param(
            (),
            {"desde": (2025, 11), "hoy": _FEB_2026},
            [(2025, 11), (2025, 12), (2026, 1), (2026, 2)],
            id="backfill-cruza-el-fin-de-ano",
        ),
        pytest.param(
            (), {"desde": (2026, 9), "hoy": _SEP_2026}, [(2026, 9)], id="backfill-del-mes-en-curso"
        ),
        pytest.param((), {"desde": (2027, 1), "hoy": _SEP_2026}, [], id="backfill-futuro"),
        pytest.param(
            (),
            {"desde": (2025, 1), "hasta": (2025, 3), "hoy": _SEP_2026},
            [(2025, 1), (2025, 2), (2025, 3)],
            id="tramo",
        ),
        pytest.param(
            (),
            {"desde": (2025, 6), "hasta": (2025, 6), "hoy": _SEP_2026},
            [(2025, 6)],
            id="tramo-de-un-mes",
        ),
        pytest.param(
            (),
            {"desde": (2026, 8), "hasta": (2027, 3), "hoy": _SEP_2026},
            [(2026, 8), (2026, 9)],
            id="tramo-acotado-a-hoy",
        ),
    ],
)
def test_meses_a_procesar(
    args: tuple[int, ...], kwargs: dict[str, Any], meses: list[tuple[int, int]]
) -> None:
    assert meses_a_procesar(*args, **kwargs) == meses


@pytest.mark.parametrize(
    ("args", "kwargs", "motivo"),
    [
        ((0,), {}, "months must be >= 1"),
        ((), {"desde": (2026, 13)}, "start_month must be 1-12"),
        ((), {"desde": (2026, 0)}, "start_month must be 1-12"),
        ((), {"desde": (1999, 5)}, "start_year must be >= 2000"),
        ((), {"desde": (2025, 5), "hasta": (2025, 4)}, None),
        ((), {"desde": (2025, 5), "hasta": (2024, 12)}, None),
        ((), {"desde": (2025, 5), "hasta": (2025, 13)}, None),
        ((3,), {"hasta": (2026, 1)}, None),
    ],
)
def test_un_rango_invalido_falla(
    args: tuple[int, ...], kwargs: dict[str, Any], motivo: str | None
) -> None:
    with pytest.raises(ValueError, match=motivo):
        meses_a_procesar(*args, **kwargs, hoy=_SEP_2026)


def _resultado_falso(source_id: str, *, fetch_failed: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        source_id=source_id,
        fetch_failed=fetch_failed,
        fetched=0,
        parsed=0,
        nuevas=0,
        actualizadas=0,
        adjudicaciones=0,
        errores=0,
    )


def _correr_bucle(*, roto: str = "", **kwargs: Any) -> tuple[list[str], list[dict[str, Any]]]:
    """Corre el bucle: los source_id en orden y los resultados finales.

    ``bulk_YYYYMM`` es el ``source_id`` con el que se escriben ``extracciones`` y la DLQ.
    """
    vistos: list[str] = []

    def _run_connector(connector: Any, **_: object) -> SimpleNamespace:
        vistos.append(connector.source_id)
        if connector.source_id == roto:
            raise RuntimeError("ZIP corrupto")
        return _resultado_falso(connector.source_id)

    with (
        patch("scraper.connectors.base.run_connector", side_effect=_run_connector),
        patch("observability.bind_run_context", return_value="run-test"),
        patch("services.extraction_runs.record_run", return_value=nullcontext(MagicMock())),
        patch("scraper.pipeline._summarize"),
        patch(
            "scheduler.pipeline_carriles._finalize_ingestion", return_value={"status": "ok"}
        ) as finalizar,
    ):
        _run_bulk_pipeline_connector(**kwargs)
    return vistos, finalizar.call_args.args[0]


def test_el_bucle_de_backfill_construye_un_conector_por_mes() -> None:
    vistos, _ = _correr_bucle(desde=(2025, 12), hasta=(2026, 2))
    assert vistos == ["bulk_202512", "bulk_202601", "bulk_202602"]


def test_un_mes_que_revienta_no_aborta_los_siguientes() -> None:
    # Con ``months`` los meses cuentan desde hoy: se fijan.
    with patch(
        "scheduler.pipeline_carriles.meses_a_procesar",
        return_value=[(2026, 9), (2026, 8), (2026, 7)],
    ) as meses:
        vistos, resultados = _correr_bucle(roto="bulk_202608", months=3)

    meses.assert_called_once_with(3, desde=None, hasta=None)
    assert vistos == ["bulk_202609", "bulk_202608", "bulk_202607"]
    estados = {(r["year"], r["month"]): r["status"] for r in resultados}
    assert estados == {(2026, 9): "ok", (2026, 8): "error", (2026, 7): "ok"}


@pytest.mark.parametrize(
    ("lanzar", "args", "kwargs"),
    [
        pytest.param(lambda: run_bulk_pipeline(5), (5,), {}, id="bulk"),
        pytest.param(
            lambda: run_backfill_pipeline(2024, 3),
            (),
            {"desde": (2024, 3), "hasta": None, "solo_cpv": (), "label": ANY},
            id="backfill",
        ),
        pytest.param(
            lambda: run_backfill_pipeline(2025, 1, hasta=(2025, 2)),
            (),
            {"desde": (2025, 1), "hasta": (2025, 2), "solo_cpv": (), "label": ANY},
            id="tramo",
        ),
    ],
)
def test_los_dos_carriles_delegan_en_el_bucle_por_conectores(
    lanzar: Callable[[], Any], args: tuple[int, ...], kwargs: dict[str, Any]
) -> None:
    with patch("scheduler.pipeline_carriles._run_bulk_pipeline_connector") as bucle:
        lanzar()

    bucle.assert_called_once_with(*args, **kwargs)


@pytest.mark.parametrize("fetch_failed", [False, True])
def test_la_dlq_reprocesa_el_mes_por_el_conector(fetch_failed: bool) -> None:
    resultado = _resultado_falso("bulk_202601", fetch_failed=fetch_failed)
    with (
        patch("scraper.connectors.placsp.PlacspBulkConnector") as conector,
        patch("scraper.connectors.base.run_connector", return_value=resultado) as runner,
    ):
        assert dispatch_retry("bulk_202601", "download") is not fetch_failed

    conector.assert_called_once_with(2026, 1)
    runner.assert_called_once()
