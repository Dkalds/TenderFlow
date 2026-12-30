"""Clasificador multi-tecnología (``TechnologyClassifier``): puntuar, umbrales, persistir y entrenar.

La suficiencia de las etiquetas independientes, en ``test_tech_classifier_etiquetas.py``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")
skms = pytest.importorskip("sklearn.model_selection")

from config import settings
from config.keywords import TECH_LABELS, TECHNOLOGY_KEYWORDS
from services.ml.classifier_pipeline import (
    _build_multilabel_dataset,
    _keyword_fallback_score,
    _parse_tecnologia_csv,
)
from services.ml.tech_classifier import (
    _LABEL_COL_RESOLVED,
    _TIER_FRAGILE,
    _TIER_ML_READY,
    _TIER_RULES,
    TechnologyClassifier,
    _resolver_label_column,
    _split_indices,
    train_from_db,
)

_LOG = "services.ml.tech_classifier.log"


@pytest.mark.parametrize(
    ("csv", "etiquetas"),
    [
        (None, []),
        ("", []),
        ("   ", []),
        ("SAP", ["SAP"]),
        (" sap , Oracle ,salesforce ", ["ORACLE", "SALESFORCE", "SAP"]),
        ("SAP,FOO,ORACLE", ["ORACLE", "SAP"]),
    ],
)
def test_parse_tecnologia_csv(csv: str | None, etiquetas: list[str]) -> None:
    assert sorted(_parse_tecnologia_csv(csv)) == etiquetas


def test_build_multilabel_dataset() -> None:
    df = pd.DataFrame({"titulo": ["a", "b"], "descripcion": ["x", "y"]})
    texts, y, positives = _build_multilabel_dataset(
        df.assign(tecnologia=["SAP,ORACLE", "SAP"]), TECH_LABELS
    )
    assert len(texts) == 2
    assert y.shape == (2, len(TECH_LABELS))
    assert list(positives) == list(y.sum(axis=0))
    assert {TECH_LABELS[i]: n for i, n in enumerate(positives) if n} == {"SAP": 2, "ORACLE": 1}


def test_keyword_fallback_sin_texto_puntua_cero() -> None:
    assert _keyword_fallback_score("", ["sap"]) == 0.0


# ── Puntuar ─────────────────────────────────────────────────────────────────


def test_sin_entrenar_no_predice_y_un_lote_vacio_es_vacio() -> None:
    clf = TechnologyClassifier()
    with pytest.raises(RuntimeError, match="no entrenado"):
        clf.predict_one("test text")
    with pytest.raises(RuntimeError, match="no entrenado"):
        clf.predict_batch([{"text": "test"}])

    clf._trained = True
    assert clf.predict_batch([]) == []


_TELEFONO = ("Telèfon digital de sobretaula", "32552000")
_SOPORTE = ("Servicio de soporte", "72000000")
_VMWARE = ("Suscripción a VMware vSphere", "30230000")


@pytest.mark.parametrize("en_lote", [False, True], ids=["uno", "lote"])
@pytest.mark.parametrize(
    ("texto_cpv", "tier", "modelo", "umbral", "score", "predicha"),
    [
        pytest.param(_SOPORTE, "ml_ready", 0.9, 0.5, 0.9, True, id="con-cpv-ti"),
        pytest.param(_VMWARE, "ml_ready", 0.9, 0.5, 0.9, True, id="con-keyword-del-label"),
        # Sin ninguna de las dos no se sirve: el 2026-10-31 un teléfono salía CLOUD_INFRA.
        pytest.param(_TELEFONO, "ml_ready", 0.9, 0.5, 0.0, False, id="sin-corroborar"),
        pytest.param(_TELEFONO, "ml_ready", 0.9, 0.95, 0.9, False, id="bajo-el-umbral"),
        pytest.param(_SOPORTE, "fragile", 0.9, 0.5, 0.9, True, id="fragil-baja-confianza"),
        pytest.param(_SOPORTE, "ml_ready", None, 0.5, 0.0, False, id="sin-modelo"),
        pytest.param(_SOPORTE, "ml_ready", RuntimeError("x"), 0.5, 0.0, False, id="modelo-roto"),
    ],
)
def test_prediccion_de_un_tier_ml(
    texto_cpv: tuple[str, str],
    tier: str,
    modelo: float | Exception | None,
    umbral: float,
    score: float,
    predicha: bool,
    en_lote: bool,
) -> None:
    label = "CLOUD_INFRA"
    clf = TechnologyClassifier()
    clf._trained = True
    clf._thresholds = {lbl: 0.99 for lbl in clf.labels} | {label: umbral}
    clf._tier[label] = tier
    clf._models[label] = modelo if modelo is None else MagicMock()
    if isinstance(modelo, float):
        clf._models[label].predict_proba.side_effect = lambda ts: [[1 - modelo, modelo] for _ in ts]
    elif modelo is not None:
        clf._models[label].predict_proba.side_effect = modelo

    texto, cpv = texto_cpv
    if en_lote:
        (pred,) = clf.predict_batch([{"text": texto, "cpv": cpv}])
    else:
        pred = clf.predict_one(texto, cpv=cpv)

    assert pred["scores"][label] == score
    assert pred["predicted"] == ([label] if predicha else [])
    assert pred["principal"] == (label if predicha else None)
    # Informativo aunque nadie pase el umbral.
    assert pred["max_proba"] == max(pred["scores"].values()) >= score
    assert pred["low_confidence_techs"] == ([label] if tier == "fragile" else [])


@pytest.mark.parametrize(
    ("overrides", "label", "aprendido", "umbral"),
    [
        ({"SAP": "0.7"}, "SAP", 0.6, 0.7),
        ({"SAP": "not_a_number"}, "SAP", 0.6, 0.6),
        ({}, "SAP", 0.65, 0.65),
        (None, "UNKNOWN_LABEL", None, 0.5),
    ],
    ids=["override-gana", "override-ilegible", "aprendido", "default"],
)
def test_que_umbral_se_sirve(
    overrides: dict[str, str] | None, label: str, aprendido: float | None, umbral: float
) -> None:
    clf = TechnologyClassifier()
    if aprendido is not None:
        clf._thresholds[label] = aprendido
    ajustes = SimpleNamespace(ML_TECH_THRESHOLDS=overrides, ML_TECH_DEFAULT_THRESHOLD=0.5)
    with patch("services.ml.tech_classifier.settings", ajustes):
        assert clf._threshold_for(label) == umbral


class TestTierRules:
    """El umbral por defecto (0.50) exigía media lista de keywords: no clasificaba nada."""

    def test_el_umbral_es_al_menos_una_keyword(self) -> None:
        clf = TechnologyClassifier()
        # Entre «cero» y «una»: no depende de igualar dos divisiones en coma flotante.
        n = len(TECHNOLOGY_KEYWORDS["META4"])
        assert clf._rules_threshold("META4") == pytest.approx(0.5 / n)

        clf._fallback_keywords["VACIA"] = []
        assert clf._rules_threshold("VACIA") == pytest.approx(0.50)

    def test_una_keyword_se_clasifica_tras_entrenar_y_ninguna_no(self) -> None:
        clf = TechnologyClassifier()
        clf.train(_rules_only_df())
        assert clf._tier["META4"] == _TIER_RULES

        textos = [
            "Contrato de mantenimiento de nóminas meta4 del organismo",
            "Servicio de limpieza viaria y recogida de residuos",
        ]
        pred, limpieza = clf.predict_batch([{"text": t} for t in textos])
        assert [clf.predict_one(t) for t in textos] == [pred, limpieza]
        assert "META4" in pred["predicted"]
        assert pred["principal"] == "META4"
        assert pred["thresholds"]["META4"] <= pred["scores"]["META4"] < 0.50
        assert limpieza["predicted"] == []


# ── Persistir ───────────────────────────────────────────────────────────────


class TestPersistencia:
    @pytest.fixture()
    def modelo(self, tmp_path: Path) -> Path:
        ruta = tmp_path / "model.pkl"
        ruta.write_bytes(b"modelo original")
        return ruta

    def test_lo_guardado_se_carga_con_su_checksum(self, tmp_path: Path) -> None:
        ruta = tmp_path / "model.pkl"
        assert TechnologyClassifier.is_available(path=ruta) is False
        with pytest.raises(FileNotFoundError):
            TechnologyClassifier.load(path=ruta)

        clf = TechnologyClassifier()
        clf._thresholds["SAP"] = 0.61
        clf.save(path=ruta)

        assert ruta.with_suffix(".sha256").exists()
        assert TechnologyClassifier.is_available(path=ruta) is True
        assert TechnologyClassifier.load(path=ruta)._thresholds == {"SAP": 0.61}

    def test_checksum_que_no_cuadra(self, modelo: Path) -> None:
        modelo.with_suffix(".sha256").write_text("wrong_hash", encoding="utf-8")
        with pytest.raises(RuntimeError, match="checksum co-ubicado"):
            TechnologyClassifier.load(path=modelo)

    def test_el_pin_detecta_un_modelo_manipulado(
        self, modelo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Aunque el ``.sha256`` se regenere con él: es una release comprometida."""
        pin = hashlib.sha256(modelo.read_bytes()).hexdigest()
        monkeypatch.setattr(settings, "ML_TECH_MODEL_SHA256", pin)
        modelo.write_bytes(b"contenido manipulado")
        manipulado = hashlib.sha256(modelo.read_bytes()).hexdigest()
        modelo.with_suffix(".sha256").write_text(manipulado, encoding="utf-8")

        with pytest.raises(RuntimeError, match="ML_TECH_MODEL_SHA256"):
            TechnologyClassifier.load(path=modelo)

    @pytest.mark.parametrize(
        ("env", "error", "motivo"),
        [
            ("prod", RuntimeError, "Sin verificación de integridad"),
            # En dev se deserializa, y entonces lo que falla es el tipo.
            ("dev", TypeError, "no contiene"),
        ],
    )
    def test_sin_pin_ni_checksum(
        self,
        modelo: Path,
        monkeypatch: pytest.MonkeyPatch,
        env: str,
        error: type[Exception],
        motivo: str,
    ) -> None:
        monkeypatch.setattr(settings, "ML_TECH_MODEL_SHA256", "")
        monkeypatch.setattr(settings, "ENV", env)
        with (
            patch("joblib.load", return_value="not_a_classifier"),
            pytest.raises(error, match=motivo),
        ):
            TechnologyClassifier.load(path=modelo)


