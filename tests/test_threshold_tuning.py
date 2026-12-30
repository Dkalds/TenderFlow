"""Calibración y umbral óptimo de ``services/threshold_tuning.py``."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from sklearn.datasets import make_classification
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import fbeta_score, precision_score, recall_score

from services.threshold_tuning import ThresholdTuningResult, calibrate_and_tune


def _datos(n: int, sep: float = 1.0) -> tuple[Any, Any, Any, Any]:
    X, y = make_classification(n_samples=n, n_features=10, class_sep=sep, random_state=42)
    mid = n // 2
    return X[:mid], y[:mid], X[mid:], y[mid:]


def _tune(
    n: int = 200, *, sep: float = 1.0, una_clase: bool = False, **kw: Any
) -> ThresholdTuningResult:
    X, y, X_val, y_val = _datos(n, sep)
    clf = LogisticRegression(max_iter=300, random_state=0).fit(X, y)
    return calibrate_and_tune(
        base_estimator=clf,
        X_train=X,
        y_train=y,
        X_val=X_val,
        y_val=np.ones_like(y_val) if una_clase else y_val,
        **kw,
    )


def test_elige_la_fila_de_la_rejilla_con_mayor_fbeta():
    result = _tune(200, cost_fn=4.0)

    grid = result.grid
    assert len({len(columna) for columna in grid.values()}) == 1
    mejor = grid["fbeta"].index(max(grid["fbeta"]))
    assert (result.threshold, result.fbeta, result.precision, result.recall) == tuple(
        grid[columna][mejor] for columna in ("threshold", "fbeta", "precision", "recall")
    )

    # Y esas cifras son las del modelo calibrado con ese umbral, no solo las de la rejilla.
    _, _, X_val, y_val = _datos(200)
    preds = result.calibrated.predict_proba(X_val)[:, 1] >= result.threshold
    assert result.precision == pytest.approx(precision_score(y_val, preds))
    assert result.recall == pytest.approx(recall_score(y_val, preds))
    assert result.fbeta == pytest.approx(fbeta_score(y_val, preds, beta=2.0))


def test_un_falso_negativo_mas_caro_baja_el_umbral():
    iguales, caro = (_tune(300, sep=1.5, cost_fp=1.0, cost_fn=fn) for fn in (1.0, 25.0))
    assert (iguales.beta, caro.beta) == (1.0, 5.0)
    assert caro.threshold < iguales.threshold


@pytest.mark.parametrize("coste", ["cost_fp", "cost_fn"])
def test_un_coste_no_positivo_se_rechaza(coste):
    with pytest.raises(ValueError, match="deben ser positivos"):
        _tune(**{coste: 0.0})


def test_con_una_sola_clase_en_validacion_gana_el_umbral_mas_bajo():
    result = _tune(una_clase=True)
    assert result.threshold == pytest.approx(0.005)
    assert (result.recall, result.fbeta) == (1.0, 1.0)


def test_perfect_separation():
    result = _tune(300, sep=5.0)
    assert result.fbeta >= 0.9
    assert 0.0 < result.threshold < 1.0


def test_custom_method_isotonic():
    result = _tune(400, method="isotonic")
    assert result.method == "isotonic"
    assert 0.0 <= result.threshold <= 1.0
