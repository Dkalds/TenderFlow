"""``scheduler/drift_report.py``: KS, chi², informe y caída de F1."""

from __future__ import annotations

import json
import sys
from operator import attrgetter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from scheduler import drift_report
from scheduler.drift_report import (
    _json_default,
    _ks_test,
    _load_window,
    _prediction_drift,
    compute_f1_drop,
    run_drift_report,
)

# El flag de drift se compara con `is`, no con `==`: np.bool_ pasaría el `==` y
# reventaría luego al serializar el informe a JSON.


@pytest.mark.parametrize(("media", "drift"), [(0, False), (10, True)])
def test_ks_test(media, drift):
    rng = np.random.default_rng(42)
    result = _ks_test(pd.Series(rng.normal(0, 1, 100)), pd.Series(rng.normal(media, 1, 100)))
    assert result["drift"] is drift
    assert (result["p_value"] < 0.05) is drift
    assert result["statistic"] > 0


@pytest.mark.parametrize(("ref", "cur"), [([], []), ([1, 2, 3], [1, 2])], ids=["vacia", "corta"])
def test_ks_test_sin_datos_suficientes(ref, cur):
    result = _ks_test(pd.Series(ref, dtype=float), pd.Series(cur, dtype=float))
    assert result["drift"] is False
    assert result["reason"] == "insufficient_data"


def test_json_default_convierte_escalares_y_arrays_numpy():
    """La red de seguridad del dump: sin ella un tipo NumPy tumba el paso."""
    datos = {
        "flag": np.bool_(True),
        "entero": np.int64(7),
        "decimal": np.float64(0.5),
        "serie": np.array([1, 2]),
    }
    dumped = json.loads(json.dumps(datos, default=_json_default))

    assert dumped == {"flag": True, "entero": 7, "decimal": 0.5, "serie": [1, 2]}
    assert _json_default(object()).startswith("<object object")


@pytest.mark.parametrize("filas", [[], [{"importe": 100, "cpv": "123"}]], ids=["vacia", "una"])
def test_load_window(monkeypatch, filas):
    monkeypatch.setattr("services.licitaciones.load_drift_window", lambda *_a: filas)
    assert len(_load_window(7)) == len(filas)


def _ventanas_proba(monkeypatch, **kwargs):
    monkeypatch.setattr("db.monitorizacion.ml_proba_por_ventana", MagicMock(**kwargs))


def test_prediction_drift_sin_drift(monkeypatch):
    # p=0.357 con estos datos.
    _ventanas_proba(
        monkeypatch, return_value=([0.8, 0.7, 0.6, 0.9, 0.5], [0.3, 0.4, 0.2, 0.5, 0.6])
    )
    result = _prediction_drift()
    assert result["drift_detected"] is False
    assert "ks_statistic" in result
    assert (result["n_recent"], result["n_previous"]) == (5, 5)


@pytest.mark.parametrize(
    ("consulta", "clave", "valor"),
    [
        ({"return_value": ([0.5], [0.3])}, "reason", "insufficient_data"),
        ({"side_effect": Exception("db error")}, "error", "db error"),
    ],
    ids=["pocos_datos", "falla_la_consulta"],
)
def test_prediction_drift_que_no_puede_medirse(monkeypatch, consulta, clave, valor):
    _ventanas_proba(monkeypatch, **consulta)
    result = _prediction_drift()
    assert result["drift_detected"] is False
    assert result[clave] == valor


def test_run_drift_report_sin_datos_se_salta(monkeypatch):
    monkeypatch.setattr(drift_report, "_load_window", lambda *_a, **_kw: pd.DataFrame())
    assert run_drift_report()["skipped"] is True


def test_run_drift_report_con_datos_se_serializa(monkeypatch, tmp_path):
    """Con scipy real: los flags mockeados con tipos nativos ocultaban un ``np.bool_``."""
    rng = np.random.default_rng(42)
    ref, cur = (
        pd.DataFrame(
            {"importe": rng.normal(1000, 100, 2 * n), "ccaa": ["Madrid"] * n + ["Barcelona"] * n}
        )
        for n in (25, 10)
    )
    monkeypatch.setattr(
        drift_report, "_load_window", lambda _dias, offset_days=0: ref if offset_days else cur
    )
    monkeypatch.setattr(drift_report, "_REPORTS_DIR", tmp_path)
    # >=5 filas por ventana, para no caer en el False literal de insufficient_data.
    _ventanas_proba(
        monkeypatch,
        return_value=([0.90, 0.92, 0.88, 0.95, 0.91, 0.93], [0.10, 0.12, 0.08, 0.15, 0.11, 0.09]),
    )

    result = run_drift_report()

    assert set(result["columns"]) == {"importe", "ccaa"}
    assert isinstance(result["columns"]["importe"]["drift"], bool)
    # chi² de [[25,25],[10,10]] es exactamente p=1.0.
    assert result["columns"]["ccaa"]["drift"] is False
    # Ventanas de ml_proba bien separadas: p≈0.002.
    assert result["prediction_drift"]["drift_detected"] is True
    assert result["drift_detected"] is True

    guardado = json.loads(Path(result["json_path"]).read_text(encoding="utf-8"))
    assert (guardado["ref_n"], guardado["cur_n"]) == (50, 20)


