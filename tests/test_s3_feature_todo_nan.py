"""S3.5 — el entrenamiento no puede depender de que ninguna feature llegue vacía.

``HistGradientBoostingRegressor`` puede morir con una columna numérica **entera** a
NaN, y basta con que un agregado histórico no tenga una sola observación en el corte.
Las columnas sin ningún valor se descartan **antes** del ajuste y ``predict`` recorta
la matriz igual. No se afirma aquí que sklearn lance sin la máscara: depende de su
versión, y lo que controla este proyecto es no entregarle esa columna.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pytest

from services.ml.baja_model import (
    BajaModel,
    _aplicar_mascara,
    _codificar,
    _columnas_observadas,
    _fit_quantil,
    _y_de,
)
from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS, FilaDataset

# Dos numéricas que el dataset real deja vacías con facilidad.
COLUMNAS_VACIAS = ("hhi_segmento", "plazo_dias")
_USADAS = [c for c in FEATURE_COLUMNS if c not in COLUMNAS_VACIAS]


def _fila(i: int) -> FilaDataset:
    """Fila con todas las features salvo :data:`COLUMNAS_VACIAS`, que van a None."""
    features: dict[str, Any] = dict.fromkeys(FEATURE_COLUMNS, float(i % 7) + 0.5)
    features.update(dict.fromkeys(CATEGORICAL_COLUMNS, f"c{i % 3}"))
    features.update(dict.fromkeys(COLUMNAS_VACIAS))
    return FilaDataset(
        licitacion_id=f"lic-{i}",
        fecha=f"2025-{(i % 12) + 1:02d}-10",
        features=features,
        baja=0.05 + (i % 5) / 100.0,
    )


@pytest.fixture
def filas() -> list[FilaDataset]:
    return [_fila(i) for i in range(80)]


def test_marca_como_descartadas_las_columnas_sin_ningun_valor(filas: list[FilaDataset]) -> None:
    mask, descartadas = _columnas_observadas(_codificar(filas)[0])

    assert sorted(descartadas) == sorted(COLUMNAS_VACIAS)
    assert mask == [col not in COLUMNAS_VACIAS for col in FEATURE_COLUMNS]


def test_una_sola_observacion_basta_para_conservarla(filas: list[FilaDataset]) -> None:
    """El criterio es "ningún valor", no "pocos valores": no se poda por rareza."""
    filas[0].features["hhi_segmento"] = 1234.0

    assert _columnas_observadas(_codificar(filas)[0])[1] == ["plazo_dias"]


def test_matriz_vacia_no_descarta_nada() -> None:
    mask, descartadas = _columnas_observadas(_codificar([])[0])

    assert descartadas == []
    assert all(mask)


def test_la_matriz_recortada_no_lleva_columnas_vacias_y_se_ajusta(
    filas: list[FilaDataset],
) -> None:
    completa, _ = _codificar(filas)
    assert np.isnan(completa).all(axis=0).any(), "el fixture debe tener columnas vacías"

    X = _aplicar_mascara(completa, _columnas_observadas(completa)[0])

    assert X.shape == (len(filas), len(_USADAS))
    assert not np.isnan(X).all(axis=0).any()
    categoricas = [col in CATEGORICAL_COLUMNS for col in _USADAS]
    est = _fit_quantil(0.5, X, _y_de(filas), np.ones(len(filas)), categoricas, {"max_iter": 5})
    assert est.predict(X).shape == (len(filas),)


@pytest.mark.parametrize(
    ("metadata", "n_columnas"),
    [
        ({"feature_columns_usadas": _USADAS}, len(_USADAS)),
        # Retrocompatibilidad: un .pkl anterior se sirve como antes.
        ({}, len(FEATURE_COLUMNS)),
    ],
    ids=["columnas-del-ajuste", "artefacto-antiguo"],
)
def test_predict_recorta_como_el_ajuste(
    filas: list[FilaDataset], metadata: dict[str, Any], n_columnas: int
) -> None:
    estimador = MagicMock()
    estimador.predict.side_effect = lambda X: np.full(X.shape[0], 0.1)
    modelo = BajaModel(
        modelos=dict.fromkeys((0.10, 0.50, 0.90), estimador),
        categorias={col: {"c0": 0, "c1": 1, "c2": 2} for col in CATEGORICAL_COLUMNS},
        metadata={"feature_columns": list(FEATURE_COLUMNS), **metadata},
    )

    assert len(modelo.predict(filas[:5])) == 5
    assert estimador.predict.call_args.args[0].shape == (5, n_columnas)
