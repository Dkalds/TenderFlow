"""Tests del clasificador ML con datos realistas.

Entrena un modelo con datos de muestra representativos y verifica accuracy,
métricas, predicción y serialización. Los que solo leen el resultado comparten
un único entrenamiento (``entrenado``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, NamedTuple

import joblib
import numpy as np
import pandas as pd
import pytest

from config import settings
from services.ml import classifier_training
from services.ml.sap_classifier import (
    SAPClassifier,
    _augment_text,
    _expected_calibration_error,
)

_FIXTURES_DIR = Path(__file__).parent / "fixtures"


class Entrenado(NamedTuple):
    clf: SAPClassifier
    metrics: dict[str, Any]
    registro: Path


@pytest.fixture(scope="module")
def sample_df() -> pd.DataFrame:
    """Carga los datos de muestra como DataFrame compatible con el clasificador."""
    data = json.loads((_FIXTURES_DIR / "ml_sample_data.json").read_text(encoding="utf-8"))
    rows = []
    for item in data:
        rows.append(
            {
                "titulo": item["titulo"],
                "descripcion": item["descripcion"],
                "raw_keywords": "SAP" if item["is_sap"] else None,
                "cpv": "72000000" if item["is_sap"] else "39000000",
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def entrenado(sample_df: pd.DataFrame, tmp_path_factory: pytest.TempPathFactory) -> Entrenado:
    """Un entrenamiento para todo el módulo: es de solo lectura, no se muta."""
    registro = tmp_path_factory.mktemp("registro") / "registry.json"
    clf = SAPClassifier()
    with pytest.MonkeyPatch.context() as mp:
        # Sin esto, cada train() añade una entrada al data/models del checkout.
        mp.setattr(classifier_training, "_REGISTRY_PATH", registro)
        metrics = clf.train(sample_df)
    assert "error" not in metrics, f"Entrenamiento falló: {metrics}"
    return Entrenado(clf, metrics, registro)


class TestMLAccuracy:
    """El modelo entrenado con datos realistas debe alcanzar accuracy mínima."""

    @pytest.mark.parametrize(("metrica", "minimo"), [("accuracy", 0.80), ("f1", 0.75)])
    def test_metrica_por_encima_del_minimo(self, entrenado, metrica, minimo):
        assert entrenado.metrics[metrica] >= minimo

    def test_predictions_coherent(self, entrenado):
        """Textos claramente SAP deben dar mayor confianza que textos no SAP."""
        _is_sap, conf_sap = entrenado.clf.predict("Implantación SAP S/4HANA módulo FI/CO con ABAP")
        _is_no_sap, conf_no_sap = entrenado.clf.predict(
            "Suministro de mobiliario de oficina y sillas ergonómicas"
        )
        assert conf_sap > conf_no_sap, (
            f"SAP text confidence ({conf_sap:.3f}) should exceed "
            f"non-SAP text confidence ({conf_no_sap:.3f})"
        )


class TestMLSerialization:
    """Verifica que el ciclo save/load conserva el modelo y detecta corrupción."""

    def test_save_load_conserva_prediccion_umbral_y_metadata(self, entrenado, tmp_path):
        text = "Consultoría SAP BW/4HANA y analítica avanzada"
        clf = entrenado.clf

        model_path = tmp_path / "test_model.pkl"
        clf.save(model_path)
        loaded = SAPClassifier.load(model_path)

        antes, despues = clf.predict(text), loaded.predict(text)
        assert despues[0] == antes[0]  # misma clasificación
        assert despues[1] == pytest.approx(antes[1])  # misma confianza
        assert loaded._threshold == clf._threshold
        assert "trained_at" in loaded.metadata
        assert loaded.metadata == clf.metadata

    def test_sha256_checksum_created(self, tmp_path):
        model_path = tmp_path / "test_model.pkl"
        SAPClassifier().save(model_path)

        esperado = hashlib.sha256(model_path.read_bytes()).hexdigest()
        assert model_path.with_suffix(".sha256").read_text().strip() == esperado

    def test_corrupted_model_rejected(self, tmp_path):
        model_path = tmp_path / "test_model.pkl"
        SAPClassifier().save(model_path)

        # Corromper el modelo
        data = model_path.read_bytes()
        model_path.write_bytes(data[:100] + b"CORRUPTED" + data[109:])

        # Intentar cargar debe fallar
        with pytest.raises(RuntimeError, match="SHA256 no coincide"):
            SAPClassifier.load(model_path)

    def test_legacy_model_loads_with_defaults(self, tmp_path):
        """Modelos anteriores sin _threshold/metadata cargan con valores por defecto."""
        clf = SAPClassifier()
        del clf._threshold
        del clf.metadata

        model_path = tmp_path / "legacy_model.pkl"
        joblib.dump(clf, model_path, compress=3)
        sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
        model_path.with_suffix(".sha256").write_text(sha, encoding="utf-8")

        loaded = SAPClassifier.load(model_path)
        assert loaded._threshold == settings.ML_CONFIDENCE_THRESHOLD
        assert loaded.metadata == {}


class TestPredictProba:
    """Verifica el método predict_proba() público, en lote."""

    def test_una_fila_por_texto_con_p_sap_en_la_columna_1(self, entrenado):
        proba = entrenado.clf.predict_proba(
            [
                "Implantación SAP S/4HANA",
                "Suministro de papel A4",
                "Consultoría SAP ABAP Fiori",
            ]
        )
        assert proba.shape == (3, 2)
        assert np.allclose(proba.sum(axis=1), 1.0, atol=1e-6)
        # Confianza directa para no depender del threshold óptimo.
        p_sap = proba[:, 1]
        assert p_sap[0] > 0.5, f"SAP text should have P(SAP) > 0.5, got {p_sap[0]}"
        assert p_sap[2] > 0.5, f"SAP text should have P(SAP) > 0.5, got {p_sap[2]}"
        assert p_sap[1] < 0.5, f"non-SAP text should have P(SAP) < 0.5, got {p_sap[1]}"


class TestMetricas:
    """Verifica qué reporta train() y qué deja guardado."""

    @pytest.mark.parametrize(
        ("metrica", "minimo", "maximo"),
        [
            ("pr_auc", 0.0, 1.0),
            ("cv_f1", 0.0, 1.0),
            ("precision", 0.0, 1.0),
            ("recall", 0.0, 1.0),
            ("fbeta", 0.0, 1.0),
            ("brier", 0.0, 1.0),
            ("ece", 0.0, 1.0),
            ("optimal_threshold", 0.30, 0.95),
        ],
    )
    def test_metrica_en_su_rango(self, entrenado, metrica, minimo, maximo):
        assert minimo <= entrenado.metrics[metrica] <= maximo

    def test_beta_es_el_de_settings(self, entrenado):
        assert entrenado.metrics["beta"] == float(settings.ML_FBETA)
        assert entrenado.metrics["beta"] > 0

    def test_sin_fechas_el_split_no_es_temporal(self, entrenado):
        assert entrenado.metrics["temporal_split"] is False

    def test_metadata_lleva_las_metricas_y_trained_at(self, entrenado):
        metadata = entrenado.clf.metadata
        assert "trained_at" in metadata
        assert {"pr_auc", "optimal_threshold", "n_train"} <= metadata.keys()
        assert {clave: metadata[clave] for clave in entrenado.metrics} == entrenado.metrics

    def test_train_temporal_split_with_dates(self, sample_df, tmp_path, monkeypatch):
        """Con fechas y ambas clases repartidas en el tiempo, el split es temporal.

        El fixture lista primero todos los SAP y después los no-SAP, así que
        asignarle fechas progresivas tal cual deja todos los positivos en el
        pasado (ver ``test_train_aborta_si_no_hay_corte_temporal_valido``).
        Aquí se intercalan para representar un histórico real.
        """
        monkeypatch.setattr(classifier_training, "_REGISTRY_PATH", tmp_path / "registry.json")
        # Intercalar positivos y negativos antes de datar: el orden del fixture
        # no es un histórico, es la lista de casos de prueba.
        pos = sample_df[sample_df["raw_keywords"].notna()].reset_index(drop=True)
        neg = sample_df[sample_df["raw_keywords"].isna()].reset_index(drop=True)
        filas = []
        for i in range(max(len(pos), len(neg))):
            if i < len(pos):
                filas.append(pos.iloc[i])
            if i < len(neg):
                filas.append(neg.iloc[i])
        df_with_dates = pd.DataFrame(filas).reset_index(drop=True)
        dates = pd.date_range("2023-01-01", periods=len(df_with_dates), freq="7D").strftime(
            "%Y-%m-%d"
        )
        df_with_dates["fecha_publicacion"] = dates

        clf = SAPClassifier()
        metrics = clf.train(df_with_dates)
        assert "error" not in metrics, metrics
        # Contrato nítido: con fechas utilizables el split ES temporal. Antes
        # este assert solo comprobaba que la clave existiera, y de hecho el
        # valor era SIEMPRE False porque _build_dataset destruía el orden.
        assert metrics["temporal_split"] is True
        assert metrics["split_strategy"] == "temporal"
        assert metrics["split_fecha_corte"] is not None

    def test_train_aborta_si_no_hay_corte_temporal_valido(self, sample_df, tmp_path, monkeypatch):
        """Con todos los positivos en el pasado, se aborta en vez de degradar.

        Un ``train_test_split`` aleatorio sobre datos temporales no es un
        fallback: mide interpolación, no predicción de licitaciones futuras.
        Publicarlo bajo los mismos nombres de métrica era el fallo de fondo.
        """
        monkeypatch.setattr(classifier_training, "_REGISTRY_PATH", tmp_path / "registry.json")
        df = sample_df.copy()  # el fixture ya viene con los SAP primero
        df["fecha_publicacion"] = pd.date_range("2023-01-01", periods=len(df), freq="7D").strftime(
            "%Y-%m-%d"
        )
        metrics = SAPClassifier().train(df)
        assert metrics.get("error") == "temporal_split_impossible"
        assert "detail" in metrics

    def test_threshold_used_in_predict(self, entrenado, monkeypatch):
        """El umbral óptimo del entrenamiento se usa en predict()."""
        clf = entrenado.clf
        # El threshold en metadata está redondeado a 4 decimales;
        # clf._threshold conserva la precisión completa.
        assert abs(clf._threshold - clf.metadata["optimal_threshold"]) < 1e-3

        texto = "Implantación SAP S/4HANA"
        _, confianza = clf.predict(texto)
        monkeypatch.setattr(clf, "_threshold", confianza + 0.01)
        assert clf.predict(texto)[0] is False
        monkeypatch.setattr(clf, "_threshold", confianza - 0.01)
        assert clf.predict(texto)[0] is True

    def test_train_appends_to_registry(self, entrenado):
        history = json.loads(entrenado.registro.read_text(encoding="utf-8"))
        assert len(history) == 1
        assert "f1" in history[0]
        assert "trained_at" in history[0]


class TestCPVTokenAugmentation:
    """Verifica los tokens de CPV e importe que se añaden al texto."""

    def test_augment_text_cpv_ti(self):
        assert "CPV_TI" in _augment_text("sistema ERP", cpv="72263000")

    def test_augment_text_cpv_no_ti(self):
        assert "CPV_NO_TI" in _augment_text("suministro muebles", cpv="39000000")

    def test_augment_text_importe_bins(self):
        assert "IMPORTE_XS" in _augment_text("texto", importe=5000.0)
        assert "IMPORTE_S" in _augment_text("texto", importe=50000.0)
        assert "IMPORTE_M" in _augment_text("texto", importe=500000.0)
        assert "IMPORTE_L" in _augment_text("texto", importe=5000000.0)
        assert "IMPORTE_XL" in _augment_text("texto", importe=50000000.0)

    def test_augment_text_no_extra(self):
        """Sin CPV ni importe, el texto no se modifica."""
        assert _augment_text("texto original") == "texto original"


class TestErrorDeCalibracion:
    def test_expected_calibration_error_helper(self):
        # Predicciones perfectamente calibradas → ECE ≈ 0
        y_true = np.array([0, 0, 0, 0, 1, 1, 1, 1])
        y_proba = np.array([0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0])
        ece = _expected_calibration_error(y_true, y_proba, n_bins=10)
        assert ece < 0.01

        # Predicciones totalmente erradas → ECE alto
        y_true2 = np.array([1, 1, 1, 1, 0, 0, 0, 0])
        y_proba2 = np.array([0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0])
        ece2 = _expected_calibration_error(y_true2, y_proba2, n_bins=10)
        assert ece2 > 0.5

    def test_ece_empty_input(self):
        assert _expected_calibration_error(np.array([]), np.array([])) == 0.0