# ── Resolver la columna de etiquetas ────────────────────────────────────────


def _rules_only_df(tecnologia: str = "META4", n: int = 24, **columnas: str) -> pd.DataFrame:
    """Ninguna etiqueta llega al tier ML: ``train()`` no ajusta un solo modelo."""
    df = pd.DataFrame({"titulo": [f"contrato de servicios {i}" for i in range(n)]})
    return df.assign(descripcion="objeto del contrato", tecnologia=tecnologia, **columnas)


class TestResolverLabelColumn:
    def test_sin_columnas_devuelve_vacio(self) -> None:
        assert _resolver_label_column(pd.DataFrame({"titulo": ["a"]})).column == ""

    def test_solo_keywords_marca_circular_y_avisa(self) -> None:
        """Entrenar contra ``tecnologia`` es imitar al regex que ve el mismo texto."""
        with patch(_LOG) as log:
            res = _resolver_label_column(_rules_only_df())
        assert (res.column, res.circular) == ("tecnologia", True)
        assert log.warning.call_args[0][0] == "tech_classifier.circular_labels"

        with patch(_LOG) as log:
            metrics = TechnologyClassifier().train(_rules_only_df())
        assert metrics["labels_circulares"] is True
        assert "tech_classifier.circular_labels" in [c[0][0] for c in log.warning.call_args_list]

    def test_humana_gana_a_llm_y_a_keywords(self) -> None:
        columnas = {
            "tecnologia": ["SAP"] * 4,
            "tecnologia_llm": ["ORACLE", "ORACLE", None, None],
            # Vacía es «el humano miró y no vio ninguna», no un hueco.
            "tecnologia_humana": ["WORKDAY", None, None, ""],
        }
        df = pd.DataFrame(columnas)
        res = _resolver_label_column(df)

        assert list(res.df[_LABEL_COL_RESOLVED]) == ["WORKDAY", "ORACLE", "SAP", ""]
        assert {k: n for k, n in res.counts.items() if n} == {"human": 2, "llm": 1, "keywords": 1}
        # Tan pocas independientes no mueven ninguna tecnología de tier.
        assert res.circular is True
        assert list(df.columns) == list(columnas), "no muta el original"

    def test_llm_filtra_por_score(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "ML_TECH_LLM_MIN_SCORE", 0.5)
        res = _resolver_label_column(pd.DataFrame({"tecnologia_llm": ["SAP:0.91,ORACLE:0.12"]}))
        assert list(res.df[_LABEL_COL_RESOLVED]) == ["SAP"]


