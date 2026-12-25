"""Tests del glue de activación del PlacspConnector (F2 flip).

Cubren la paridad operacional entre ``_run_daily_pipeline_connector`` y el
camino legacy que los 16 tests de contrato/paridad de datos no tocan:

- ``ingestion_result`` con ``inserted``/``modified`` como **listas** (contrato
  legacy; ``run_update._log_daily_summary`` hace ``len()``/``join()``).
- Errores por-entry no fallan el run; solo un fetch fatal → ``error_fetch``.
- ``record_run`` escrito en el camino connector. (``log_extraccion`` se
  retiró con la tabla `extracciones` en C4.6/`v125`: era la cuarta tabla de
  salud y no la leía nadie.)
- El cursor legacy ``place_live_atom`` ya no se hereda (fallback retirado).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from scraper.connectors.placsp import PlacspAtomConnector

_EMPTY_META = {
    "newest_updated": None,
    "etag": '"etag-test"',
    "last_modified": None,
    "pages_fetched": 1,
    "entries_seen": 0,
    "stopped_reason": "exhausted",
}


def _patch_steps():
    return patch(
        "scheduler.pipeline_carriles._run_post_ingestion_steps",
        return_value={},
    )


class TestDailyConnectorWrapper:
    def test_ingestion_result_shape_matches_legacy(self, tmp_db):
        """inserted/modified son listas — _log_daily_summary no debe crashear."""
        from scheduler import run_update
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector

        with (
            _patch_steps(),
            patch("scraper.atom_live.iter_live_entries", return_value=([], _EMPTY_META)),
        ):
            result = _run_daily_pipeline_connector()

        ingestion = result["ingestion_result"]
        assert result["status"] == "ok"
        assert isinstance(ingestion["inserted"], list)
        assert isinstance(ingestion["modified"], list)
        assert isinstance(ingestion["unchanged"], list)

        # El consumidor real no debe romper con este shape (regresión del
        # bug: el wrapper devolvía ints y len(int) → TypeError).
        run_update._log_daily_summary(result, MagicMock())

    def test_writes_extraction_run_and_no_longer_extracciones(self, tmp_db):
        """El camino connector alimenta `extraction_runs` — y ya no `extracciones`.

        Hasta C4.6 escribía las dos. `v125` renombró `extracciones` a
        `extracciones_retirada` y dejó una **vista** con el nombre antiguo, de
        modo que el histórico sigue consultable y ningún escritor nuevo puede
        colarse: una vista no acepta `INSERT` y falla en voz alta.

        Que la vista siga vacía después de una pasada es la comprobación de que
        no queda ningún escritor olvidado.
        """
        db_mod, _ = tmp_db
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector

        with (
            _patch_steps(),
            patch("scraper.atom_live.iter_live_entries", return_value=([], _EMPTY_META)),
        ):
            _run_daily_pipeline_connector()

        with db_mod.connect_read() as conn:
            runs = conn.execute("SELECT status, notas FROM extraction_runs").fetchall()
            residuo = conn.execute("SELECT COUNT(*) FROM extracciones").fetchone()

        assert len(runs) == 1
        assert runs[0][0] == "ok"
        assert "daily_connector" in (runs[0][1] or "")
        assert int(residuo[0]) == 0, "la pasada escribió en una tabla retirada"

    def test_fetch_failure_maps_to_error_fetch_without_raising(self, tmp_db):
        """Fetch fatal → status error_fetch (nombre legacy), notify, sin raise."""
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector

        with (
            _patch_steps(),
            patch(
                "scraper.atom_live.iter_live_entries",
                side_effect=ConnectionError("PLACSP caído"),
            ),
            patch("observability.alerts.notify") as notify_mock,
        ):
            result = _run_daily_pipeline_connector()

        assert result["status"] == "error_fetch"
        assert result["ingestion_result"]["status"] == "error_fetch"
        assert notify_mock.called

    def test_parse_errors_do_not_fail_the_run(self, tmp_db):
        """Errores por-entry (DLQ) mantienen status ok — paridad con legacy."""
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector
        from scraper.connectors.base import ConnectorRunResult

        fake = ConnectorRunResult(source_id="placsp", fetched=10, parsed=9, errores=1)

        with (
            _patch_steps(),
            patch(
                "scraper.connectors.base.run_connector",
                return_value=fake,
            ),
        ):
            result = _run_daily_pipeline_connector()

        assert result["status"] == "ok"
        assert result["ingestion_result"]["entries_error"] == 1


class TestEmpresasVigiladas:
    """La pasada de PLACSP sirve también al carril de empresas vigiladas."""

    def test_recibe_la_pasada_entera_antes_del_zip_de_respaldo(self, tmp_db):
        """El ZIP puede agotar el step: lo ya descargado se comparte primero."""
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector

        orden = MagicMock()
        with (
            _patch_steps(),
            patch("scraper.atom_live.iter_live_entries", return_value=([], _EMPTY_META)),
            patch("scraper.connectors.watched_company_awards.compartir_pasada", orden.compartir),
            patch("scheduler.respaldo_zip_placsp.tras_pasada_atom", orden.respaldo),
        ):
            _run_daily_pipeline_connector()

        assert [c[0] for c in orden.mock_calls][:2] == ["compartir", "respaldo"]
        (pasada,) = orden.compartir.call_args.args
        assert (pasada.entradas, pasada.meta, pasada.desde) == ([], _EMPTY_META, None)

    def test_una_pasada_fallida_no_se_comparte(self, tmp_db):
        """PLACSP no mueve su cursor y la relee: este carril, tampoco."""
        from scheduler.pipeline_carriles import _run_daily_pipeline_connector

        with (
            _patch_steps(),
            patch("scraper.atom_live.iter_live_entries", side_effect=ConnectionError("caído")),
            patch("observability.alerts.notify"),
            patch("scraper.connectors.watched_company_awards.compartir_pasada") as compartir,
        ):
            _run_daily_pipeline_connector()

        compartir.assert_not_called()

    def test_el_reintento_de_la_dlq_tambien_la_comparte(self, tmp_db):
        """Mueve el cursor de PLACSP: sin compartirla, abriría un hueco en el otro carril."""
        from scheduler.dlq_retry import dispatch_retry

        with (
            patch("scraper.atom_live.iter_live_entries", return_value=([], _EMPTY_META)),
            patch("scraper.connectors.watched_company_awards.compartir_pasada") as compartir,
        ):
            assert dispatch_retry("placsp", "fetch", "run-1") is True

        compartir.assert_called_once()


class TestAtomConnectorCursor:
    def test_sin_cursor_propio_no_hereda_el_del_carril_retirado(self, tmp_db):
        """El fallback one-time a ``place_live_atom`` se retiró: sin cursor, feed entero."""
        db_mod, _ = tmp_db
        db_mod.set_cursor("place_live_atom", last_seen_updated="2026-07-01T00:00:00Z")

        captured: dict = {}

        def _fake_iter(last_seen_updated=None, **kwargs):
            captured["last_seen_updated"] = last_seen_updated
            return [], dict(_EMPTY_META)

        with patch("scraper.atom_live.iter_live_entries", side_effect=_fake_iter):
            list(PlacspAtomConnector().fetch(None))

        assert captured["last_seen_updated"] is None

    def test_el_cursor_propio_llega_tal_cual_al_feed(self, tmp_db):
        """El cursor que recibe ``fetch`` es el que se pasa a la paginación."""
        captured: dict = {}

        def _fake_iter(last_seen_updated=None, **kwargs):
            captured["last_seen_updated"] = last_seen_updated
            return [], dict(_EMPTY_META)

        own_cursor = {"last_seen_updated": "2026-07-10T00:00:00Z", "etag": None}
        with patch("scraper.atom_live.iter_live_entries", side_effect=_fake_iter):
            list(PlacspAtomConnector().fetch(own_cursor))

        assert captured["last_seen_updated"] == "2026-07-10T00:00:00Z"
