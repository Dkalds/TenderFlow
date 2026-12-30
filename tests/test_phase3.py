"""Tests for Phase 3: versión activa en el aviso, PSI y carga desde el registro."""

from __future__ import annotations

import hashlib
from unittest.mock import patch

import pytest


def test_el_resultado_del_reentrenamiento_dice_que_version_sigue_activa():
    """El job no entrena ni activa: informa de la versión que se está sirviendo.

    El resto del job está en ``tests/test_active_learning_publicacion.py``.
    """
    from scheduler.concept_drift import maybe_retrain_classifier

    with (
        patch("db.model_registry.feedbacks_since_last_train", return_value=0),
        patch("db.model_registry.get_active", return_value={"version": 3, "metrics": {}}),
    ):
        result = maybe_retrain_classifier(threshold=100)

    assert result["current_version"] == 3


# ─── compute_psi tests ───────────────────────────────────────────────────────


def _ventana(n: int, paso: int = 1000) -> list[dict[str, float]]:
    return [{"importe": float(i * paso)} for i in range(1, n + 1)]


class TestComputePsi:
    def test_returns_zero_when_the_window_cannot_be_loaded(self):
        from scheduler.concept_drift import compute_psi

        with patch("services.licitaciones.load_drift_window", side_effect=ImportError):
            psi = compute_psi()
        assert psi == 0.0

    def test_dos_ventanas_iguales_no_tienen_deriva(self):
        from scheduler.concept_drift import compute_psi

        with patch(
            "services.licitaciones.load_drift_window", side_effect=[_ventana(49), _ventana(49)]
        ):
            assert compute_psi() == pytest.approx(0.0)

    def test_una_ventana_desplazada_supera_el_umbral_de_deriva(self):
        """0,25 es el corte habitual del PSI para «la distribución ha cambiado»."""
        from scheduler.concept_drift import compute_psi

        with patch(
            "services.licitaciones.load_drift_window",
            side_effect=[_ventana(49), _ventana(19, paso=1500)],
        ):
            assert compute_psi() > 0.25

    @pytest.mark.parametrize(
        ("n_ref", "n_cur"),
        [
            pytest.param(0, 0, id="ventanas-vacias"),
            pytest.param(9, 19, id="referencia-corta"),
            pytest.param(49, 4, id="actual-corta"),
        ],
    )
    def test_returns_zero_with_insufficient_data(self, n_ref: int, n_cur: int):
        from scheduler.concept_drift import compute_psi

        with patch(
            "services.licitaciones.load_drift_window",
            side_effect=[_ventana(n_ref), _ventana(n_cur, paso=1500)],
        ):
            assert compute_psi() == 0.0


# ─── registry integration: ml_classifier.load() wiring ──────────────────────


class TestMlClassifierLoadRegistry:
    def test_load_uses_registry_path(self, tmp_path):
        """When no path given, load() should query registry and use active path."""
        import joblib

        from services.ml.sap_classifier import SAPClassifier

        # Create a fake model file
        clf_obj = SAPClassifier()
        model_file = tmp_path / "model.pkl"
        joblib.dump(clf_obj, model_file)
        # Create matching sha256 file
        sha = hashlib.sha256(model_file.read_bytes()).hexdigest()
        model_file.with_suffix(".sha256").write_text(sha)

        active = {"version": 5, "path": str(model_file), "metrics": {}}

        with patch("db.model_registry.get_active", return_value=active):
            loaded = SAPClassifier.load()

        assert isinstance(loaded, SAPClassifier)

    def test_load_falls_back_to_default_path_on_registry_error(self, tmp_path):
        """If registry raises, load() falls back to _MODEL_PATH (FileNotFoundError expected)."""
        from services.ml.sap_classifier import SAPClassifier

        nonexistent = tmp_path / "no_such_model.pkl"  # does not exist

        with (
            patch("db.model_registry.get_active", side_effect=RuntimeError("db down")),
            patch("services.ml.sap_classifier._MODEL_PATH", nonexistent),
            pytest.raises(FileNotFoundError),
        ):
            SAPClassifier.load()
