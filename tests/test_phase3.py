"""PSI, versión activa del reentrenamiento y carga del clasificador desde el registro."""

from __future__ import annotations

import hashlib
from unittest.mock import patch

import joblib
import pytest

from db.model_registry import feedbacks_since_last_train, register_version
from scheduler.concept_drift import compute_psi, maybe_retrain_classifier
from services.ml.sap_classifier import SAPClassifier


def test_el_reentrenamiento_pendiente_dice_que_version_sigue_activa(monkeypatch):
    for nombre in ("SCHEDULER_PLANE", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_REF_NAME"):
        monkeypatch.delenv(nombre, raising=False)
    with (
        patch("db.model_registry.feedbacks_since_last_train", return_value=200),
        patch("db.model_registry.get_active", return_value={"version": 1, "metrics": {}}),
        patch("scheduler.concept_drift.notify"),
    ):
        result = maybe_retrain_classifier(threshold=100)

    assert result["current_version"] == 1
    assert result["retrain_pendiente"] is True


def test_las_etiquetas_anteriores_a_registrar_la_version_no_cuentan(tmp_db):
    with tmp_db[0].connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, created_at) "
            "VALUES ('A', 1, '2000-01-01T00:00:00')"
        )
    assert feedbacks_since_last_train("sap") == 1
    register_version(name="sap", path="p", sha256="s", activate=True)
    assert feedbacks_since_last_train("sap") == 0


def _ventana(n: int, paso: int) -> list[dict[str, float]]:
    return [{"importe": float(i * paso)} for i in range(1, n + 1)]


@pytest.mark.parametrize(
    "ventanas", [ImportError, [[], []], [_ventana(49, 1000), _ventana(4, 1500)]], ids=str
)
def test_el_psi_sin_datos_suficientes_es_cero(ventanas):
    with patch("services.licitaciones.load_drift_window", side_effect=ventanas):
        assert compute_psi() == 0.0


@pytest.mark.parametrize(
    ("actual", "deriva"), [(_ventana(49, 1000), 0.0), (_ventana(19, 1500), 4.93)]
)
def test_el_psi_mide_cuanto_se_movio_la_distribucion(actual, deriva):
    with patch("services.licitaciones.load_drift_window", side_effect=[_ventana(49, 1000), actual]):
        assert compute_psi() == pytest.approx(deriva, abs=0.01)


def test_load_sin_ruta_sirve_el_artefacto_del_registro(tmp_path):
    clf = SAPClassifier()
    clf._threshold = 0.123
    artefacto = tmp_path / "model.pkl"
    joblib.dump(clf, artefacto)
    sha = hashlib.sha256(artefacto.read_bytes()).hexdigest()
    artefacto.with_suffix(".sha256").write_text(sha)

    activa = {"version": 5, "path": str(artefacto), "metrics": {}}
    with patch("db.model_registry.get_active", return_value=activa):
        assert SAPClassifier.load()._threshold == 0.123


def test_load_con_el_registro_caido_cae_a_la_ruta_por_defecto(tmp_path):
    with (
        patch("db.model_registry.get_active", side_effect=RuntimeError("db down")),
        patch("services.ml.sap_classifier._MODEL_PATH", tmp_path / "no_such_model.pkl"),
        pytest.raises(FileNotFoundError, match="no_such_model"),
    ):
        SAPClassifier.load()
