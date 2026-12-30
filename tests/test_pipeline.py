"""``scraper/pipeline.py`` sin BD: resumen del run, clasificadores y universo CPV."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import scraper.pipeline as pipeline
from db.upsert import Licitacion
from services.ml.model_artifacts import ModelArtifactMismatch


@pytest.mark.parametrize(
    ("resultados", "esperado"),
    [
        (
            [
                {
                    "status": "ok",
                    "nuevas": 5,
                    "actualizadas": 2,
                    "adjudicaciones": 3,
                    "entries_error": 1,
                    "adj_errors": 0,
                }
            ],
            {
                "months_ok": 1,
                "licitaciones_nuevas": 5,
                "licitaciones_actualizadas": 2,
                "adjudicaciones": 3,
                "errores_parseo": 1,
            },
        ),
        ([{"status": "circuit_open"}], {"months_failed": 1}),
        ([{"status": "error_persistencia"}], {"months_failed": 1}),
        (
            [
                {"status": "ok", "nuevas": 10},
                {"status": "no_publicado"},
                {"status": "error_descarga"},
            ],
            {"months_ok": 2, "months_failed": 1, "licitaciones_nuevas": 10, "errores_descarga": 1},
        ),
        ([{"status": "ok", "adj_errors": 2}], {"months_ok": 1, "notas": "adj_persist_errors:2"}),
    ],
    ids=["ok", "circuito", "persistencia", "mezcla", "adjudicaciones"],
)
def test_summarize(resultados: list[dict[str, Any]], esperado: dict[str, Any]) -> None:
    contadores = (
        "months_ok",
        "months_failed",
        "licitaciones_nuevas",
        "licitaciones_actualizadas",
        "adjudicaciones",
        "errores_parseo",
        "errores_descarga",
    )
    ceros = {**dict.fromkeys(contadores, 0), "months_attempted": 0, "notas": ""}
    metricas = SimpleNamespace(**ceros)

    pipeline._summarize(resultados, metricas)

    assert vars(metricas) == {**ceros, "months_attempted": len(resultados), **esperado}


def _licitacion() -> Licitacion:
    return Licitacion(
        id_externo="L1", titulo="Mantenimiento de un ERP", cpv="72000000", importe=1000.0
    )


# Predicción multi-tecnología


def test_la_prediccion_multitecnologia_anota_la_licitacion() -> None:
    prediccion = {"predicted": ["SAP", "ERP"], "max_proba": 0.95, "principal": "SAP"}
    lic, clf = _licitacion(), MagicMock()
    clf.predict_one.return_value = prediccion
    with patch.object(pipeline, "_get_tech_clf", return_value=clf):
        assert pipeline._apply_tech_prediction(lic) == prediccion
    assert (lic.ml_tecnologias, lic.ml_proba_max, lic.ml_tech_principal) == ("SAP,ERP", 0.95, "SAP")


_ROTO = MagicMock()
_ROTO.predict_one.side_effect = RuntimeError("fail")


@pytest.mark.parametrize("clf", [None, _ROTO], ids=["sin_modelo", "falla"])
def test_sin_prediccion_multitecnologia_no_se_anota_nada(clf: Any) -> None:
    lic = _licitacion()
    with patch.object(pipeline, "_get_tech_clf", return_value=clf):
        assert pipeline._apply_tech_prediction(lic) is None
    assert (lic.ml_tecnologias, lic.ml_proba_max, lic.ml_tech_principal) == (None, None, None)


# Universo CPV


def _clasificar(cpvs: list[str], *, lic: Any, clf: Any = None) -> tuple[Any, MagicMock]:
    """El resultado de ``_ml_classify_entry`` y el doble del parser."""
    entry = MagicMock()
    entry.xpath.return_value = cpvs
    with (
        patch.object(pipeline, "parse_entry_unfiltered", return_value=lic) as parser,
        patch.object(pipeline, "_get_ml_clf", return_value=clf),
        patch.object(pipeline, "_apply_tech_prediction", return_value=None),
    ):
        return pipeline._ml_classify_entry(entry), parser


@pytest.mark.parametrize("cpvs", [[], ["90000000"]], ids=["sin_cpv", "no_ti"])
def test_fuera_del_universo_cpv_no_se_parsea_siquiera(cpvs: list[str]) -> None:
    resultado, parser = _clasificar(cpvs, lic=_licitacion())
    assert resultado is None
    parser.assert_not_called()


def test_una_entrada_que_no_se_puede_parsear_se_descarta() -> None:
    assert _clasificar(["48000000"], lic=None, clf=MagicMock())[0] is None


def _clf(**predict_proba: Any) -> MagicMock:
    clf = MagicMock(metadata={"trained_at": "2026-01-01"}, _threshold=0.6)
    clf.pipeline.predict_proba.configure_mock(**predict_proba)
    return clf


@pytest.mark.parametrize(
    ("clf", "motivo", "proba"),
    [
        (None, pipeline.INCLUSION_CPV_TI, None),
        (_clf(side_effect=RuntimeError("corrupto")), pipeline.INCLUSION_CPV_TI, None),
        # Por debajo de ML_UNCERTAINTY_LO se conserva, pero no como rescate del modelo.
        (_clf(return_value=[[0.95, 0.05]]), pipeline.INCLUSION_CPV_TI, 0.05),
        (_clf(return_value=[[0.1, 0.9]]), pipeline.INCLUSION_ML_RESCUE, 0.9),
    ],
    ids=["sin_modelo", "el_modelo_falla", "proba_baja", "proba_alta"],
)
@pytest.mark.parametrize("cpv", ["48000000", "72267100-0"])
def test_una_entrada_ti_se_conserva_diga_lo_que_diga_el_modelo(
    cpv: str, clf: Any, motivo: str, proba: float | None
) -> None:
    """Un modelo roto o ausente no puede vaciar la ingesta de TI en silencio."""
    lic = _licitacion()
    assert _clasificar([cpv], lic=lic, clf=clf)[0] is lic
    assert (lic.inclusion_reason, lic.ml_proba) == (motivo, proba)


# Carga de los clasificadores


@pytest.fixture
def sap(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    """``SAPClassifier`` doblado, con la caché de clasificadores vacía antes y después."""
    monkeypatch.setattr("config.settings.ML_TECH_ENABLED", False)
    pipeline._load_classifiers.cache_clear()
    with patch("services.ml.sap_classifier.SAPClassifier") as clase:
        yield clase
    pipeline._load_classifiers.cache_clear()


def test_cada_getter_devuelve_su_campo_del_holder() -> None:
    """Un getter que devolviera siempre None apagaría el rescate por ML sin ruido."""
    holder = pipeline._ClassifierHolder(ml=MagicMock(), tech=MagicMock())
    with patch.object(pipeline, "_load_classifiers", return_value=holder):
        assert pipeline._get_ml_clf() is holder.ml
        assert pipeline._get_tech_clf() is holder.tech


def test_la_ingesta_carga_una_vez_el_artefacto_que_resuelve_el_registro(sap, tmp_path) -> None:
    """`resolve_artifact` + `load(ruta)`: `load()` sin ruta no encuentra en el runner la
    versión activa, nombrada por contenido, y sirve sin cotejar el pkl de nombre fijo que
    baja `ensure_downloaded`."""
    artefacto = tmp_path / "sap_classifier-0123456789ab.pkl"
    sap.resolve_artifact.return_value = artefacto
    sap.load.return_value = cargado = MagicMock(_threshold=0.5)

    assert pipeline._get_ml_clf() is cargado
    assert pipeline._load_classifiers() is pipeline._load_classifiers()
    sap.load.assert_called_once_with(artefacto)
    sap.ensure_downloaded.assert_not_called()


@pytest.mark.parametrize(
    "resolucion",
    [{"return_value": None}, {"side_effect": ModelArtifactMismatch("no cuadra")}],
    ids=["no_hay", "no_cuadra_con_el_registro"],
)
def test_sin_artefacto_servible_la_ingesta_sigue_sin_modelo(sap, resolucion) -> None:
    """Y no cae a otro modelo: las TI sin keyword van a `cpv_ti_universe`."""
    sap.resolve_artifact.configure_mock(**resolucion)
    holder = pipeline._load_classifiers()
    assert (holder.ml, holder.tech) == (None, None)
    sap.load.assert_not_called()