# ── Entrenar ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("columna", "kwargs"),
    [("tecnologia_humana", {}), ("mi_columna", {"label_column": "mi_columna"})],
    ids=["humana", "explicita"],
)
def test_train_no_usa_las_keywords_si_hay_otra_etiqueta(
    columna: str, kwargs: dict[str, str]
) -> None:
    df = _rules_only_df("SAP", **{columna: "ORACLE"})
    metrics = TechnologyClassifier().train(df, **kwargs)
    assert metrics["per_tech"]["ORACLE"]["n_positive"] == len(df)
    assert metrics["per_tech"]["SAP"]["n_positive"] == 0
    assert metrics["labels_circulares"] is False


@pytest.mark.parametrize(
    ("df", "kwargs", "error"),
    [
        (_rules_only_df().drop(columns="tecnologia"), {}, "missing_tecnologia_column"),
        (_rules_only_df(), {"label_column": "no_existe"}, "missing_tecnologia_column"),
        (_rules_only_df(n=5), {}, "insufficient_data"),
    ],
    ids=["sin-etiqueta", "columna-inexistente", "pocas-filas"],
)
def test_train_sin_con_que_entrenar(df: pd.DataFrame, kwargs: dict[str, str], error: str) -> None:
    assert TechnologyClassifier().train(df, **kwargs)["error"] == error


