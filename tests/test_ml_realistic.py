"""``SAPClassifier`` entrenado con una muestra representativa: métricas, split y persistencia."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import pytest

from config import settings
from services.ml import classifier_training
from services.ml.sap_classifier import SAPClassifier, _expected_calibration_error

_MUESTRA = Path(__file__).parent / "fixtures" / "ml_sample_data.json"


@pytest.fixture(scope="module")
def sample_df() -> pd.DataFrame:
    """La muestra lista primero todos los SAP y después los no-SAP."""
    return pd.DataFrame(
        {
            "titulo": item["titulo"],
            "descripcion": item["descripcion"],
            "raw_keywords": "SAP" if item["is_sap"] else None,
            "cpv": "72000000" if item["is_sap"] else "39000000",
        }
        for item in json.loads(_MUESTRA.read_text(encoding="utf-8"))
    )


@pytest.fixture(scope="module")
def entrenado(sample_df, tmp_path_factory) -> tuple[SAPClassifier, dict[str, Any], Path]:
    """Clasificador entrenado una vez, sus métricas y el registro que dejó."""
    registro = tmp_path_factory.mktemp("registro") / "reg.json"
    clf = SAPClassifier()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(classifier_training, "_REGISTRY_PATH", registro)
        metrics = clf.train(sample_df)
    assert "error" not in metrics, metrics
    return clf, metrics, registro


@pytest.fixture
def clf(entrenado) -> SAPClassifier:
    return entrenado[0]


def test_train_mide_calidad_y_lo_deja_en_metadata_y_registro(entrenado) -> None:
    clf, metrics, registro = entrenado
    assert metrics["accuracy"] >= 0.80
    assert metrics["f1"] >= 0.75
    for nombre in ("pr_auc", "cv_f1", "precision", "recall", "fbeta", "brier", "ece"):
        assert 0.0 <= metrics[nombre] <= 1.0, nombre
    assert metrics["beta"] == float(settings.ML_FBETA)
    assert metrics["beta"] > 0
    assert 0.30 <= metrics["optimal_threshold"] <= 0.95
    assert metrics["temporal_split"] is False  # la muestra no trae fecha_publicacion

    assert {"trained_at", "pr_auc", "optimal_threshold", "n_train"} <= set(clf.metadata)
    assert {clave: clf.metadata[clave] for clave in metrics} == metrics
    # Metadata lo redondea a 4 decimales; predict() usa el de precisión completa.
    assert clf._threshold == pytest.approx(clf.metadata["optimal_threshold"], abs=1e-3)

    [anotado] = json.loads(registro.read_text(encoding="utf-8"))
    assert {"f1", "trained_at"} <= set(anotado)


@pytest.fixture
def _registro_aparte(tmp_path, monkeypatch) -> None:
    """Sin esto, cada ``train()`` añade una entrada al ``data/models`` del checkout."""
    monkeypatch.setattr(classifier_training, "_REGISTRY_PATH", tmp_path / "reg.json")


def _con_fechas(df: pd.DataFrame) -> pd.DataFrame:
    fechas = pd.date_range("2023-01-01", periods=len(df), freq="7D").strftime("%Y-%m-%d")
    return df.assign(fecha_publicacion=fechas)


@pytest.mark.usefixtures("_registro_aparte")
def test_con_fechas_y_las_dos_clases_repartidas_el_split_es_temporal(sample_df) -> None:
    # Se intercalan las clases: el orden de la muestra no es un histórico.
    turno = sample_df.groupby(sample_df["raw_keywords"].notna()).cumcount()
    intercalado = sample_df.iloc[turno.argsort(kind="stable")].reset_index(drop=True)

    metrics = SAPClassifier().train(_con_fechas(intercalado))

    assert "error" not in metrics, metrics
    assert metrics["temporal_split"] is True
    assert metrics["split_strategy"] == "temporal"
    assert metrics["split_fecha_corte"] is not None


@pytest.mark.usefixtures("_registro_aparte")
def test_train_aborta_si_no_hay_corte_temporal_valido(sample_df) -> None:
    """Con todos los positivos en el pasado: un split aleatorio sobre datos
    temporales mide interpolación, así que no es un fallback."""
    metrics = SAPClassifier().train(_con_fechas(sample_df))
    assert metrics.get("error") == "temporal_split_impossible"
    assert "detail" in metrics


def test_predict_proba_separa_las_clases(clf) -> None:
    proba = clf.predict_proba(
        ["Implantación SAP S/4HANA", "Suministro de papel A4", "Consultoría SAP ABAP Fiori"]
    )
    assert proba.shape == (3, 2)
    assert np.allclose(proba.sum(axis=1), 1.0, atol=1e-6)
    # La columna 1 es P(SAP).
    assert [bool(p > 0.5) for p in proba[:, 1]] == [True, False, True]


def test_predict_decide_con_el_umbral_del_entrenamiento(clf, monkeypatch) -> None:
    texto = "Implantación SAP S/4HANA"
    _, confianza = clf.predict(texto)
    monkeypatch.setattr(clf, "_threshold", confianza + 0.01)
    assert clf.predict(texto)[0] is False
    monkeypatch.setattr(clf, "_threshold", confianza - 0.01)
    assert clf.predict(texto)[0] is True


def test_save_load_conserva_prediccion_umbral_y_metadata(clf, tmp_path) -> None:
    ruta = tmp_path / "test_model.pkl"
    clf.save(ruta)
    sha = hashlib.sha256(ruta.read_bytes()).hexdigest()
    assert ruta.with_suffix(".sha256").read_text().strip() == sha
    loaded = SAPClassifier.load(ruta)

    texto = "Consultoría SAP BW/4HANA y analítica avanzada"
    antes, despues = clf.predict(texto), loaded.predict(texto)
    assert despues[0] == antes[0]
    assert despues[1] == pytest.approx(antes[1], abs=1e-9)
    assert loaded._threshold == pytest.approx(clf._threshold, abs=1e-9)
    assert "trained_at" in loaded.metadata
    assert loaded.metadata == clf.metadata


def test_un_modelo_corrupto_se_rechaza(clf, tmp_path) -> None:
    ruta = tmp_path / "test_model.pkl"
    clf.save(ruta)
    data = ruta.read_bytes()
    ruta.write_bytes(data[:100] + b"CORRUPTED" + data[109:])
    with pytest.raises(RuntimeError, match="SHA256 no coincide"):
        SAPClassifier.load(ruta)


def test_un_modelo_anterior_al_umbral_carga_con_los_valores_por_defecto(tmp_path) -> None:
    legacy = SAPClassifier()
    del legacy._threshold
    del legacy.metadata
    ruta = tmp_path / "legacy_model.pkl"
    joblib.dump(legacy, ruta, compress=3)
    ruta.with_suffix(".sha256").write_text(hashlib.sha256(ruta.read_bytes()).hexdigest())

    loaded = SAPClassifier.load(ruta)
    assert loaded._threshold == settings.ML_CONFIDENCE_THRESHOLD
    assert loaded.metadata == {}


@pytest.mark.parametrize(
    ("y_true", "y_proba", "esperado"),
    [
        ([0] * 4 + [1] * 4, [0.0] * 4 + [1.0] * 4, 0.0),
        ([1] * 4 + [0] * 4, [0.0] * 4 + [1.0] * 4, 1.0),
        ([], [], 0.0),
    ],
    ids=["calibrado", "del_reves", "vacio"],
)
def test_expected_calibration_error(y_true, y_proba, esperado) -> None:
    ece = _expected_calibration_error(np.array(y_true), np.array(y_proba), n_bins=10)
    assert ece == pytest.approx(esperado, abs=0.01)
