"""Calibración y umbral óptimo de ``services/threshold_tuning.py``."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from sklearn.datasets import make_classification
from sklearn.linear_model import LogisticRegression

from services.threshold_tuning import ThresholdTuningResult, calibrate_and_tune


def _tune(n: int = 200, *, sep: float = 1.0, una_clase: bool = False, **kw: Any) -> Any:
    X, y = make_classification(n_samples=n, n_features=10, class_sep=sep, random_state=42)
    mid = n // 2
    y_val = np.ones(n - mid, dtype=int) if una_clase else y[mid:]
    clf = LogisticRegression(max_iter=300, random_state=0).fit(X[:mid], y[:mid])
    return calibrate_and_tune(
        base_estimator=clf, X_train=X[:mid], y_train=y[:mid], X_val=X[mid:], y_val=y_val, **kw
    )


@pytest.mark.parametrize(
    ("n", "kw"),
    [
        (200, {"cost_fn": 0.1}),
        (200, {"cost_fn": 1.0}),
        (200, {"cost_fn": 10.0}),
        (200, {"cost_fn": 100.0}),
        (400, {"method": "isotonic"}),
        (200, {"una_clase": True}),
    ],
    ids=["fn_0.1", "fn_1", "fn_10", "fn_100", "isotonic", "validacion_de_una_sola_clase"],
)
def test_umbral_metricas_y_malla_en_rango(n, kw):
    result = _tune(n, **kw)

    assert isinstance(result, ThresholdTuningResult)
    assert all(0.0 <= v <= 1.0 for v in (result.threshold, result.precision, result.recall))
    assert result.method == kw.get("method", "sigmoid")
    puntos = len(result.grid["threshold"])
    assert puntos > 0
    assert {len(result.grid[k]) for k in ("fbeta", "precision", "recall")} == {puntos}


def test_un_falso_negativo_mas_caro_no_sube_el_umbral():
    igual, recall = (_tune(300, sep=1.5, cost_fp=1.0, cost_fn=fn) for fn in (1.0, 25.0))
    assert recall.threshold <= igual.threshold


def test_perfect_separation():
    result = _tune(300, sep=5.0)
    assert result.fbeta >= 0.9
    assert 0.0 < result.threshold < 1.0
