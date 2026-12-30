"""El carril diario sobre ``PlacspAtomConnector``: contrato del resultado, salud y cursor."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scheduler import run_update
from scheduler.dlq_retry import dispatch_retry
from scheduler.pipeline_carriles import _run_daily_pipeline_connector
from scraper.connectors.base import ConnectorRunResult
from scraper.connectors.placsp import PlacspAtomConnector

_EMPTY_META = {
    "newest_updated": None,
    "etag": '"etag-test"',
    "last_modified": None,
    "pages_fetched": 1,
    "entries_seen": 0,
    "stopped_reason": "exhausted",
}


@pytest.fixture(autouse=True)
def feed(tmp_db) -> Iterator[MagicMock]:
    """El feed ATOM, vacío salvo que el test diga otra cosa, y el cierre sin pasos."""
    with (
        patch("scheduler.pipeline_carriles._run_post_ingestion_steps", return_value={}),
        patch("scraper.atom_live.iter_live_entries", return_value=([], dict(_EMPTY_META))) as doble,
    ):
        yield doble


@pytest.fixture
def compartir() -> Iterator[MagicMock]:
    """El reparto de la pasada con el carril de empresas vigiladas."""
    with patch("scraper.connectors.watched_company_awards.compartir_pasada") as doble:
        yield doble


def test_una_pasada_deja_su_run_y_listas_de_ids_en_el_resultado(tmp_db) -> None:
    result = _run_daily_pipeline_connector()

    ingestion = result["ingestion_result"]
    assert result["status"] == "ok"
    for campo in ("inserted", "modified", "unchanged"):
        assert isinstance(ingestion[campo], list), campo
    # El consumidor real hace `len()` y `join()` sobre ellas.
    run_update._log_daily_summary(result, MagicMock())

    with tmp_db[0].connect_read() as conn:
        ((status, notas),) = conn.execute("SELECT status, notas FROM extraction_runs").fetchall()
        # La tabla se retiró y su nombre es hoy una vista sobre el histórico.
        (residuo,) = conn.execute("SELECT COUNT(*) FROM extracciones").fetchone()
    assert status == "ok"
    assert "daily_connector" in notas
    assert residuo == 0, "la pasada escribió en una tabla retirada"


def test_un_feed_caido_es_error_fetch_avisa_y_no_se_comparte(feed, compartir) -> None:
    """PLACSP no mueve su cursor y relee la pasada: el carril de empresas, tampoco."""
    feed.side_effect = ConnectionError("PLACSP caído")
    with patch("observability.alerts.notify") as notify:
        result = _run_daily_pipeline_connector()

    assert result["status"] == result["ingestion_result"]["status"] == "error_fetch"
    notify.assert_called()
    compartir.assert_not_called()


def test_los_errores_de_una_entrada_no_tumban_el_run() -> None:
    fake = ConnectorRunResult(source_id="placsp", fetched=10, parsed=9, errores=1)
    with patch("scraper.connectors.base.run_connector", return_value=fake):
        result = _run_daily_pipeline_connector()

    assert result["status"] == "ok"
    assert result["ingestion_result"]["entries_error"] == 1


def test_la_pasada_entera_se_comparte_antes_del_zip_de_respaldo(compartir) -> None:
    """El ZIP puede agotar el step: lo ya descargado se comparte primero."""
    orden = MagicMock()
    orden.attach_mock(compartir, "compartir")
    with patch("scheduler.respaldo_zip_placsp.tras_pasada_atom", orden.respaldo):
        _run_daily_pipeline_connector()

    assert [c[0] for c in orden.mock_calls][:2] == ["compartir", "respaldo"]
    (pasada,) = compartir.call_args.args
    assert (pasada.entradas, pasada.meta, pasada.desde) == ([], _EMPTY_META, None)


def test_el_reintento_de_la_dlq_tambien_la_comparte(compartir) -> None:
    """Mueve el cursor de PLACSP: sin compartirla, abriría un hueco en el otro carril."""
    assert dispatch_retry("placsp", "fetch") is True
    compartir.assert_called_once()


@pytest.mark.parametrize(
    ("cursor", "esperado"),
    [
        # Sin cursor propio no hereda el del carril retirado: feed entero.
        (None, None),
        ({"last_seen_updated": "2026-07-10T00:00:00Z", "etag": None}, "2026-07-10T00:00:00Z"),
    ],
    ids=["sin_cursor", "propio"],
)
def test_el_feed_se_pide_desde_el_cursor_propio(tmp_db, feed, cursor: Any, esperado) -> None:
    tmp_db[0].set_cursor("place_live_atom", last_seen_updated="2026-07-01T00:00:00Z")
    list(PlacspAtomConnector().fetch(cursor))
    assert feed.call_args.kwargs["last_seen_updated"] == esperado
