"""Tests for services/threshold_tuning.py — calibration and threshold optimization."""

from __future__ import annotations

import numpy as np
import pytest
from sklearn.datasets import make_classification
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import fbeta_score, precision_score, recall_score

from services.threshold_tuning import calibrate_and_tune


def _make_data(n=200, sep=1.0, random_state=42):
    X, y = make_classification(
        n_samples=n,
        n_features=10,
        class_sep=sep,
        random_state=random_state,
    )
    mid = n // 2
    return X[:mid], y[:mid], X[mid:], y[mid:]


def _fitted_estimator(X, y):
    clf = LogisticRegression(max_iter=300, random_state=0)
    clf.fit(X, y)
    return clf


def test_elige_la_fila_de_la_rejilla_con_mayor_fbeta():
    X_tr, y_tr, X_val, y_val = _make_data(200)
    result = calibrate_and_tune(
        base_estimator=_fitted_estimator(X_tr, y_tr),
        X_train=X_tr,
        y_train=y_tr,
        X_val=X_val,
        y_val=y_val,
        cost_fn=4.0,
    )
    grid = result.grid
    assert len({len(columna) for columna in grid.values()}) == 1
    mejor = grid["fbeta"].index(max(grid["fbeta"]))
    assert (result.threshold, result.fbeta, result.precision, result.recall) == tuple(
        grid[columna][mejor] for columna in ("threshold", "fbeta", "precision", "recall")
    )

    # Y esas cifras son las del modelo calibrado con ese umbral, no solo las de la rejilla.
    preds = result.calibrated.predict_proba(X_val)[:, 1] >= result.threshold
    assert result.precision == pytest.approx(precision_score(y_val, preds))
    assert result.recall == pytest.approx(recall_score(y_val, preds))
    assert result.fbeta == pytest.approx(fbeta_score(y_val, preds, beta=2.0))


def test_un_falso_negativo_mas_caro_baja_el_umbral():
    X_tr, y_tr, X_val, y_val = _make_data(300, sep=1.5)
    clf = _fitted_estimator(X_tr, y_tr)
    iguales, caro = (
        calibrate_and_tune(
            base_estimator=clf,
            X_train=X_tr,
            y_train=y_tr,
            X_val=X_val,
            y_val=y_val,
            cost_fp=1.0,
            cost_fn=cost_fn,
        )
        for cost_fn in (1.0, 25.0)
    )
    assert (iguales.beta, caro.beta) == (1.0, 5.0)
    assert caro.threshold < iguales.threshold


@pytest.mark.parametrize("costes", [{"cost_fp": 0.0}, {"cost_fn": 0.0}], ids=["fp", "fn"])
def test_un_coste_no_positivo_se_rechaza(costes):
    with pytest.raises(ValueError, match="deben ser positivos"):
        calibrate_and_tune(
            base_estimator=LogisticRegression(),
            X_train=None,
            y_train=None,
            X_val=None,
            y_val=None,
            **costes,
        )


def test_con_una_sola_clase_en_validacion_gana_el_umbral_mas_bajo():
    X_tr, y_tr, X_val, y_val = _make_data(200)
    result = calibrate_and_tune(
        base_estimator=_fitted_estimator(X_tr, y_tr),
        X_train=X_tr,
        y_train=y_tr,
        X_val=X_val,
        y_val=np.ones_like(y_val),
    )
    assert result.threshold == pytest.approx(0.005)
    assert (result.recall, result.fbeta) == (1.0, 1.0)


def test_perfect_separation():
    X_tr, y_tr, X_val, y_val = _make_data(300, sep=5.0)
    clf = _fitted_estimator(X_tr, y_tr)
    result = calibrate_and_tune(
        base_estimator=clf,
        X_train=X_tr,
        y_train=y_tr,
        X_val=X_val,
        y_val=y_val,
    )
    assert result.fbeta >= 0.9
    assert 0.0 < result.threshold < 1.0


def test_custom_method_isotonic():
    X_tr, y_tr, X_val, y_val = _make_data(400)
    clf = _fitted_estimator(X_tr, y_tr)
    result = calibrate_and_tune(
        base_estimator=clf,
        X_train=X_tr,
        y_train=y_tr,
        X_val=X_val,
        y_val=y_val,
        method="isotonic",
    )
    assert result.method == "isotonic"
    assert 0.0 <= result.threshold <= 1.0
