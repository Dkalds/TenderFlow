"""Unit tests para el clasificador multi-tecnología (TechnologyClassifier)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")

from config.keywords import TECH_LABELS
from services.ml.classifier_pipeline import (
    _build_multilabel_dataset,
    _keyword_fallback_score,
    _parse_tecnologia_csv,
)
from services.ml.tech_classifier import (
    _TIER_FRAGILE,
    _TIER_ML_READY,
    _TIER_RULES,
    TechnologyClassifier,
)

# ── Helpers de bajo nivel ──────────────────────────────────────────────────


class TestParseTecnologiaCsv:
    def test_none_returns_empty(self):
        assert _parse_tecnologia_csv(None) == []

    def test_empty_string_returns_empty(self):
        assert _parse_tecnologia_csv("") == []
        assert _parse_tecnologia_csv("   ") == []

    def test_single_label(self):
        assert _parse_tecnologia_csv("SAP") == ["SAP"]

    def test_multiple_labels(self):
        result = _parse_tecnologia_csv("SAP,ORACLE,SALESFORCE")
        assert set(result) == {"SAP", "ORACLE", "SALESFORCE"}

    def test_normalises_whitespace_and_case(self):
        result = _parse_tecnologia_csv(" sap , Oracle ,salesforce ")
        assert set(result) == {"SAP", "ORACLE", "SALESFORCE"}

    def test_drops_unknown_labels(self):
        result = _parse_tecnologia_csv("SAP,FOO,ORACLE")
        # FOO no está en TECH_LABELS → debe descartarse
        assert "FOO" not in result
        assert "SAP" in result and "ORACLE" in result


class TestBuildMultilabelDataset:
    def test_shape_matches_labels(self):
        df = pd.DataFrame(
            {
                "titulo": ["t1", "t2", "t3"],
                "descripcion": ["d1", "d2", "d3"],
                "tecnologia": ["SAP", "SAP,ORACLE", "SALESFORCE"],
            }
        )
        texts, y, positives = _build_multilabel_dataset(df, TECH_LABELS)
        assert len(texts) == 3
        assert y.shape == (3, len(TECH_LABELS))
        assert len(positives) == len(TECH_LABELS)

    def test_multilabel_assignment(self):
        df = pd.DataFrame(
            {
                "titulo": ["a", "b"],
                "descripcion": ["x", "y"],
                "tecnologia": ["SAP,ORACLE", "SAP"],
            }
        )
        _, y, positives = _build_multilabel_dataset(df, TECH_LABELS)
        sap_idx = TECH_LABELS.index("SAP")
        oracle_idx = TECH_LABELS.index("ORACLE")
        assert y[:, sap_idx].sum() == 2
        assert y[:, oracle_idx].sum() == 1
        assert positives[sap_idx] == 2
        assert positives[oracle_idx] == 1


class TestKeywordFallbackScore:
    def test_match_returns_positive(self):
        score = _keyword_fallback_score("Implantación de SAP S/4HANA", ["sap", "s/4hana"])
        assert score > 0.0

    def test_no_match_returns_zero(self):
        score = _keyword_fallback_score("contrato de limpieza", ["sap", "s/4hana"])
        assert score == 0.0

    def test_empty_text_returns_zero(self):
        assert _keyword_fallback_score("", ["sap"]) == 0.0


# ── TechnologyClassifier (entrenamiento ligero) ─────────────────────────────


def _make_synthetic_df() -> pd.DataFrame:
    """Genera un dataset sintético desbalanceado para validar los 3 tiers.

    Usa vocabulario variado para evitar que las probabilidades calibradas
    se agrupen en un rango estrecho y produzcan thresholds sobreajustados.
    """
    rows: list[dict[str, str]] = []

    # SAP: 60 positivos → ml_ready (>= ML_TECH_MIN_POS_READY=50)
    sap_templates = [
        ("SAP S/4HANA migración módulo finanzas", "implantación abap fiori"),
        ("Consultoría SAP ERP recursos humanos", "soporte sap hcm netweaver"),
        ("Licencias SAP plataforma analítica", "sap bw business objects"),
        ("Migración SAP módulo logística", "sap mm sd transporte"),
        ("SAP integración sistemas corporativos", "sap pi po middleware"),
        ("Desarrollo ABAP SAP a medida", "fiori launchpad ui5 netweaver"),
        ("SAP SuccessFactors gestión talento", "rrhh nóminas formación"),
        ("Soporte SAP basis administración", "sap solution manager solman"),
        ("SAP Ariba aprovisionamiento digital", "compras contratos proveedores"),
        ("SAP Analytics Cloud informes", "sac dashboard kpi cuadro mando"),
        ("SAP BTP cloud nativo", "business technology platform apis"),
        ("Actualización SAP ECC a S/4HANA", "upgrade migración datos legacy"),
    ]
    for i in range(60):
        t = sap_templates[i % len(sap_templates)]
        rows.append(
            {
                "titulo": f"{t[0]} {i}",
                "descripcion": t[1],
                "tecnologia": "SAP",
            }
        )
    # SALESFORCE: 25 positivos → fragile (entre 20 y 50)
    sf_templates = [
        ("Salesforce CRM implantación", "sales cloud service cloud"),
        ("Salesforce Einstein analytics", "apex visualforce lightning"),
        ("Salesforce Marketing Cloud campaña", "pardot automatización email"),
        ("Salesforce integración MuleSoft", "api gateway conectores datos"),
        ("Salesforce CPQ presupuestos", "commerce cloud b2b ventas"),
    ]
    for i in range(25):
        t = sf_templates[i % len(sf_templates)]
        rows.append(
            {
                "titulo": f"{t[0]} {i}",
                "descripcion": t[1],
                "tecnologia": "SALESFORCE",
            }
        )
    # META4: 3 positivos → rules
    for i in range(3):
        rows.append(
            {
                "titulo": f"meta4 peoplenet nóminas {i}",
                "descripcion": "rrhh cezanne",
                "tecnologia": "META4",
            }
        )
    # Negativos genéricos (variados para evitar clustering extremo)
    neg_templates = [
        ("Servicio limpieza edificio", "mantenimiento jardinería"),
        ("Suministro material oficina", "papelería mobiliario equipo"),
        ("Obras reforma instalaciones", "albañilería electricidad fontanería"),
        ("Vigilancia seguridad privada", "control accesos cámaras alarmas"),
        ("Transporte escolar rutas", "autobuses conductores horarios"),
        ("Catering comedor hospital", "alimentación dietas menús"),
        ("Gestión residuos recogida", "reciclaje contenedores vertedero"),
        ("Consultoría medioambiental impacto", "evaluación sostenibilidad huella"),
    ]
    for i in range(80):
        t = neg_templates[i % len(neg_templates)]
        rows.append(
            {
                "titulo": f"{t[0]} {i}",
                "descripcion": t[1],
                "tecnologia": "",
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def tech_entrenado() -> tuple[TechnologyClassifier, dict[str, Any]]:
    """Un entrenamiento para todo el módulo: es de solo lectura, no se muta."""
    clf = TechnologyClassifier()
    return clf, clf.train(_make_synthetic_df())


class TestTechnologyClassifierTraining:
    def test_train_assigns_tiers_correctly(self, tech_entrenado):
        _clf, metrics = tech_entrenado

        per_tech = metrics.get("per_tech", {})
        assert "SAP" in per_tech
        # SAP debe ser ml_ready
        assert per_tech["SAP"]["tier"] == _TIER_ML_READY
        # SALESFORCE debe ser fragile
        assert per_tech.get("SALESFORCE", {}).get("tier") == _TIER_FRAGILE
        # META4 debe ser rules (fallback por keywords)
        assert per_tech.get("META4", {}).get("tier") == _TIER_RULES

    def test_predict_one_returns_expected_structure(self, tech_entrenado):
        clf, _metrics = tech_entrenado

        pred = clf.predict_one("Implantación SAP S/4HANA módulo finanzas")
        assert set(pred.keys()) >= {
            "scores",
            "predicted",
            "principal",
            "max_proba",
            "thresholds",
            "low_confidence_techs",
        }
        assert "SAP" in pred["scores"]
        assert pred["scores"]["SAP"] > 0.3
        assert "SAP" in pred["predicted"] or pred["principal"] == "SAP"

    def test_predict_meta4_uses_keyword_rules(self, tech_entrenado):
        clf, _metrics = tech_entrenado
        # META4 está en tier 'rules' → debe puntuar > 0 si aparece la keyword
        pred = clf.predict_one("Contrato nóminas meta4 peoplenet")
        assert pred["scores"].get("META4", 0.0) > 0.0


# ── init, predict_one/predict_batch sin entrenar, score_one por tier ─────────


class TestTechnologyClassifierInit:
    def test_init_defaults(self) -> None:
        clf = TechnologyClassifier()
        assert clf._trained is False
        assert isinstance(clf.labels, list)
        assert len(clf._models) == 0

    def test_predict_one_raises_untrained(self) -> None:
        clf = TechnologyClassifier()
        with pytest.raises(RuntimeError, match="no entrenado"):
            clf.predict_one("test text")

    def test_predict_batch_raises_untrained(self) -> None:
        clf = TechnologyClassifier()
        with pytest.raises(RuntimeError, match="no entrenado"):
            clf.predict_batch([{"text": "test"}])

    def test_predict_batch_empty(self) -> None:
        clf = TechnologyClassifier()
        clf._trained = True
        assert clf.predict_batch([]) == []


def _pipe(**proba: Any) -> MagicMock:
    """Un pipeline de pega; ``proba`` configura su ``predict_proba``."""
    pipe = MagicMock()
    pipe.predict_proba.configure_mock(**proba)
    return pipe


def _clf_con(
    tier: str, umbral: float, modelo: MagicMock | None = None, *, umbral_resto: float = 0.5
) -> TechnologyClassifier:
    """La primera etiqueta con ese tier, umbral y modelo; las demás, en ``rules``."""
    clf = TechnologyClassifier()
    clf._trained = True
    clf._tier = {lbl: _TIER_RULES for lbl in clf.labels}
    clf._thresholds = {lbl: umbral_resto for lbl in clf.labels}
    clf._tier[clf.labels[0]] = tier
    clf._thresholds[clf.labels[0]] = umbral
    clf._models[clf.labels[0]] = modelo
    return clf


@pytest.fixture(params=["predict_one", "predict_batch"])
def predecir(request) -> Callable[..., dict[str, Any]]:
    """Los dos caminos: ``predict_batch`` es una implementación aparte."""

    def _predecir(
        clf: TechnologyClassifier, *, keywords: float = 0.0, texto: str = "text"
    ) -> dict[str, Any]:
        with (
            patch("services.ml.tech_classifier._augment_text", return_value=texto),
            patch("services.ml.tech_classifier._keyword_fallback_score", return_value=keywords),
        ):
            if request.param == "predict_one":
                return clf.predict_one("text")
            [resultado] = clf.predict_batch([{"text": "text"}])
            return resultado

    return _predecir


class TestPuntuacionPorTier:
    def test_rules_puntua_por_keywords(self, predecir) -> None:
        clf = _clf_con(_TIER_RULES, 0.5)
        result = predecir(clf, keywords=0.8)
        assert result["scores"][clf.labels[0]] == 0.8
        assert clf.labels[0] in result["predicted"]

    def test_ml_ready_puntua_con_el_modelo(self, predecir) -> None:
        clf = _clf_con(_TIER_ML_READY, 0.3, _pipe(return_value=[[0.1, 0.9]]), umbral_resto=0.99)
        result = predecir(clf, texto="text CPV_TI")
        assert result["scores"][clf.labels[0]] == 0.9
        assert result["principal"] == clf.labels[0]
        assert result["max_proba"] == 0.9

    @pytest.mark.parametrize("tier", [_TIER_ML_READY, _TIER_FRAGILE])
    def test_sin_modelo_puntua_cero(self, predecir, tier) -> None:
        clf = _clf_con(tier, 0.5, None)
        # Con CPV TI, para que el cero no lo ponga la falta de corroboración.
        assert predecir(clf, texto="text CPV_TI")["scores"][clf.labels[0]] == 0.0

    def test_un_modelo_que_revienta_puntua_cero(self, predecir) -> None:
        clf = _clf_con(_TIER_ML_READY, 0.5, _pipe(side_effect=RuntimeError("boom")))
        assert predecir(clf, texto="text CPV_TI")["scores"][clf.labels[0]] == 0.0

    def test_sin_nada_sobre_el_umbral_no_hay_principal(self, predecir) -> None:
        result = predecir(_clf_con(_TIER_RULES, 0.99, umbral_resto=0.99), keywords=0.1)
        assert result["principal"] is None
        assert result["max_proba"] == 0.1

    def test_una_prediccion_fragile_sale_como_poco_fiable(self, predecir) -> None:
        clf = _clf_con(_TIER_FRAGILE, 0.3, _pipe(return_value=[[0.1, 0.9]]), umbral_resto=0.99)
        assert predecir(clf, texto="text CPV_TI")["low_confidence_techs"] == [clf.labels[0]]


class TestCorroboracionDelModelo:
    """Una predicción de un tier ML sin keyword del label ni CPV 48/72 no se sirve
    (2026-10-31: «Telèfon digital de sobretaula» salía CLOUD_INFRA)."""

    @staticmethod
    def _clf(label: str) -> TechnologyClassifier:
        clf = TechnologyClassifier()
        clf._trained = True
        for lbl in clf.labels:
            clf._tier[lbl] = "rules"
            clf._thresholds[lbl] = 0.99
        clf._tier[label] = "ml_ready"
        clf._thresholds[label] = 0.5
        pipe = MagicMock()
        pipe.predict_proba.side_effect = lambda textos: [[0.1, 0.9] for _ in textos]
        clf._models[label] = pipe
        return clf

    def test_sin_keyword_ni_cpv_ti_no_se_sirve(self) -> None:
        clf = self._clf("CLOUD_INFRA")
        uno = clf.predict_one("Telèfon digital de sobretaula", cpv="32552000")
        [lote] = clf.predict_batch([{"text": "Telèfon digital de sobretaula", "cpv": "32552000"}])
        for resultado in (uno, lote):
            assert resultado["scores"]["CLOUD_INFRA"] == 0.0
            assert "CLOUD_INFRA" not in resultado["predicted"]

    def test_con_cpv_ti_se_sirve(self) -> None:
        clf = self._clf("CLOUD_INFRA")
        resultado = clf.predict_one("Servicio de soporte", cpv="72000000")
        assert resultado["predicted"] == ["CLOUD_INFRA"]

    def test_con_una_keyword_del_label_se_sirve(self) -> None:
        clf = self._clf("CLOUD_INFRA")
        resultado = clf.predict_one("Suscripción a VMware vSphere", cpv="30230000")
        assert resultado["predicted"] == ["CLOUD_INFRA"]

    def test_lo_que_no_pasa_el_umbral_conserva_su_score(self) -> None:
        clf = self._clf("CLOUD_INFRA")
        clf._thresholds["CLOUD_INFRA"] = 0.95
        resultado = clf.predict_one("Telèfon digital de sobretaula", cpv="32552000")
        assert resultado["scores"]["CLOUD_INFRA"] == 0.9


class TestTechnologyClassifierThreshold:
    def test_threshold_override(self) -> None:
        clf = TechnologyClassifier()
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = {"SAP": "0.7"}
            mock_settings.ML_TECH_DEFAULT_THRESHOLD = 0.5
            result = clf._threshold_for("SAP")
        assert result == 0.7

    def test_threshold_override_invalid(self) -> None:
        clf = TechnologyClassifier()
        clf._thresholds["SAP"] = 0.6
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = {"SAP": "not_a_number"}
            mock_settings.ML_TECH_DEFAULT_THRESHOLD = 0.5
            result = clf._threshold_for("SAP")
        assert result == 0.6

    def test_threshold_no_override(self) -> None:
        clf = TechnologyClassifier()
        clf._thresholds["SAP"] = 0.65
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = {}
            mock_settings.ML_TECH_DEFAULT_THRESHOLD = 0.5
            result = clf._threshold_for("SAP")
        assert result == 0.65

    def test_threshold_none_overrides(self) -> None:
        clf = TechnologyClassifier()
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = None
            mock_settings.ML_TECH_DEFAULT_THRESHOLD = 0.5
            result = clf._threshold_for("UNKNOWN_LABEL")
        assert result == 0.5


class TestTechnologyClassifierPersistence:
    def test_save(self, tmp_path: Path) -> None:
        """Lo que ``save()`` escribe es lo que ``load()`` acepta y devuelve."""
        clf = _clf_con(_TIER_FRAGILE, 0.37)
        target = tmp_path / "model.pkl"
        clf.save(path=target)

        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        assert target.with_suffix(".sha256").read_text(encoding="utf-8").strip() == sha
        loaded = TechnologyClassifier.load(path=target)
        assert loaded._trained is True
        assert loaded._tier == clf._tier
        assert loaded._thresholds == clf._thresholds

    def test_load_missing(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            TechnologyClassifier.load(path=tmp_path / "nope.pkl")

    def test_load_bad_checksum(self, tmp_path: Path) -> None:
        target = tmp_path / "model.pkl"
        target.write_bytes(b"fake model")
        sha_path = target.with_suffix(".sha256")
        sha_path.write_text("wrong_hash", encoding="utf-8")

        with pytest.raises(RuntimeError, match="checksum co-ubicado"):
            TechnologyClassifier.load(path=target)

    def test_load_wrong_type(self, tmp_path: Path, monkeypatch) -> None:
        from config import settings

        target = tmp_path / "model.pkl"
        target.write_bytes(b"fake")
        # No sha file so checksum check is skipped (ENV=dev: no fallo duro)
        monkeypatch.setattr(settings, "ENV", "dev")

        with patch("joblib.load", return_value="not_a_classifier"):
            with pytest.raises(TypeError, match="no contiene"):
                TechnologyClassifier.load(path=target)

    def test_load_valid_no_sha(self, tmp_path: Path, monkeypatch) -> None:
        from config import settings

        target = tmp_path / "model.pkl"
        target.write_bytes(b"fake")
        monkeypatch.setattr(settings, "ENV", "dev")

        mock_clf = MagicMock(spec=TechnologyClassifier)
        type(mock_clf).__name__ = "TechnologyClassifier"

        with patch("joblib.load", return_value=mock_clf):
            result = TechnologyClassifier.load(path=target)
        assert result is mock_clf

    def test_load_pin_detects_tampered_model(self, tmp_path: Path, monkeypatch) -> None:
        """El pin out-of-band ML_TECH_MODEL_SHA256 detecta un .pkl manipulado
        incluso si el .sha256 co-ubicado se regeneró junto con él (release
        comprometido)."""
        from config import settings

        target = tmp_path / "model.pkl"
        target.write_bytes(b"modelo original")
        original_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        monkeypatch.setattr(settings, "ML_TECH_MODEL_SHA256", original_hash)

        target.write_bytes(b"contenido manipulado")
        tampered_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        target.with_suffix(".sha256").write_text(tampered_hash, encoding="utf-8")

        with pytest.raises(RuntimeError, match="ML_TECH_MODEL_SHA256"):
            TechnologyClassifier.load(path=target)

    def test_load_prod_without_pin_or_checksum_raises(self, tmp_path: Path, monkeypatch) -> None:
        """En ENV=prod, sin pin ni checksum co-ubicado, load() falla duro."""
        from config import settings

        target = tmp_path / "model.pkl"
        target.write_bytes(b"fake model")
        # Sin .sha256 co-ubicado y sin pin.
        monkeypatch.setattr(settings, "ML_TECH_MODEL_SHA256", "")
        monkeypatch.setattr(settings, "ENV", "prod")

        with pytest.raises(RuntimeError, match="Sin verificación de integridad"):
            TechnologyClassifier.load(path=target)

    def test_is_available(self, tmp_path: Path) -> None:
        assert TechnologyClassifier.is_available(path=tmp_path / "nope.pkl") is False
        f = tmp_path / "model.pkl"
        f.write_bytes(b"x")
        assert TechnologyClassifier.is_available(path=f) is True


class TestTechnologyClassifierTrain:
    def test_missing_tecnologia_column(self) -> None:
        clf = TechnologyClassifier()
        df = pd.DataFrame({"titulo": ["a"], "descripcion": ["b"]})
        result = clf.train(df)
        assert result == {"error": "missing_tecnologia_column"}

    def test_insufficient_data(self) -> None:
        import numpy as np

        with patch("services.ml.tech_classifier._build_multilabel_dataset") as mock_build:
            mock_build.return_value = (["t"] * 5, np.zeros((5, 2)), [0, 0])
            clf = TechnologyClassifier()
            df = pd.DataFrame({"titulo": ["a"], "descripcion": ["b"], "tecnologia": ["SAP"]})
            result = clf.train(df)
        assert result["error"] == "insufficient_data"


class TestTechTrainFromDb:
    def test_reads_from_database(self) -> None:
        """El SQL vive en ``db/`` desde S6.2 (ADR-022), así que lo que se
        sustituye es la función del repositorio y no la conexión."""
        filas = [
            {
                "id_externo": "id1",
                "titulo": "titulo",
                "descripcion": "desc",
                "cpv": "48000000",
                "importe": 1000,
                "fecha_publicacion": "2024-01-01",
                "tecnologia": "SAP",
                "raw_keywords": "sap",
            }
        ]
        with (
            patch("services.ml.tech_classifier.TechnologyClassifier") as mock_cls,
            patch("db.repositories.ml_dataset.filas_entrenamiento_tecnologia", return_value=filas),
            patch("db.repositories.licitaciones.LicitacionRepository") as mock_repo,
            patch("services.ml.tech_classifier.registrar_entrenamiento"),
        ):
            mock_repo.return_value.etiquetas_tecnologia_no_circulares.return_value = {}
            mock_instance = MagicMock()
            mock_instance.train.return_value = {"f1": 0.9}
            mock_cls.return_value = mock_instance

            from services.ml.tech_classifier import train_from_db

            train_from_db()
            mock_instance.save.assert_called_once()


# ── Anti-circularidad: resolución de la columna de etiquetas (arreglo A) ────


def _rules_only_df(tecnologia: str = "META4", n: int = 24) -> pd.DataFrame:
    """DataFrame mínimo donde ninguna etiqueta llega al tier ML.

    Con esto ``train()`` recorre la resolución de etiquetas y la asignación de
    umbrales sin ajustar un solo modelo: los tests corren en milisegundos.
    """
    return pd.DataFrame(
        {
            "titulo": [f"contrato de servicios {i}" for i in range(n)],
            "descripcion": ["objeto del contrato"] * n,
            "tecnologia": [tecnologia] * n,
        }
    )


class TestResolverLabelColumn:
    def test_sin_columnas_devuelve_vacio(self) -> None:
        from services.ml.tech_classifier import _resolver_label_column

        res = _resolver_label_column(pd.DataFrame({"titulo": ["a"], "descripcion": ["b"]}))
        assert res.column == ""

    def test_solo_keywords_marca_circular_y_avisa(self) -> None:
        """Entrenar contra ``tecnologia`` es imitar al regex que ve el mismo texto."""
        from services.ml.tech_classifier import _resolver_label_column

        df = pd.DataFrame({"titulo": ["a"], "descripcion": ["b"], "tecnologia": ["SAP"]})
        with patch("services.ml.tech_classifier.log") as mock_log:
            res = _resolver_label_column(df)
        assert res.column == "tecnologia"
        assert res.circular is True
        assert mock_log.warning.call_args[0][0] == "tech_classifier.circular_labels"

    def test_humana_gana_a_llm_y_a_keywords(self) -> None:
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED, _resolver_label_column

        df = pd.DataFrame(
            {
                "titulo": ["a", "b", "c"],
                "descripcion": ["x", "y", "z"],
                "tecnologia": ["SAP", "SAP", "SAP"],
                "tecnologia_llm": ["ORACLE", "ORACLE", None],
                "tecnologia_humana": ["WORKDAY", None, None],
            }
        )
        res = _resolver_label_column(df)
        assert list(res.df[_LABEL_COL_RESOLVED]) == ["WORKDAY", "ORACLE", "SAP"]
        assert res.counts == {
            "human": 1,
            "llm": 1,
            "keywords": 1,
            "sin_etiqueta": 0,
            "conflicto": 0,
        }
        # Con tres filas —una por fuente— el entrenamiento SÍ es circular: dos
        # etiquetas independientes no mueven ninguna tecnología al tier
        # ml_ready, así que lo que certificaría cualquier métrica es la fila del
        # regex. La prioridad por fuente y la suficiencia son preguntas
        # distintas; la segunda vive en `test_tech_classifier_etiquetas.py`.
        assert res.circular is True

    def test_no_muta_el_dataframe_original(self) -> None:
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED, _resolver_label_column

        df = pd.DataFrame({"titulo": ["a"], "descripcion": ["x"], "tecnologia_humana": ["SAP"]})
        _resolver_label_column(df)
        assert _LABEL_COL_RESOLVED not in df.columns

    def test_cadena_vacia_es_negativo_revisado_no_falta_de_etiqueta(self) -> None:
        """Un "el humano miró y no vio tecnología" es información, no un hueco."""
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED, _resolver_label_column

        df = pd.DataFrame(
            {
                "titulo": ["a"],
                "descripcion": ["x"],
                "tecnologia": ["SAP"],
                "tecnologia_humana": [""],
            }
        )
        res = _resolver_label_column(df)
        assert list(res.df[_LABEL_COL_RESOLVED]) == [""]
        assert res.counts["human"] == 1

    def test_llm_filtra_por_score(self) -> None:
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED, _resolver_label_column

        df = pd.DataFrame(
            {
                "titulo": ["a"],
                "descripcion": ["x"],
                "tecnologia_llm": ["SAP:0.91,ORACLE:0.12"],
            }
        )
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_LLM_MIN_SCORE = 0.5
            res = _resolver_label_column(df)
        assert list(res.df[_LABEL_COL_RESOLVED]) == ["SAP"]


class TestTrainRompeLaCircularidad:
    def test_train_avisa_cuando_solo_hay_keywords(self) -> None:
        clf = TechnologyClassifier()
        with patch("services.ml.tech_classifier.log") as mock_log:
            metrics = clf.train(_rules_only_df())
        assert metrics["labels_circulares"] is True
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.circular_labels" in avisos

    def test_label_column_explicita(self) -> None:
        df = _rules_only_df("SAP")
        df["mi_columna"] = ["WORKDAY"] * len(df)
        clf = TechnologyClassifier()
        metrics = clf.train(df, label_column="mi_columna")
        assert metrics["per_tech"]["WORKDAY"]["n_positive"] == len(df)
        assert metrics["per_tech"]["SAP"]["n_positive"] == 0

    def test_label_column_inexistente(self) -> None:
        clf = TechnologyClassifier()
        result = clf.train(_rules_only_df(), label_column="no_existe")
        assert result == {"error": "missing_tecnologia_column"}


# ── Tier rules alcanzable (arreglo E) ───────────────────────────────────────


class TestRulesThreshold:
    def test_semantica_al_menos_una_keyword(self) -> None:
        from config.keywords import TECHNOLOGY_KEYWORDS

        clf = TechnologyClassifier()
        n = len(TECHNOLOGY_KEYWORDS["META4"])
        thr = clf._rules_threshold("META4")
        # Estrictamente entre "cero keywords" y "una keyword": no depende de la
        # igualdad exacta de dos divisiones en coma flotante.
        assert 0.0 < thr < 1.0 / n
        assert thr == pytest.approx(0.5 / n)

    def test_default_threshold_era_inalcanzable(self) -> None:
        """Regresión del bug: 0.50 exigía la mitad del vocabulario del label."""
        from config.keywords import TECHNOLOGY_KEYWORDS
        from services.ml.classifier_pipeline import _keyword_fallback_score

        score = _keyword_fallback_score(
            "mantenimiento del sistema de nóminas meta4", TECHNOLOGY_KEYWORDS["META4"]
        )
        assert score < 0.50  # con el umbral viejo no se clasificaba
        clf = TechnologyClassifier()
        assert score >= clf._rules_threshold("META4")  # con el nuevo, sí

    def test_sin_keywords_cae_al_default(self) -> None:
        clf = TechnologyClassifier()
        clf._fallback_keywords["VACIA"] = []
        assert clf._rules_threshold("VACIA") == pytest.approx(0.50)

    def test_una_keyword_se_clasifica_tras_entrenar(self) -> None:
        """Con el umbral viejo (0.50) el tier rules no clasificaba nada."""
        clf = TechnologyClassifier()
        clf.train(_rules_only_df())  # todas las etiquetas caen en tier rules
        assert clf._tier["META4"] == _TIER_RULES

        pred = clf.predict_one("Contrato de mantenimiento de nóminas meta4 del organismo")
        assert "META4" in pred["predicted"]
        assert pred["principal"] == "META4"
        assert pred["thresholds"]["META4"] < 0.50

    def test_texto_sin_keywords_sigue_sin_clasificarse(self) -> None:
        clf = TechnologyClassifier()
        clf.train(_rules_only_df())
        pred = clf.predict_one("Servicio de limpieza viaria y recogida de residuos")
        assert pred["predicted"] == []

    def test_override_de_settings_sigue_ganando(self) -> None:
        clf = TechnologyClassifier()
        clf.train(_rules_only_df())
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = {"META4": 0.99}
            mock_settings.ML_TECH_DEFAULT_THRESHOLD = 0.5
            assert clf._threshold_for("META4") == 0.99


# ── Split estratificado train/val/test (arreglos C y E) ─────────────────────


def _multilabel_Y(n: int = 120, n_raros: int = 8):
    """Matriz de etiquetas con una clase mayoritaria y una rara."""
    Y = np.zeros((n, len(TECH_LABELS)), dtype=np.int8)
    sap = TECH_LABELS.index("SAP")
    workday = TECH_LABELS.index("WORKDAY")
    Y[:40, sap] = 1
    Y[40 : 40 + n_raros, workday] = 1
    return Y


class TestSplitIndices:
    def test_particion_disjunta_y_completa(self) -> None:
        from services.ml.tech_classifier import _split_indices

        split = _split_indices(_multilabel_Y())
        todos = set(split.train) | set(split.val) | set(split.test)
        assert todos == set(range(120))
        assert len(split.train) + len(split.val) + len(split.test) == 120
        assert len(split.val) > 0 and len(split.test) > 0

    def test_estratifica_las_etiquetas_raras(self) -> None:
        """Sin estratificar, un label frágil puede quedarse sin positivos en val."""
        from services.ml.tech_classifier import _split_indices

        Y = _multilabel_Y()
        workday = TECH_LABELS.index("WORKDAY")
        split = _split_indices(Y)
        assert split.stratified is True
        assert Y[split.train, workday].sum() > 0
        assert Y[split.val, workday].sum() > 0
        assert Y[split.test, workday].sum() > 0

    def test_datasets_pequenos_no_reservan_val_ni_test(self) -> None:
        from services.ml.tech_classifier import _split_indices

        split = _split_indices(_multilabel_Y(n=30, n_raros=2))
        assert len(split.train) == 30
        assert len(split.val) == 0 and len(split.test) == 0
        assert split.reason == "n_rows_insuficiente"

    def test_fallback_no_estratificado_se_registra(self) -> None:
        import sklearn.model_selection as skms

        from services.ml.tech_classifier import _split_indices

        real = skms.train_test_split

        def _falla_si_estratifica(*args, **kwargs):
            if kwargs.get("stratify") is not None:
                raise ValueError("clase con un solo miembro")
            return real(*args, **kwargs)

        with patch.object(skms, "train_test_split", _falla_si_estratifica):
            with patch("services.ml.tech_classifier.log") as mock_log:
                split = _split_indices(_multilabel_Y())
        assert split.stratified is False
        assert split.reason.startswith("stratify_failed")
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.split_not_stratified" in avisos


# ── Umbral elegido en val, métrica reportada en test (arreglos C y D) ───────


class TestTrainMetricasHonestas:
    def test_reserva_validacion_separada_del_test(self, tech_entrenado) -> None:
        _clf, metrics = tech_entrenado
        assert metrics["n_val"] > 0
        assert metrics["n_test"] > 0
        assert metrics["n_train"] + metrics["n_val"] + metrics["n_test"] == metrics["n_samples"]
        assert metrics["split_estratificado"] is True

    def test_metrica_reportada_es_la_del_umbral_servido(self) -> None:
        """Antes se guardaba el F1 de un umbral distinto del que se sirve."""
        from config import settings as real_settings

        clf = TechnologyClassifier()
        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_THRESHOLDS = {"SAP": 0.999}
            for attr in (
                "ML_TECH_MIN_POS_READY",
                "ML_TECH_MIN_POS_FRAGILE",
                "ML_TECH_FRAGILE_C",
                "ML_TECH_FRAGILE_MIN_PRECISION",
                "ML_TECH_DEFAULT_THRESHOLD",
            ):
                setattr(mock_settings, attr, getattr(real_settings, attr))
            metrics = clf.train(_make_synthetic_df())
            sap = metrics["per_tech"]["SAP"]
            # El umbral servido es el override, no el afinado en validación.
            assert sap["threshold"] == pytest.approx(0.999)
            assert sap["threshold_overridden"] is True
            # ...y la métrica corresponde a ESE umbral: nadie pasa 0.999.
            assert sap["recall"] == 0.0
            assert clf._threshold_for("SAP") == pytest.approx(0.999)

    def test_reporta_micro_y_macro_sobre_todas_las_etiquetas(self, tech_entrenado) -> None:
        _clf, metrics = tech_entrenado
        # La métrica confusable ya no existe con ese nombre.
        assert "macro_f1_ml_ready" not in metrics
        assert metrics["macro_f1_ml_ready_only"] > 0
        for clave in ("micro_f1_all_labels", "macro_f1_all_labels", "n_labels_sin_soporte_en_test"):
            assert clave in metrics
        # El promedio de los aprobados no puede ser peor que el global.
        assert metrics["macro_f1_all_labels"] <= metrics["macro_f1_ml_ready_only"]
        assert metrics["n_labels"] == len(TECH_LABELS)

    def test_per_tech_incluye_soporte_en_test(self, tech_entrenado) -> None:
        _clf, metrics = tech_entrenado
        assert metrics["per_tech"]["SAP"]["support_test"] > 0
        # El F1 de cross-validation se reporta aparte: es de otro umbral (0.5).
        assert "f1_cv_mean" in metrics["per_tech"]["SAP"]