def test_train_from_db_guarda_el_modelo_entrenado() -> None:
    clf = MagicMock()
    clf.train.return_value = {"f1": 0.9}
    filas = [{"id_externo": "id1", "titulo": "titulo", "tecnologia": "SAP"}]
    with (
        patch("services.ml.tech_classifier.TechnologyClassifier", return_value=clf),
        patch("db.repositories.ml_dataset.filas_entrenamiento_tecnologia", return_value=filas),
        patch("db.repositories.licitaciones.LicitacionRepository") as repo,
        patch("services.ml.tech_classifier.registrar_entrenamiento"),
    ):
        repo.return_value.etiquetas_tecnologia_no_circulares.return_value = {}
        train_from_db()
    clf.save.assert_called_once()


class TestSplitIndices:
    @staticmethod
    def _y(n: int = 120, n_raros: int = 8) -> Any:  # Any: matriz de numpy importada con skip
        """Una clase mayoritaria y una rara."""
        y = np.zeros((n, 2), dtype=np.int8)
        y[:40, 0] = 1
        y[40 : 40 + n_raros, 1] = 1
        return y

    def test_particion_completa_y_estratificada(self) -> None:
        """Sin estratificar, un label frágil puede quedarse sin positivos en val."""
        y = self._y()
        split = _split_indices(y)
        partes = (split.train, split.val, split.test)
        assert sorted(i for parte in partes for i in parte) == list(range(120))
        assert split.stratified is True
        assert all(y[parte, 1].sum() > 0 for parte in partes)

    def test_datasets_pequenos_no_reservan_val_ni_test(self) -> None:
        split = _split_indices(self._y(n=30, n_raros=2))
        assert [len(p) for p in (split.train, split.val, split.test)] == [30, 0, 0]
        assert split.reason == "n_rows_insuficiente"

    def test_fallback_no_estratificado_se_registra(self) -> None:
        real = skms.train_test_split

        def _falla_si_estratifica(*args: Any, **kwargs: Any) -> Any:  # Any: firma de sklearn
            if kwargs.get("stratify") is not None:
                raise ValueError("clase con un solo miembro")
            return real(*args, **kwargs)

        with patch.object(skms, "train_test_split", _falla_si_estratifica), patch(_LOG) as log:
            split = _split_indices(self._y())
        assert split.stratified is False
        assert split.reason.startswith("stratify_failed")
        assert "tech_classifier.split_not_stratified" in [
            c[0][0] for c in log.warning.call_args_list
        ]


