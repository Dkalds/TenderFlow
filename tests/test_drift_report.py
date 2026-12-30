"""Tests for scheduler/drift_report.py — KS test, categorical drift, and F1 drop detection."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from scheduler.drift_report import _ks_test


def test_ks_test_no_drift():
    rng = np.random.default_rng(42)
    data = rng.normal(0, 1, 200)
    ref = pd.Series(data[:100])
    cur = pd.Series(data[100:])
    result = _ks_test(ref, cur)
    # `is False`, no `== False`: el flag tiene que ser un bool nativo. np.bool_
    # pasaría el `==` y reventaría luego al serializar el informe a JSON.
    assert result["drift"] is False
    assert result["p_value"] > 0.05


def test_ks_test_with_drift():
    rng = np.random.default_rng(42)
    ref = pd.Series(rng.normal(0, 1, 100))
    cur = pd.Series(rng.normal(10, 1, 100))
    result = _ks_test(ref, cur)
    assert result["drift"] is True
    assert result["p_value"] < 0.05


def test_empty_window():
    ref = pd.Series([], dtype=float)
    cur = pd.Series([], dtype=float)
    result = _ks_test(ref, cur)
    assert result["drift"] is False
    assert result.get("reason") == "insufficient_data"


# ── _json_default ─────────────────────────────────────────────────────────────


def test_json_default_convierte_escalares_y_arrays_numpy():
    """La red de seguridad del dump: sin ella un tipo NumPy tumba el paso."""
    import json

    from scheduler.drift_report import _json_default

    dumped = json.loads(
        json.dumps(
            {
                "flag": np.bool_(True),
                "entero": np.int64(7),
                "decimal": np.float64(0.5),
                "serie": np.array([1, 2]),
            },
            default=_json_default,
        )
    )

    assert dumped == {"flag": True, "entero": 7, "decimal": 0.5, "serie": [1, 2]}


def test_json_default_no_revienta_con_tipos_desconocidos():
    from scheduler.drift_report import _json_default

    assert _json_default(object()).startswith("<object object")


# ── _load_window ──────────────────────────────────────────────────────────────


class TestLoadWindow:
    """Lines 32-37: _load_window."""

    def test_load_window_with_data(self):
        from scheduler.drift_report import _load_window

        rows = [{"importe": 100, "cpv": "123"}]
        with patch("services.licitaciones.load_drift_window", return_value=rows):
            df = _load_window(7)
        assert len(df) == 1

    def test_load_window_empty(self):
        from scheduler.drift_report import _load_window

        with patch("services.licitaciones.load_drift_window", return_value=[]):
            df = _load_window(7)
        assert df.empty


# ── _ks_test — casos adicionales ──────────────────────────────────────────────


class TestKsTest:
    """Lines 57-107 (partial): _ks_test."""

    def test_ks_test_insufficient_data(self):
        from scheduler.drift_report import _ks_test

        ref = pd.Series([1, 2, 3])
        cur = pd.Series([1, 2])
        result = _ks_test(ref, cur)
        assert result["reason"] == "insufficient_data"
        assert result["drift"] is False


# ── _prediction_drift ─────────────────────────────────────────────────────────


class TestPredictionDrift:
    """Lines 57-107: _prediction_drift."""

    def test_prediction_drift_sufficient_data(self):
        from scheduler.drift_report import _prediction_drift

        recent = [0.8, 0.7, 0.6, 0.9, 0.5]
        previous = [0.3, 0.4, 0.2, 0.5, 0.6]
        with patch("db.monitorizacion.ml_proba_por_ventana", return_value=(recent, previous)):
            result = _prediction_drift()
        assert "ks_statistic" in result
        assert result["n_recent"] == 5
        assert result["n_previous"] == 5
        # `is False`, no `== False`: aquí el flag sale de comparar un np.float64
        # con el alfa, así que sin el bool() explícito sería np.bool_ y luego
        # json.dumps reventaría (p=0.357 con estos datos → sin drift).
        assert result["drift_detected"] is False

    def test_prediction_drift_insufficient_data(self):
        from scheduler.drift_report import _prediction_drift

        with patch("db.monitorizacion.ml_proba_por_ventana", return_value=([0.5], [0.3])):
            result = _prediction_drift()
        assert result["reason"] == "insufficient_data"

    def test_prediction_drift_query_error(self):
        from scheduler.drift_report import _prediction_drift

        with patch("db.monitorizacion.ml_proba_por_ventana", side_effect=Exception("db error")):
            result = _prediction_drift()
        assert result["drift_detected"] is False
        assert "error" in result


# ── run_drift_report ───────────────────────────────────────────────────────────


class TestRunDriftReport:
    """Lines 120-219: run_drift_report."""

    def test_run_drift_report_empty_data(self):
        from scheduler.drift_report import run_drift_report

        with patch("scheduler.drift_report._load_window", return_value=pd.DataFrame()):
            with patch("scheduler.drift_report._REPORTS_DIR") as mock_dir:
                mock_dir.mkdir = MagicMock()
                result = run_drift_report()
        assert result["skipped"] is True

    def test_run_drift_report_with_data(self, tmp_path):
        """El informe se serializa a JSON sin mockear scipy.

        Regresión (2026-08): ``pval < _KS_ALPHA`` sobre un ``np.float64``
        devuelve ``np.bool_``, que ``json.dumps`` rechaza — y con NumPy 2 el
        mensaje es "Object of type bool is not JSON serializable", que
        despista porque ``np.bool_.__name__`` ES "bool". El paso
        ``drift_checks`` moría así en cada pasada de la pipeline diaria, en
        silencio: el run salía verde y ni el informe ni el monitor de PSI/F1
        llegaban a generarse. Este test mockeaba
        ``_ks_test`` y ``chi2_contingency`` para devolver tipos nativos, que
        es exactamente lo que ocultaba el bug: ahora corre el camino real.
        """
        import json

        from scheduler.drift_report import run_drift_report

        np.random.seed(42)
        df_ref = pd.DataFrame(
            {
                "importe": [float(x) for x in np.random.normal(1000, 100, 50)],
                "ccaa": ["Madrid"] * 25 + ["Barcelona"] * 25,
            }
        )
        df_cur = pd.DataFrame(
            {
                "importe": [float(x) for x in np.random.normal(1000, 100, 20)],
                "ccaa": ["Madrid"] * 10 + ["Barcelona"] * 10,
            }
        )

        def mock_load(days, offset_days=0):
            return df_ref if offset_days > 0 else df_cur

        # >=5 filas por ventana para que _prediction_drift recorra la rama del
        # KS real (la de `bool(pval < _KS_ALPHA)`) y no la de insufficient_data,
        # que devuelve un False literal escrito a mano y no probaría nada.
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchall.side_effect = [
            [(0.90,), (0.92,), (0.88,), (0.95,), (0.91,), (0.93,)],
            [(0.10,), (0.12,), (0.08,), (0.15,), (0.11,), (0.09,)],
        ]
        mock_connect = MagicMock()
        mock_connect.__enter__ = MagicMock(return_value=mock_conn)
        mock_connect.__exit__ = MagicMock(return_value=False)

        with patch("scheduler.drift_report._load_window", side_effect=mock_load):
            with patch("scheduler.drift_report._REPORTS_DIR", tmp_path):
                with patch("db.monitorizacion.connect_read", return_value=mock_connect):
                    result = run_drift_report()

        # KS real sobre 'importe' y chi² real sobre 'ccaa'. `is`, no `==`:
        # np.bool_ no es subclase de bool, así que la identidad lo caza.
        assert {"importe", "ccaa"} <= set(result["columns"])
        for col, valores in result["columns"].items():
            assert isinstance(valores["drift"], bool), f"{col}: {type(valores['drift'])}"
        # chi² de [[25,25],[10,10]] es exactamente p=1.0 → sin drift.
        assert result["columns"]["ccaa"]["drift"] is False
        # Ventanas de ml_proba bien separadas (0.9x vs 0.1x) → KS con p≈0.002.
        assert result["prediction_drift"]["drift_detected"] is True
        assert result["drift_detected"] is True

        # El fichero existe y es JSON válido: la serialización es el paso que fallaba.
        guardado = json.loads(Path(result["json_path"]).read_text(encoding="utf-8"))
        assert guardado["ref_n"] == 50 and guardado["cur_n"] == 20

    def test_un_cambio_de_reparto_por_ccaa_es_drift(self, tmp_path):
        from scheduler.drift_report import run_drift_report

        def _ventana(madrid: int, galicia: int) -> pd.DataFrame:
            return pd.DataFrame({"ccaa": ["Madrid"] * madrid + ["Galicia"] * galicia})

        def _load(days, offset_days=0):
            return _ventana(100, 10) if offset_days > 0 else _ventana(10, 100)

        sin_drift = {"drift_detected": False, "n_recent": 0, "n_previous": 0}
        with (
            patch("scheduler.drift_report._load_window", side_effect=_load),
            patch("scheduler.drift_report._REPORTS_DIR", tmp_path),
            patch("scheduler.drift_report._prediction_drift", return_value=sin_drift),
        ):
            result = run_drift_report()

        assert result["columns"]["ccaa"]["drift"] is True
        assert result["drift_detected"] is True


# ── compute_f1_drop ────────────────────────────────────────────────────────────


class TestComputeF1Drop:
    """Lines 255-257, 267, 281-283, 295-297, 311-313."""

    def test_import_error(self):
        from scheduler.drift_report import compute_f1_drop

        with (
            patch("db.model_registry.get_active") as get_active,
            patch.dict("sys.modules", {"sklearn": None, "sklearn.metrics": None}),
        ):
            assert compute_f1_drop() == 0.0

        get_active.assert_not_called()

    def test_no_active_model(self):
        from scheduler.drift_report import compute_f1_drop

        with patch("db.model_registry.get_active", return_value=None):
            with patch("db.repositories.feedback.connect"):
                with patch("services.ml.sap_classifier.SAPClassifier"):
                    result = compute_f1_drop()
        assert result == 0.0

    def _caida_f1(
        self, conexion: MagicMock, clf_cls: MagicMock, *, min_labelled: int = 5
    ) -> tuple[float, MagicMock]:
        """``compute_f1_drop`` con referencia humana; devuelve también el resolutor."""
        from scheduler.drift_report import compute_f1_drop

        with (
            patch(
                "db.model_registry.get_active",
                return_value={"metrics": {"golden_holdout_f1": 0.9}, "path": "model.pkl"},
            ),
            patch("db.repositories.feedback.connect", return_value=conexion),
            patch("services.ml.sap_classifier.SAPClassifier", clf_cls),
            patch(
                "services.ml.model_artifacts.resolve_active_artifact",
                return_value=Path("resuelto.pkl"),
            ) as resolver,
        ):
            return compute_f1_drop(min_labelled=min_labelled), resolver

    def test_query_failed(self):
        conexion = self._filas_y_conexion()
        execute = conexion.__enter__.return_value.execute
        execute.side_effect = Exception("db error")

        caida, resolver = self._caida_f1(conexion, MagicMock())

        assert caida == 0.0
        execute.assert_called_once()
        resolver.assert_not_called()

    def test_insufficient_labelled(self):
        """Con 25 etiquetas y un mínimo de 26 no se llega a buscar el modelo."""
        conexion = self._filas_y_conexion()

        caida, resolver = self._caida_f1(conexion, MagicMock(), min_labelled=26)

        assert caida == 0.0
        conexion.__enter__.return_value.execute.assert_called_once()
        resolver.assert_not_called()

    def test_load_model_failed(self):
        clf_cls = MagicMock()
        clf_cls.load.side_effect = Exception("model not found")

        caida, _ = self._caida_f1(self._filas_y_conexion(), clf_cls)

        assert caida == 0.0
        clf_cls.load.assert_called_once()

    def test_predict_failed(self):
        clf_cls = MagicMock()
        clf_cls.load.return_value.predict.side_effect = Exception("predict error")

        caida, _ = self._caida_f1(self._filas_y_conexion(), clf_cls)

        assert caida == 0.0
        clf_cls.load.return_value.predict.assert_called_once()

    def test_successful_f1_drop(self):
        from scheduler.drift_report import compute_f1_drop

        mock_connect = MagicMock()
        mock_conn = MagicMock()
        rows = [("exp", 1, "titulo", "desc", "cpv", 100)] * 25
        mock_conn.execute.return_value.fetchall.return_value = rows
        mock_connect.__enter__ = MagicMock(return_value=mock_conn)
        mock_connect.__exit__ = MagicMock(return_value=False)

        mock_clf = MagicMock()
        # predict returns (label, proba) — all predict 0 while true is 1 → low F1
        mock_clf.predict.return_value = (0, 0.3)
        mock_clf_cls = MagicMock()
        mock_clf_cls.load.return_value = mock_clf

        # La referencia es ``golden_holdout_f1`` (etiquetas humanas), no el
        # ``f1`` del test split: ese se mide contra etiquetas derivadas de
        # keywords y compararlo con feedback humano no es una comparación.
        with patch(
            "db.model_registry.get_active",
            return_value={
                "metrics": {"f1": 0.9, "golden_holdout_f1": 0.9},
                "path": "model.pkl",
            },
        ):
            with patch("db.repositories.feedback.connect", return_value=mock_connect):
                with patch("services.ml.sap_classifier.SAPClassifier", mock_clf_cls):
                    with patch(
                        "services.ml.model_artifacts.resolve_active_artifact",
                        return_value=Path("resuelto.pkl"),
                    ):
                        result = compute_f1_drop(min_labelled=5)
        # Falla todas las predicciones: la caída es relativa (1.0), no absoluta (0.9).
        assert result == pytest.approx(1.0)

    def _filas_y_conexion(self) -> MagicMock:
        mock_connect = MagicMock()
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchall.return_value = [
            ("exp", 1, "titulo", "desc", "cpv", 100)
        ] * 25
        mock_connect.__enter__ = MagicMock(return_value=mock_conn)
        mock_connect.__exit__ = MagicMock(return_value=False)
        return mock_connect

    def test_carga_el_artefacto_resuelto_no_el_path_del_registro(self):
        """El ``path`` del registro es la ruta del runner que entrenó la versión:
        en otro runner no existe. Se carga lo que resuelve
        ``resolve_active_artifact`` (verificado por sha256)."""
        from scheduler.drift_report import compute_f1_drop

        mock_clf_cls = MagicMock()
        mock_clf_cls.load.return_value.predict.return_value = (1, 0.9)
        resuelto = Path("cache") / "sap_classifier-abc123.pkl"

        with patch(
            "db.model_registry.get_active",
            return_value={
                "metrics": {"golden_holdout_f1": 0.9},
                "path": "/home/runner/work/data/models/sap_classifier-abc123.pkl",
            },
        ):
            with patch("db.repositories.feedback.connect", return_value=self._filas_y_conexion()):
                with patch("services.ml.sap_classifier.SAPClassifier", mock_clf_cls):
                    with patch(
                        "services.ml.model_artifacts.resolve_active_artifact",
                        return_value=resuelto,
                    ) as resolver:
                        compute_f1_drop(min_labelled=5)

        resolver.assert_called_once_with("sap_classifier")
        mock_clf_cls.load.assert_called_once_with(resuelto)

    def test_artefacto_irresoluble_devuelve_cero_sin_cargar(self):
        from scheduler.drift_report import compute_f1_drop

        mock_clf_cls = MagicMock()

        with patch(
            "db.model_registry.get_active",
            return_value={"metrics": {"golden_holdout_f1": 0.9}, "path": "model.pkl"},
        ):
            with patch("db.repositories.feedback.connect", return_value=self._filas_y_conexion()):
                with patch("services.ml.sap_classifier.SAPClassifier", mock_clf_cls):
                    with patch(
                        "services.ml.model_artifacts.resolve_active_artifact",
                        return_value=None,
                    ):
                        result = compute_f1_drop(min_labelled=5)

        assert result == 0.0
        mock_clf_cls.load.assert_not_called()

    def test_entre_revisiones_del_mismo_instante_cuenta_la_ultima_insertada(self, tmp_db):
        """El desempate; la revisión más reciente, en ``test_monitorizacion_sql.py``."""
        from db.database import connect
        from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository

        instante = "2026-06-01T10:00:00+00:00"
        with connect() as c:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
                "VALUES ('E1', 'titulo', %s)",
                (instante,),
            )
            for relevante in (1, 0):
                c.execute(
                    "INSERT INTO ml_feedback (expediente, relevante, nota, source, created_at) "
                    "VALUES ('E1', %s, '', %s, %s)",
                    (relevante, FUENTE_REVISION_TI, instante),
                )

        filas = FeedbackRepository().revision_ti_desde("2026-01-01T00:00:00+00:00")

        assert [(f[0], f[1]) for f in filas] == [("E1", 0)]

    def test_sin_referencia_humana_no_alerta(self):
        """Una versión registrada antes del gate unificado no dispara alertas.

        Antes se comparaba el ``f1`` del test split (etiquetas de keywords)
        contra el F1 sobre feedback humano: la diferencia entre ambas
        poblaciones es estructural, así que el umbral de aviso al 3% saltaba
        (o no) por motivos ajenos al modelo.
        """
        from scheduler.drift_report import compute_f1_drop

        with (
            patch(
                "db.model_registry.get_active",
                return_value={"metrics": {"f1": 0.9}, "path": "model.pkl"},
            ),
            patch("db.repositories.feedback.connect") as consulta,
        ):
            assert compute_f1_drop(min_labelled=5) == 0.0

        consulta.assert_not_called()
