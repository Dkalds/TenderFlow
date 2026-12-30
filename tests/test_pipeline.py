"""Tests unitarios para scraper/pipeline.py usando mocks pesados.

Los tests de ``process_month`` / ``backfill`` / ``update_recent`` se retiraron
con esas funciones (S2.1, 2026-09): el carril bulk y el backfill pasaron al
conector, y su comportamiento vive ahora en
``tests/test_s2_backfill_connector.py``. Los de ``process_daily`` y sus pasos
post-ingesta se retiraron con él (2026-11): la resolución acotada, los eventos
de contrato y la señal de caché del camino vivo los cubre
``tests/test_connectors.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from scraper.pipeline import _summarize

# ─── _summarize ──────────────────────────────────────────────────────────────


class TestSummarize:
    def _metrics(self):
        m = MagicMock()
        m.months_attempted = 0
        m.months_ok = 0
        m.months_failed = 0
        m.licitaciones_nuevas = 0
        m.licitaciones_actualizadas = 0
        m.adjudicaciones = 0
        m.errores_parseo = 0
        m.errores_descarga = 0
        return m

    def test_ok_result(self):
        m = self._metrics()
        results = [
            {
                "status": "ok",
                "nuevas": 5,
                "actualizadas": 2,
                "adjudicaciones": 3,
                "entries_error": 1,
            }
        ]
        _summarize(results, m)
        assert m.months_attempted == 1
        assert m.months_ok == 1
        assert m.months_failed == 0
        assert m.licitaciones_nuevas == 5
        assert m.licitaciones_actualizadas == 2
        assert m.adjudicaciones == 3
        assert m.errores_parseo == 1

    def test_no_publicado_counts_as_ok(self):
        m = self._metrics()
        _summarize([{"status": "no_publicado"}], m)
        assert m.months_ok == 1
        assert m.months_failed == 0

    def test_circuit_open_counts_as_failed(self):
        m = self._metrics()
        _summarize([{"status": "circuit_open"}], m)
        assert m.months_failed == 1

    def test_error_descarga_increments_counter(self):
        m = self._metrics()
        _summarize([{"status": "error_descarga"}], m)
        assert m.months_failed == 1
        assert m.errores_descarga == 1

    def test_error_persistencia_counts_as_failed(self):
        m = self._metrics()
        _summarize([{"status": "error_persistencia"}], m)
        assert m.months_failed == 1

    def test_mixed_results(self):
        m = self._metrics()
        results = [
            {
                "status": "ok",
                "nuevas": 10,
                "actualizadas": 0,
                "adjudicaciones": 0,
                "entries_error": 0,
            },
            {"status": "no_publicado"},
            {"status": "error_descarga"},
        ]
        _summarize(results, m)
        assert m.months_attempted == 3
        assert m.months_ok == 2
        assert m.months_failed == 1

    def test_summarize_adj_errors(self):
        metrics = MagicMock()
        metrics.months_attempted = 0
        metrics.months_ok = 0
        metrics.months_failed = 0
        metrics.licitaciones_nuevas = 0
        metrics.licitaciones_actualizadas = 0
        metrics.adjudicaciones = 0
        metrics.errores_parseo = 0
        metrics.errores_descarga = 0
        metrics.notas = ""

        results = [
            {
                "status": "ok",
                "nuevas": 1,
                "actualizadas": 0,
                "adjudicaciones": 1,
                "entries_error": 0,
                "adj_errors": 2,
            },
        ]
        _summarize(results, metrics)
        assert metrics.notas == "adj_persist_errors:2"


# ── _apply_tech_prediction / _ml_classify_entry ──────────────────────────────


class TestApplyTechPrediction:
    def test_no_classifier(self):
        from scraper.pipeline import _apply_tech_prediction

        lic = MagicMock()
        with patch("scraper.pipeline._get_tech_clf", return_value=None):
            result = _apply_tech_prediction(lic)
        assert result is None

    def test_with_classifier(self):
        from scraper.pipeline import _apply_tech_prediction

        lic = MagicMock()
        lic.titulo = "SAP test"
        lic.descripcion = "description"
        lic.cpv = "72000000"
        lic.importe = 100000.0

        tech_clf = MagicMock()
        tech_clf.predict_one.return_value = {
            "predicted": ["SAP", "ERP"],
            "max_proba": 0.95,
            "principal": "SAP",
            "scores": {},
            "thresholds": {},
        }
        with patch("scraper.pipeline._get_tech_clf", return_value=tech_clf):
            result = _apply_tech_prediction(lic)
        assert result is not None
        assert lic.ml_tecnologias == "SAP,ERP"
        assert lic.ml_proba_max == 0.95
        assert lic.ml_tech_principal == "SAP"

    def test_predict_fails(self):
        from scraper.pipeline import _apply_tech_prediction

        lic = MagicMock()
        lic.titulo = "test"
        lic.descripcion = ""
        lic.cpv = "72"
        lic.importe = 1.0
        lic.id_externo = "X1"

        tech_clf = MagicMock()
        tech_clf.predict_one.side_effect = RuntimeError("fail")
        with patch("scraper.pipeline._get_tech_clf", return_value=tech_clf):
            with patch("scraper.pipeline.log"):
                result = _apply_tech_prediction(lic)
        assert result is None


class TestMlClassifyEntry:
    def test_no_cpv(self):
        from scraper.pipeline import _ml_classify_entry

        entry = MagicMock()
        entry.xpath.return_value = []
        with patch("scraper.pipeline.log"):
            result = _ml_classify_entry(entry)
        assert result is None

    def test_non_ti_cpv(self):
        from scraper.pipeline import _ml_classify_entry

        entry = MagicMock()
        entry.xpath.return_value = ["90000000"]
        with patch("scraper.pipeline.log"):
            result = _ml_classify_entry(entry)
        assert result is None

    def test_no_clf_keeps_ti_entry_as_cpv_universe(self):
        """Sin modelo, una entry CPV 48/72 ya no se descarta: es expediente TI."""
        from scraper.pipeline import INCLUSION_CPV_TI, _ml_classify_entry

        entry = MagicMock()
        entry.xpath.return_value = ["72000000"]
        lic = MagicMock()
        with patch("scraper.pipeline._get_tech_clf", return_value=None):
            with patch("scraper.pipeline.parse_entry_unfiltered", return_value=lic):
                result = _ml_classify_entry(entry)
        assert result is lic
        assert lic.inclusion_reason == INCLUSION_CPV_TI

    @pytest.mark.parametrize(
        ("predichas", "motivo"),
        [
            (["SAP"], "cpv_ti_universe"),
            (["Oracle"], "cpv_ti_universe"),
            (["SAP", "Salesforce"], "ml_cpv_rescue"),
        ],
    )
    def test_solo_rescata_una_practica_activa_y_nunca_sap(self, monkeypatch, predichas, motivo):
        """Que algo sea SAP no lo decide un modelo en la ingesta (ADR-045)."""
        import config
        from scraper.pipeline import _ml_classify_entry

        monkeypatch.setattr(config.settings, "ML_TECH_GATING_PRACTICES", ["SAP", "Salesforce"])
        entry = MagicMock()
        entry.xpath.return_value = ["72000000"]
        lic = MagicMock(ml_proba=None)
        with (
            patch("scraper.pipeline.parse_entry_unfiltered", return_value=lic),
            patch("scraper.pipeline._apply_tech_prediction", return_value={"predicted": predichas}),
        ):
            assert _ml_classify_entry(entry) is lic
        assert lic.inclusion_reason == motivo
        assert lic.ml_proba is None

    def test_parse_returns_none(self):
        from scraper.pipeline import _ml_classify_entry

        entry = MagicMock()
        entry.xpath.return_value = ["48000000"]
        with patch("scraper.pipeline.parse_entry_unfiltered", return_value=None):
            result = _ml_classify_entry(entry)
        assert result is None


# ── _get_tech_clf ────────────────────────────────────────────────────────────


class TestGetTechClf:
    def setup_method(self):
        """Limpia el cache del singleton antes de cada test."""
        from scraper.pipeline import _get_tech_clf

        _get_tech_clf.cache_clear()

    def teardown_method(self):
        """Limpia el cache tras el test para no contaminar otros."""
        from scraper.pipeline import _get_tech_clf

        _get_tech_clf.cache_clear()

    def test_apagado_no_carga_nada(self, monkeypatch):
        import config
        from scraper.pipeline import _get_tech_clf

        monkeypatch.setattr(config.settings, "ML_TECH_ENABLED", False)
        with patch("services.ml.tech_classifier.TechnologyClassifier") as clase:
            assert _get_tech_clf() is None
        clase.load.assert_not_called()

    def test_se_carga_una_vez_por_proceso(self, monkeypatch):
        """Un getter que devolviera siempre None apagaría el rescate por ML sin ruido."""
        import config
        from scraper.pipeline import _get_tech_clf

        monkeypatch.setattr(config.settings, "ML_TECH_ENABLED", True)
        with patch("services.ml.tech_classifier.TechnologyClassifier") as clase:
            clase.load.return_value = MagicMock(_models={})
            assert _get_tech_clf() is clase.load.return_value
            assert _get_tech_clf() is clase.load.return_value
        clase.load.assert_called_once_with()