#: ``(tecnologia, positivos, [(titulo, descripcion)])``: uno por tier, y negativos. Vocabulario
#: variado para que las probabilidades calibradas no se agrupen en un rango estrecho.
_SINTETICO: list[tuple[str, int, list[tuple[str, str]]]] = [
    (
        "SAP",  # >= ML_TECH_MIN_POS_READY
        60,
        [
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
        ],
    ),
    (
        "SALESFORCE",  # entre ML_TECH_MIN_POS_FRAGILE y el anterior
        25,
        [
            ("Salesforce CRM implantación", "sales cloud service cloud"),
            ("Salesforce Einstein analytics", "apex visualforce lightning"),
            ("Salesforce Marketing Cloud campaña", "pardot automatización email"),
            ("Salesforce integración MuleSoft", "api gateway conectores datos"),
            ("Salesforce CPQ presupuestos", "commerce cloud b2b ventas"),
        ],
    ),
    ("META4", 3, [("meta4 peoplenet nóminas", "rrhh cezanne")]),
    (
        "",
        80,
        [
            ("Servicio limpieza edificio", "mantenimiento jardinería"),
            ("Suministro material oficina", "papelería mobiliario equipo"),
            ("Obras reforma instalaciones", "albañilería electricidad fontanería"),
            ("Vigilancia seguridad privada", "control accesos cámaras alarmas"),
            ("Transporte escolar rutas", "autobuses conductores horarios"),
            ("Catering comedor hospital", "alimentación dietas menús"),
            ("Gestión residuos recogida", "reciclaje contenedores vertedero"),
            ("Consultoría medioambiental impacto", "evaluación sostenibilidad huella"),
        ],
    ),
]


def _entrenar() -> tuple[TechnologyClassifier, dict[str, Any]]:
    filas = [
        (f"{textos[i % len(textos)][0]} {i}", textos[i % len(textos)][1], tecnologia)
        for tecnologia, n, textos in _SINTETICO
        for i in range(n)
    ]
    clf = TechnologyClassifier()
    return clf, clf.train(pd.DataFrame(filas, columns=["titulo", "descripcion", "tecnologia"]))


@pytest.mark.slow
class TestEntrenamientoReal:
    @pytest.fixture(scope="class")
    def entrenado(self) -> tuple[TechnologyClassifier, dict[str, Any]]:
        return _entrenar()

    def test_cada_etiqueta_cae_en_su_tier_y_predice(self, entrenado) -> None:
        clf, metrics = entrenado
        assert {t: metrics["per_tech"][t]["tier"] for t in ("SAP", "SALESFORCE", "META4")} == {
            "SAP": _TIER_ML_READY,
            "SALESFORCE": _TIER_FRAGILE,
            "META4": _TIER_RULES,
        }
        pred = clf.predict_one("Implantación SAP S/4HANA módulo finanzas")
        assert pred["scores"]["SAP"] > 0.3
        assert "SAP" in pred["predicted"]
        assert clf.predict_one("Contrato nóminas meta4 peoplenet")["scores"]["META4"] > 0.0

    def test_mide_en_un_test_separado_y_sobre_todas_las_etiquetas(self, entrenado) -> None:
        _, metrics = entrenado
        assert metrics["n_val"] > 0
        assert metrics["n_test"] > 0
        assert metrics["n_train"] + metrics["n_val"] + metrics["n_test"] == metrics["n_samples"]
        assert metrics["split_estratificado"] is True

        # La métrica confusable ya no existe con ese nombre.
        assert "macro_f1_ml_ready" not in metrics
        assert metrics["macro_f1_ml_ready_only"] > 0
        assert {"micro_f1_all_labels", "n_labels_sin_soporte_en_test"} <= set(metrics)
        # El promedio de los aprobados no puede ser peor que el global.
        assert metrics["macro_f1_all_labels"] <= metrics["macro_f1_ml_ready_only"]
        assert metrics["n_labels"] == len(TECH_LABELS)

        assert metrics["per_tech"]["SAP"]["support_test"] > 0
        # El F1 de cross-validation se reporta aparte: es de otro umbral (0.5).
        assert "f1_cv_mean" in metrics["per_tech"]["SAP"]

    def test_metrica_reportada_es_la_del_umbral_servido(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Antes se guardaba el F1 de un umbral distinto del que se sirve."""
        monkeypatch.setattr(settings, "ML_TECH_THRESHOLDS", {"SAP": 0.999})
        clf, metrics = _entrenar()

        sap = metrics["per_tech"]["SAP"]
        assert sap["threshold"] == clf._threshold_for("SAP") == pytest.approx(0.999)
        assert sap["threshold_overridden"] is True
        assert sap["recall"] == 0.0, "nadie pasa 0.999"
