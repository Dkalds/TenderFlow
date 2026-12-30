"""Tests para services/ml/classifier_training.py — registro de entrenamientos y precómputo ML."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from services.ml.classifier_pipeline import validate_training_data
from services.ml.classifier_training import (
    _append_to_registry,
    etiquetar_dataset_sap,
    precompute_ml_proba,
    precompute_ml_tecnologias,
    train_from_db,
)

_SAP = "services.ml.sap_classifier.SAPClassifier"
_TECH = "services.ml.tech_classifier.TechnologyClassifier"
_REPO = "db.repositories.ml_dataset"


@pytest.mark.parametrize(
    ("previo", "esperado"),
    [
        (None, [{"run": 1}]),
        ('[{"run": 0}]', [{"run": 0}, {"run": 1}]),
        ("NOT JSON", [{"run": 1}]),
        ('{"not": "a list"}', [{"run": 1}]),
        ("", [{"run": 1}]),
    ],
    ids=["sin fichero", "añade al existente", "corrupto", "no es una lista", "vacío"],
)
def test_append_to_registry(tmp_path: Path, previo: str | None, esperado: list[Any]) -> None:
    target = tmp_path / "sub" / "registry.json"
    if previo is not None:
        target.parent.mkdir()
        target.write_text(previo, encoding="utf-8")

    _append_to_registry({"run": 1}, path=target)

    assert json.loads(target.read_text(encoding="utf-8")) == esperado


def _filas(n_positivos: int, n_negativos: int) -> list[dict[str, Any]]:
    """Dataset con la proporción de positivos que se quiera medir."""
    positivo = {
        "descripcion": "Servicios de soporte del ERP corporativo",
        "raw_keywords": "SAP",
        "cpv": "72000000",
        "importe": 100000.0,
        "fecha_publicacion": "2026-01-01",
        "tecnologia": "SAP",
    }
    negativo = {
        **positivo,
        "descripcion": "Reactivos y consumibles",
        "raw_keywords": None,
        "cpv": "33000000",
        "tecnologia": None,
    }
    return [
        {"id_externo": f"POS-{i}", "titulo": f"Mantenimiento SAP S/4HANA {i}", **positivo}
        for i in range(n_positivos)
    ] + [
        {"id_externo": f"NEG-{i}", "titulo": f"Suministro de material {i}", **negativo}
        for i in range(n_negativos)
    ]


class TestTrainFromDb:
    """El camino que produce el asset de la Release, con las dos lecturas en memoria."""

    @staticmethod
    def _entrenar(
        filas: list[dict[str, Any]], *, pendiente: bool = True
    ) -> tuple[dict[str, Any], MagicMock, MagicMock]:
        clf = MagicMock()
        clf.train.return_value = {"f1": 0.9}
        promocion = SimpleNamespace(
            pendiente_de_activar=pendiente,
            version=3,
            motivos_rechazo=[] if pendiente else ["recall_no_keyword 0.0000 < 0.05"],
            as_dict=lambda: {"pendiente_de_activar": pendiente, "version": 3},
        )
        with (
            patch("db.database.init_db"),
            patch(f"{_REPO}.filas_entrenamiento_sap", return_value=filas),
            patch(f"{_REPO}.feedback_humano_es_ti", return_value=[]),
            patch(_SAP, return_value=clf),
            patch("services.ml.promotion.promote_if_better", return_value=promocion) as promote,
        ):
            return train_from_db(), clf, promote

    @pytest.mark.parametrize("pendiente", [True, False], ids=["pasa el gate", "rechazada"])
    def test_pasa_por_el_gate_y_registra_la_poblacion(self, pendiente) -> None:
        metrics, clf, promote = self._entrenar(_filas(30, 70), pendiente=pendiente)

        clf.train.assert_called_once()
        promote.assert_called_once()
        # Ni pide activar ni puede: el gate registra inactivo y activa
        # `ml_training_run.activar_publicada` cuando la Release lo publica.
        assert "activar" not in promote.call_args.kwargs
        assert metrics["promotion"]["pendiente_de_activar"] is pendiente
        # Sin ella, dos versiones entrenadas sobre poblaciones distintas son
        # indistinguibles en el registro, donde el gate vuelca `metrics`.
        poblacion = metrics["train_population"]
        assert poblacion["n_filas"] == 100
        assert poblacion["n_positivos"] == 30
        assert poblacion["pct_positivos"] == 30.0
        assert poblacion["nombre"] == "universos_filtrados_en_ingesta"
        assert "train_population" in promote.call_args[0][1]

    def test_dataset_ahogado_no_entrena(self) -> None:
        """Con un 1 % de clase minoritaria (el corpus de PSCP dentro) no llega a ``train()``."""
        metrics, clf, _ = self._entrenar(_filas(1, 99))

        assert metrics["error"] == "dataset_invalido"
        assert "Minority class" in metrics["detalle"]
        assert metrics["train_population"]["pct_positivos"] == 1.0
        clf.train.assert_not_called()

    def test_sin_filas_no_entrena(self) -> None:
        metrics, clf, promote = self._entrenar([])

        assert metrics["error"] == "insufficient_data"
        clf.train.assert_not_called()
        clf.save.assert_not_called()
        promote.assert_not_called()


def test_poblacion_acotada_pasa_el_validador() -> None:
    """22,4 % de positivos (PLACSP + bulk + TED) supera el suelo del 5 %."""
    df = etiquetar_dataset_sap(pd.DataFrame(_filas(224, 776)), [])
    assert len(df) == 1000
    validate_training_data(df)  # no lanza


def test_feedback_humano_sobrescribe_la_etiqueta_base() -> None:
    df = etiquetar_dataset_sap(
        pd.DataFrame(_filas(1, 1)),
        [{"expediente": "NEG-0", "relevante": 1}, {"expediente": "POS-0", "relevante": 0}],
    )
    assert dict(zip(df["id_externo"], df["es_relevante"], strict=True)) == {"POS-0": 0, "NEG-0": 1}


@pytest.mark.parametrize(
    "carga",
    [{"resolve_artifact.return_value": None}, {"load.side_effect": RuntimeError("corrupt")}],
    ids=["sin artefacto", "artefacto ilegible"],
)
@pytest.mark.parametrize(
    ("clase", "precomputar"), [(_SAP, precompute_ml_proba), (_TECH, precompute_ml_tecnologias)]
)
def test_sin_modelo_que_cargar_no_se_puntua(clase, precomputar, carga) -> None:
    with patch(clase, **carga):
        result = precomputar()

    assert result["skipped_no_model"] is True
    assert result["updated"] == 0


_PENDIENTE = {
    "id_externo": "ext1",
    "titulo": "titulo",
    "descripcion": "desc",
    "cpv": "48000000",
    "importe": 1000,
    "organo_contratacion": "Organo",
    "tecnologia": None,
}


class TestPrecomputeMlProba:
    @staticmethod
    def _precomputar(
        filas: list[dict[str, Any]], *, limpiadas: int = 0, batch_size: int = 10, **predict: Any
    ) -> tuple[dict[str, Any], MagicMock]:
        with (
            patch(_SAP) as clase,
            patch(f"{_REPO}.filas_pendientes_ml_proba", return_value=filas),
            patch(f"{_REPO}.limpiar_ml_proba_fuera_de_poblacion", return_value=limpiadas),
            patch(f"{_REPO}.guardar_ml_proba", return_value=1) as guardar,
        ):
            clase.load.return_value.pipeline.predict_proba.configure_mock(**predict)
            return precompute_ml_proba(batch_size=batch_size, force=True), guardar

    def test_updates_rows(self) -> None:
        result, guardar = self._precomputar([_PENDIENTE], return_value=np.array([[0.2, 0.8]]))

        assert result["updated"] == 1
        assert result["skipped_no_model"] is False
        assert guardar.call_args[0][0] == [(0.8, "ext1")]

    def test_limpia_los_scores_fuera_de_la_poblacion(self) -> None:
        """Si no, las filas de PSCP seguirían marcadas por un modelo que ya no las puntúa."""
        result, _ = self._precomputar([], limpiadas=683_076)

        assert result["limpiadas_fuera_de_poblacion"] == 683_076
        assert result["updated"] == 0

    def test_predict_failure_continues(self) -> None:
        """Un lote que falla no se escribe y no frena a los siguientes."""
        result, guardar = self._precomputar(
            [_PENDIENTE, {**_PENDIENTE, "id_externo": "ext2"}],
            batch_size=1,
            side_effect=[RuntimeError("boom"), np.array([[0.2, 0.8]])],
        )
        assert result["updated"] == 1
        guardar.assert_called_once_with([(0.8, "ext2")])


class TestPrecomputeMlTecnologias:
    @pytest.fixture(autouse=True)
    def _sin_respuesta_del_llm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """El veto del LLM se prueba con su BD en ``test_tech_signal_db.py``."""
        monkeypatch.setattr(
            "db.repositories.tecnologia_pliego.TecnologiaPliegoRepository.respuestas_llm_vigentes",
            lambda _self, _ids: {},
        )

    @staticmethod
    def _precomputar(
        filas: list[dict[str, Any]], *, force: bool = False, **predict: Any
    ) -> tuple[dict[str, Any], MagicMock]:
        with (
            patch(_TECH) as clase,
            patch(f"{_REPO}.iter_filas_pendientes_ml_tecnologias", return_value=filas) as leer,
            patch(f"{_REPO}.guardar_scores_tecnologia") as guardar,
        ):
            clase.load.return_value.predict_batch.configure_mock(**predict)
            result = precompute_ml_tecnologias(force=force, batch_size=10)
        leer.assert_called_once_with(force=force, licitacion_ids=None, batch_size=10)
        return result, guardar

    @staticmethod
    def _prediccion(sap: float, oracle: float) -> dict[str, Any]:
        scores = {"SAP": sap, "ORACLE": oracle}
        predicted = [t for t, p in scores.items() if p >= 0.5]
        return {
            "predicted": predicted,
            "max_proba": max(scores.values()),
            "principal": predicted[0] if predicted else None,
            "scores": scores,
            "thresholds": dict.fromkeys(scores, 0.5),
        }

    def test_no_rows(self) -> None:
        result, guardar = self._precomputar([])

        assert result == {"updated": 0, "scores_inserted": 0, "skipped_no_model": False}
        guardar.assert_not_called()

    def test_updates_rows_force(self) -> None:
        result, guardar = self._precomputar(
            [_PENDIENTE], force=True, return_value=[self._prediccion(0.9, 0.7)]
        )

        assert result["updated"] == 1
        assert result["scores_inserted"] == 2
        # Una sola fuente (T3): solo filas de score, y con force se sustituyen.
        guardar.assert_called_once_with(
            scores=[("ext1", "SAP", 0.9, 0.5), ("ext1", "ORACLE", 0.7, 0.5)],
            sin_score=[],
            reemplazar=["ext1"],
        )

    def test_all_zero_scores_mark_ml_proba_max_without_labels(self) -> None:
        """Sin ninguna etiqueta > 0 no queda fila de score de la que el trigger de
        v136 derive ml_proba_max: se marca aparte para no volver a seleccionarla."""
        result, guardar = self._precomputar([_PENDIENTE], return_value=[self._prediccion(0.0, 0.0)])

        assert result["scores_inserted"] == 0
        guardar.assert_called_once_with(scores=[], sin_score=[(0.0, "ext1")], reemplazar=None)

    def test_predict_batch_failure(self) -> None:
        result, guardar = self._precomputar([_PENDIENTE], side_effect=RuntimeError("boom"))

        assert result["updated"] == 0
        guardar.assert_not_called()