def test_un_cambio_de_reparto_por_ccaa_es_drift(monkeypatch, tmp_path):
    def ventana(_dias, offset_days=0):
        madrid, galicia = (100, 10) if offset_days else (10, 100)
        return pd.DataFrame({"ccaa": ["Madrid"] * madrid + ["Galicia"] * galicia})

    monkeypatch.setattr(drift_report, "_load_window", ventana)
    monkeypatch.setattr(drift_report, "_REPORTS_DIR", tmp_path)
    _ventanas_proba(monkeypatch, return_value=([], []))

    result = run_drift_report()

    assert result["columns"]["ccaa"]["drift"] is True
    assert result["prediction_drift"]["drift_detected"] is False
    assert result["drift_detected"] is True


@pytest.fixture()
def f1(monkeypatch):
    """Modelo activo con referencia humana, 25 revisiones positivas y un clasificador
    que las falla todas; cada test cambia la pieza que prueba."""
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchall.return_value = [
        ("exp", 1, "titulo", "desc", "cpv", 100)
    ] * 25
    clasificador = MagicMock()
    clasificador.load.return_value.predict.return_value = (0, 0.3)
    dobles = SimpleNamespace(
        activo=MagicMock(return_value={"metrics": {"golden_holdout_f1": 0.9}, "path": "x.pkl"}),
        conn=conn,
        clasificador=clasificador,
        resolver=MagicMock(return_value=Path("cache/sap_classifier-abc123.pkl")),
        log=MagicMock(),
    )
    monkeypatch.setattr("db.model_registry.get_active", dobles.activo)
    monkeypatch.setattr("db.repositories.feedback.connect", lambda: conn)
    monkeypatch.setattr("services.ml.sap_classifier.SAPClassifier", clasificador)
    monkeypatch.setattr("services.ml.model_artifacts.resolve_active_artifact", dobles.resolver)
    monkeypatch.setattr(drift_report, "log", dobles.log)
    return dobles


def test_caida_de_f1_con_el_artefacto_resuelto(f1):
    """Se carga lo que resuelve ``resolve_active_artifact``: el ``path`` del registro es
    la ruta del runner que entrenó, que en otro no existe."""
    assert compute_f1_drop(min_labelled=5) == 1.0
    f1.resolver.assert_called_once_with("sap_classifier")
    f1.clasificador.load.assert_called_once_with(f1.resolver.return_value)


_FALLA = {"side_effect": Exception("x")}


@pytest.mark.parametrize(
    ("pieza", "cambio", "evento"),
    [
        ("activo", {"return_value": None}, "no_active_model"),
        ("activo", {"return_value": {"metrics": {}}}, "sin_referencia_humana"),
        # El `f1` del test split va contra etiquetas de keywords: no es comparable.
        ("activo", {"return_value": {"metrics": {"f1": 0.9}}}, "sin_referencia_humana"),
        ("conn.execute", _FALLA, "query_failed"),
        ("conn.execute.return_value.fetchall", {"return_value": [()] * 4}, "insufficient_data"),
        ("resolver", {"return_value": None}, "artefacto_irresoluble"),
        ("clasificador.load", _FALLA, "load_failed"),
        ("clasificador.load.return_value.predict", _FALLA, "predict_failed"),
    ],
)
def test_sin_poder_medir_la_caida_es_cero(f1, pieza, cambio, evento):
    attrgetter(pieza)(f1).configure_mock(**cambio)
    assert compute_f1_drop(min_labelled=5) == 0.0
    # Todos los casos devuelven 0.0: el evento dice que se llegó al que toca.
    assert [ll.args[0] for ll in f1.log.method_calls] == [f"compute_f1_drop_{evento}"]
    assert f1.clasificador.load.called is (evento in {"load_failed", "predict_failed"})


def test_sin_sklearn_la_caida_es_cero(f1, monkeypatch):
    monkeypatch.setitem(sys.modules, "sklearn.metrics", None)
    assert compute_f1_drop(min_labelled=5) == 0.0
    f1.activo.assert_not_called()
