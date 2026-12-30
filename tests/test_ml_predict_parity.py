"""``predict`` y ``predict_proba`` tienen que dar la misma probabilidad.

El modelo se entrena con los tokens estructurales que inyecta ``_augment_text``.
Si un camino los omite, la cola de etiquetado se ordena sin las señales más
discriminantes y contradice el ``ml_proba`` guardado para la misma licitación.
"""

from __future__ import annotations

import itertools

import pandas as pd
import pytest

from services.ml.sap_classifier import SAPClassifier

_SAP = "Implantacion de SAP S/4HANA modulo financiero"
_NO_SAP = "Suministro de material de oficina para dependencias"
_VARIANTES = ["central", "autonomico", "provincial", "municipal", "consorcio", "portuario"]


@pytest.fixture(scope="module")
def clasificador() -> SAPClassifier:
    """Un clasificador realmente entrenado sobre un histórico sintético."""
    # Son 216 combinaciones: las últimas 24 filas repiten texto a los dos lados del corte.
    variantes = itertools.cycle(itertools.product(_VARIANTES, repeat=3))
    df = pd.DataFrame(
        {
            "titulo": f"{_NO_SAP if i % 3 else _SAP} {' '.join(variante)}",
            "descripcion": "",
            "raw_keywords": None if i % 3 else "SAP",
            "cpv": "30000000" if i % 3 else "72000000",
            "importe": 250_000.0,
        }
        for i, variante in enumerate(itertools.islice(variantes, 240))
    )
    df["fecha_publicacion"] = pd.date_range("2024-01-01", periods=len(df)).strftime("%Y-%m-%d")
    clf = SAPClassifier()
    metrics = clf.train(df)
    assert "error" not in metrics, metrics
    return clf


def test_predict_proba_sin_textos_devuelve_la_matriz_vacia(clasificador) -> None:
    """sklearn rechaza una lista vacía; la cola de etiquetado puede llegar así."""
    assert clasificador.predict_proba([]).shape == (0, 2)


_ERP = "Servicio de soporte del ERP corporativo"


@pytest.mark.parametrize(
    ("texto", "cpv", "importe"),
    [
        (_ERP, "72000000", 500_000.0),
        ("Suministro de sillas de oficina", "39000000", 12_000.0),
        ("Migracion de entorno HANA de gestion economica", "48000000", 1_500_000.0),
    ],
    ids=["erp", "sillas", "hana"],
)
def test_los_dos_caminos_dan_la_misma_probabilidad(clasificador, texto, cpv, importe) -> None:
    _es_sap, proba = clasificador.predict(texto, cpv=cpv, importe=importe)
    matriz = clasificador.predict_proba([texto], cpvs=[cpv], importes=[importe])

    assert matriz[0][1] == pytest.approx(proba, abs=1e-9)


def test_los_tokens_estructurales_cambian_la_probabilidad(clasificador) -> None:
    """Si pasar el CPV no cambiara nada, el test de paridad sería vacío."""
    sin_cpv = clasificador.predict_proba([_ERP])[0][1]
    con_cpv = clasificador.predict_proba([_ERP], cpvs=["72000000"])[0][1]
    assert sin_cpv != pytest.approx(con_cpv, abs=1e-6)
