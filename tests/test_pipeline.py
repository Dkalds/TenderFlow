"""``scraper/pipeline.py`` sin BD: resumen del run, clasificadores y universo CPV."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import scraper.pipeline as pipeline
from db.upsert import Licitacion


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
        patch.object(pipeline, "_get_tech_clf", return_value=clf),
    ):
        return pipeline._ml_classify_entry(entry), parser


@pytest.mark.parametrize("cpvs", [[], ["90000000"]], ids=["sin_cpv", "no_ti"])
def test_fuera_del_universo_cpv_no_se_parsea_siquiera(cpvs: list[str]) -> None:
    resultado, parser = _clasificar(cpvs, lic=_licitacion())
    assert resultado is None
    parser.assert_not_called()


def test_una_entrada_que_no_se_puede_parsear_se_descarta() -> None:
    assert _clasificar(["48000000"], lic=None, clf=MagicMock())[0] is None


def _clf(*predichas: str) -> MagicMock:
    prediccion = {"predicted": list(predichas), "max_proba": 0.9, "principal": predichas[0]}
    return MagicMock(**{"predict_one.return_value": prediccion})


@pytest.mark.parametrize(
    ("clf", "motivo"),
    [
        (None, pipeline.INCLUSION_CPV_TI),
        (_ROTO, pipeline.INCLUSION_CPV_TI),
        # Que algo sea SAP no lo decide un modelo en la ingesta (ADR-045).
        (_clf("SAP"), pipeline.INCLUSION_CPV_TI),
        (_clf("Oracle"), pipeline.INCLUSION_CPV_TI),
        (_clf("SAP", "Salesforce"), pipeline.INCLUSION_ML_RESCUE),
    ],
    ids=["sin_modelo", "el_modelo_falla", "sap", "practica_inactiva", "practica_activa"],
)
@pytest.mark.parametrize("cpv", ["48000000", "72267100-0"])
def test_una_entrada_ti_se_conserva_diga_lo_que_diga_el_modelo(
    monkeypatch: pytest.MonkeyPatch, cpv: str, clf: Any, motivo: str
) -> None:
    """Un modelo roto o ausente no puede vaciar la ingesta de TI en silencio."""
    monkeypatch.setattr("config.settings.ML_TECH_GATING_PRACTICES", ["SAP", "Salesforce"])
    lic = _licitacion()
    assert _clasificar([cpv], lic=lic, clf=clf)[0] is lic
    assert (lic.inclusion_reason, lic.ml_proba) == (motivo, None)


# Carga del clasificador


@pytest.fixture
def tech() -> Iterator[MagicMock]:
    """``TechnologyClassifier`` doblado, con la caché de proceso vacía antes y después."""
    pipeline._get_tech_clf.cache_clear()
    with patch("services.ml.tech_classifier.TechnologyClassifier") as clase:
        clase.load.return_value = MagicMock(_models={})
        yield clase
    pipeline._get_tech_clf.cache_clear()


def test_apagado_no_carga_nada(monkeypatch: pytest.MonkeyPatch, tech: MagicMock) -> None:
    monkeypatch.setattr("config.settings.ML_TECH_ENABLED", False)
    assert pipeline._get_tech_clf() is None
    tech.load.assert_not_called()


def test_se_carga_una_vez_por_proceso(monkeypatch: pytest.MonkeyPatch, tech: MagicMock) -> None:
    """Un getter que devolviera siempre None apagaría el rescate por ML sin ruido."""
    monkeypatch.setattr("config.settings.ML_TECH_ENABLED", True)
    assert pipeline._get_tech_clf() is tech.load.return_value
    assert pipeline._get_tech_clf() is tech.load.return_value
    tech.load.assert_called_once_with()
