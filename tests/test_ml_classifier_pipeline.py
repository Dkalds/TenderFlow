"""Pipeline de los clasificadores: tokens estructurales, pesos PU y calibración única."""

from __future__ import annotations

import pandas as pd
import pytest
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression

from config import settings
from services.ml.classifier_pipeline import (
    _augment_text,
    _make_pipeline_with_embeddings,
    build_dataset_rows,
)
from services.ml.sap_classifier import SAPClassifier


@pytest.mark.parametrize(
    ("extras", "tokens"),
    [
        ({"cpv": "72263000"}, {"CPV_TI"}),
        ({"cpv": "39000000"}, {"CPV_NO_TI"}),
        ({"importe": 5e3}, {"IMPORTE_XS"}),
        ({"importe": 5e4}, {"IMPORTE_S"}),
        ({"importe": 5e5}, {"IMPORTE_M"}),
        ({"importe": 5e6}, {"IMPORTE_L"}),
        ({"importe": 5e7}, {"IMPORTE_XL"}),
        # El bucket fino distingue dentro del mismo rango grueso.
        ({"importe": 120_000}, {"IMPORTE_M", "IMP_51"}),
        ({"importe": 150_000}, {"IMPORTE_M", "IMP_52"}),
        ({"importe": 900_000}, {"IMPORTE_M", "IMP_60"}),
    ],
)
def test_augment_text_anade_los_tokens_estructurales(extras, tokens) -> None:
    assert tokens <= set(_augment_text("texto", **extras).split())


def test_augment_text_sin_extras_no_toca_el_texto() -> None:
    assert _augment_text("texto original", importe=None, organo=None) == "texto original"


def _token_organo(organo: str, texto: str = "x") -> str:
    # Va repetido para que pese más.
    [token] = {t for t in _augment_text(texto, organo=organo).split() if t.startswith("ORG_")}
    return token


def test_el_token_de_organo_es_estable_y_distingue_organos() -> None:
    assert _token_organo("Diputación Provincial") == _token_organo(
        "diputacion  provincial", "otro texto"
    )
    assert _token_organo("Ayuntamiento de Madrid") != _token_organo("Generalitat de Catalunya")


def test_pesos_pu_y_organo_apagado(monkeypatch) -> None:
    """Un negativo con CPV TI es ambiguo (SAP sin keyword): pesa la mitad."""
    monkeypatch.setattr(settings, "ML_USE_ORGANO_FEATURE", False)
    casos = [
        ("Implantacion SAP", "SAP", "72000000", 10),
        ("Obra de reforma", None, "45000000", 10),
        ("Suministro software", None, "48000000", 5),
    ]
    filas = build_dataset_rows(
        pd.DataFrame(
            {
                "titulo": f"{titulo} {i}",
                "descripcion": "descripcion",
                "raw_keywords": keywords,
                "cpv": cpv,
                "organo_contratacion": "Ayuntamiento X",
            }
            for titulo, keywords, cpv, n in casos
            for i in range(n)
        )
    )
    pesos = {
        (titulo, fila.label, fila.weight)
        for fila in filas
        for titulo, *_ in casos
        if titulo.lower() in fila.text.lower()
    }
    assert pesos == {
        ("Implantacion SAP", 1, 1.0),
        ("Obra de reforma", 0, 1.0),
        ("Suministro software", 0, 0.5),
    }
    assert all("ORG_" not in fila.text for fila in filas)


# Doble calibración: el pipeline calibra por dentro salvo que lo haga la capa externa


@pytest.mark.parametrize(
    ("externa", "paso"), [(False, CalibratedClassifierCV), (True, LogisticRegression)]
)
def test_sap_classifier_no_calibra_dos_veces(monkeypatch, externa, paso) -> None:
    monkeypatch.setattr(settings, "ML_USE_CALIBRATION", externa)
    assert isinstance(SAPClassifier().pipeline.named_steps["clf"], paso)


@pytest.mark.parametrize("calibrar", [True, False])
def test_el_pipeline_con_embeddings_respeta_calibrate(calibrar) -> None:
    clf = _make_pipeline_with_embeddings(calibrate=calibrar).named_steps["clf"]
    assert isinstance(clf, CalibratedClassifierCV) is calibrar
