"""Etiquetas no circulares del clasificador multi-tecnología (S6.2).

``licitaciones.tecnologia`` la escriben los conectores llamando a
``matches_technology()`` sobre el mismo título y descripción que después ve el
modelo. Entrenar contra ella mide cuánto **imita** el modelo al regex.

Esta suite fija tres cosas:

1. Con etiquetas humanas suficientes NO se emite ``circular_labels``.
2. Con unas pocas etiquetas humanas sobre un corpus de keywords SÍ se emite:
   el aviso desaparece cuando las independientes son *suficientes*, no cuando
   hay una. Con las 33 de producción y ~1.400 filas de keywords, el flag decía
   que no era circular sobre un modelo que es el regex con un redondeo encima.
3. El conteo por origen queda en ``label_sources`` y llega al registro.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from services.ml import tech_classifier
from services.ml.tech_classifier import (
    TechnologyClassifier,
    _es_circular,
    _resolver_label_column,
    _split_indices,
    registrar_entrenamiento,
)


def _df(n: int, *, humanas: int = 0, llm: int = 0, tecnologia: str = "META4") -> pd.DataFrame:
    """Corpus mínimo donde ninguna etiqueta llega al tier ML.

    Con esto ``train()`` recorre la resolución de etiquetas sin ajustar un solo
    modelo: los tests corren en milisegundos.
    """
    return pd.DataFrame(
        {
            "titulo": [f"contrato de servicios {i}" for i in range(n)],
            "descripcion": ["objeto del contrato"] * n,
            "tecnologia": [tecnologia] * n,
            "tecnologia_humana": ["ORACLE"] * humanas + [None] * (n - humanas),
            "tecnologia_llm": [None] * (n - llm) + ["SAP:0.91"] * llm,
        }
    )


class TestSuficienciaDeEtiquetas:
    def test_sin_ninguna_fila_de_keywords_no_es_circular(self) -> None:
        """Un dataset pequeño pero enteramente humano es pequeño, no circular.
        Confundir las dos cosas haría saltar el aviso justo cuando el etiquetado
        va bien."""
        assert _es_circular({"human": 3, "llm": 0, "keywords": 0, "sin_etiqueta": 0}) is False

    def test_pocas_independientes_sobre_un_corpus_de_keywords_es_circular(self) -> None:
        # El caso de producción del 2026-09-03: 33 humanas, ~1.400 keywords.
        assert _es_circular({"human": 33, "llm": 0, "keywords": 1405, "sin_etiqueta": 0}) is True

    def test_con_independientes_suficientes_deja_de_serlo(self) -> None:
        assert _es_circular({"human": 60, "llm": 0, "keywords": 1405, "sin_etiqueta": 0}) is False

    def test_el_suelo_es_el_del_tier_ml_ready(self) -> None:
        """No es un umbral nuevo: por debajo de ``ML_TECH_MIN_POS_READY``
        ninguna tecnología puede llegar al tier con filas independientes."""
        from services.ml.tech_classifier import _suelo_etiquetas_independientes

        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_MIN_POS_READY = 7
            assert _suelo_etiquetas_independientes() == 7
            assert _es_circular({"human": 7, "llm": 0, "keywords": 10}) is False
            assert _es_circular({"human": 6, "llm": 0, "keywords": 10}) is True


class TestAvisoDeCircularidad:
    def test_con_etiquetas_humanas_suficientes_no_avisa(self) -> None:
        """El criterio de aceptación de S6.2, en una línea."""
        df = _df(80, humanas=80)
        with patch("services.ml.tech_classifier.log") as mock_log:
            resolucion = _resolver_label_column(df)
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.circular_labels" not in avisos
        assert resolucion.circular is False
        assert resolucion.counts["human"] == 80

    def test_train_no_avisa_con_etiquetas_humanas_suficientes(self) -> None:
        df = _df(80, humanas=80)
        with patch("services.ml.tech_classifier.log") as mock_log:
            metrics = TechnologyClassifier().train(df)
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.circular_labels" not in avisos
        assert metrics["labels_circulares"] is False
        # Y la etiqueta que decide es la humana, no las keywords.
        assert metrics["per_tech"]["ORACLE"]["n_positive"] == 80
        assert metrics["per_tech"]["META4"]["n_positive"] == 0

    def test_train_avisa_cuando_las_humanas_no_llegan_al_suelo(self) -> None:
        df = _df(80, humanas=2)
        with patch("services.ml.tech_classifier.log") as mock_log:
            metrics = TechnologyClassifier().train(df)
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.circular_labels" in avisos
        assert metrics["labels_circulares"] is True

    def test_la_senal_llm_tambien_cuenta_como_independiente(self) -> None:
        df = _df(80, llm=80)
        with patch("services.ml.tech_classifier.log") as mock_log:
            resolucion = _resolver_label_column(df)
        avisos = [c[0][0] for c in mock_log.warning.call_args_list]
        assert "tech_classifier.circular_labels" not in avisos
        assert resolucion.counts["llm"] == 80


class TestConflictoEsAbstencion:
    """El LLM dice «ninguna tecnología» y las keywords sí ven una.

    Antes la fila entrenaba como negativo de **todo**: el LLM era la primera
    fuente que se pronunciaba y su CSV vacío borraba el DESARROLLO que el regex
    había visto. Dos fuentes que se contradicen no son un negativo; son una
    abstención, y la fila sale del entrenamiento.
    """

    @staticmethod
    def _fila(
        *, tecnologia: str | None, llm: str | None, humana: str | None = None
    ) -> dict[str, Any]:
        return {
            "titulo": "Mantenimiento de la aplicación de gestión",
            "descripcion": "objeto del contrato",
            "tecnologia": tecnologia,
            "tecnologia_humana": humana,
            "tecnologia_llm": llm,
        }

    def test_llm_vacio_contra_keywords_con_etiqueta_excluye_la_fila(self) -> None:
        df = pd.DataFrame([self._fila(tecnologia="DESARROLLO", llm="")])

        resolucion = _resolver_label_column(df)

        assert len(resolucion.df) == 0
        assert resolucion.counts["conflicto"] == 1
        assert resolucion.counts["llm"] == 0
        assert resolucion.counts["keywords"] == 0

    def test_llm_solo_bajo_umbral_tambien_es_conflicto(self) -> None:
        """El CSV del LLM se filtra por score antes de decidir: un SAP a 0.3 es
        una respuesta vacía, no una etiqueta."""
        df = pd.DataFrame([self._fila(tecnologia="SAP", llm="SAP:0.3000")])

        with patch("services.ml.tech_classifier.settings") as mock_settings:
            mock_settings.ML_TECH_LLM_MIN_SCORE = 0.5
            resolucion = _resolver_label_column(df)

        assert len(resolucion.df) == 0
        assert resolucion.counts["conflicto"] == 1

    def test_llm_vacio_sin_keywords_sigue_siendo_un_negativo(self) -> None:
        """Las dos fuentes coinciden en «nada»: ese negativo sí vale."""
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED

        df = pd.DataFrame([self._fila(tecnologia=None, llm=""), self._fila(tecnologia="", llm="")])

        resolucion = _resolver_label_column(df)

        assert list(resolucion.df[_LABEL_COL_RESOLVED]) == ["", ""]
        assert resolucion.counts["llm"] == 2
        assert resolucion.counts["conflicto"] == 0

    def test_keywords_fuera_del_vocabulario_no_son_conflicto(self) -> None:
        """Una etiqueta de keywords que el modelo no conoce no entrenaría nada:
        no hay positivo que el LLM contradiga."""
        df = pd.DataFrame([self._fila(tecnologia="COBOL_LEGACY", llm="")])

        resolucion = _resolver_label_column(df)

        assert len(resolucion.df) == 1
        assert resolucion.counts["conflicto"] == 0

    def test_si_el_humano_se_pronuncio_gana_y_no_hay_conflicto(self) -> None:
        from services.ml.tech_classifier import _LABEL_COL_RESOLVED

        df = pd.DataFrame(
            [
                self._fila(tecnologia="DESARROLLO", llm="", humana=""),
                self._fila(tecnologia="DESARROLLO", llm="", humana="ORACLE"),
            ]
        )

        resolucion = _resolver_label_column(df)

        assert list(resolucion.df[_LABEL_COL_RESOLVED]) == ["", "ORACLE"]
        assert resolucion.counts["human"] == 2
        assert resolucion.counts["conflicto"] == 0

    def test_la_fila_excluida_no_cuenta_como_independiente_ni_como_keywords(self) -> None:
        """``_es_circular`` sigue viendo solo lo que entrena: la abstención no
        suma al suelo de independientes ni al peso del regex."""
        df = pd.DataFrame(
            [self._fila(tecnologia="DESARROLLO", llm="") for _ in range(3)]
            + [self._fila(tecnologia="SAP", llm=None)]
        )

        resolucion = _resolver_label_column(df)

        assert resolucion.counts == {
            "human": 0,
            "llm": 0,
            "keywords": 1,
            "sin_etiqueta": 0,
            "conflicto": 3,
        }
        assert resolucion.circular is True

    def test_las_filas_en_conflicto_no_llegan_a_la_matriz(self) -> None:
        """Excluir es que desaparezcan del entrenamiento, no que entren con la
        etiqueta vacía: ``n_samples`` es la matriz que de verdad se ajusta."""
        df = pd.concat(
            [
                _df(60, humanas=60),
                pd.DataFrame([self._fila(tecnologia="META4", llm="") for _ in range(20)]),
            ],
            ignore_index=True,
        )

        metrics = TechnologyClassifier().train(df)

        assert metrics["n_samples"] == 60
        assert metrics["label_sources"]["conflicto"] == 20
        assert metrics["label_source_counts"]["conflicto"] == 20


class TestSoloMideLoJuzgado:
    """Las keywords completan el entrenamiento; ni hacen de negativo lo que no
    vieron ni deciden el umbral o la nota del modelo."""

    def test_la_fila_sin_etiqueta_no_entrena_como_negativo(self) -> None:
        df = pd.concat([_df(80, humanas=60), _df(30, tecnologia="")], ignore_index=True)
        df.loc[80:, "tecnologia"] = None

        resolucion = _resolver_label_column(df)

        assert resolucion.counts["sin_etiqueta"] == 30
        assert len(resolucion.df) == 80
        assert resolucion.juzgadas == [True] * 60 + [False] * 20

    def test_validacion_y_test_salen_solo_de_lo_juzgado(self) -> None:
        y = np.zeros((300, 2), dtype=np.int8)
        y[::3, 0] = 1
        juzgadas = [i % 2 == 0 for i in range(300)]

        split = _split_indices(y, juzgadas=juzgadas)

        assert len(split.val) == len(split.test) == 30
        assert not {*split.val, *split.test} & {i for i in range(300) if i % 2}
        assert sorted([*split.train, *split.val, *split.test]) == list(range(300))

    def test_con_pocas_juzgadas_se_reparte_todo(self) -> None:
        split = _split_indices(np.zeros((300, 2), dtype=np.int8), juzgadas=[True] + [False] * 299)

        assert len(split.val) == len(split.test) == 60

    def test_lo_servido_aprende_tambien_de_validacion_y_test(self) -> None:
        """``n_train`` es lo que midió; lo que se guarda vio las 200 filas."""
        df = _df(200, humanas=200)
        df["tecnologia_humana"] = ["ORACLE", "SAP"] * 100
        df["titulo"] = [
            f"base de datos {i}" if i % 2 == 0 else f"nómina {i}" for i in range(len(df))
        ]
        filas: list[int] = []
        original = tech_classifier._make_tech_pipeline

        def _espia(**kwargs: Any) -> Any:  # Any: el pipeline de sklearn no está tipado
            pipe = original(**kwargs)
            ajustar = pipe.fit

            def _fit(x: list[str], y: Any) -> Any:  # Any: idem
                filas.append(len(x))
                return ajustar(x, y)

            pipe.fit = _fit
            return pipe

        with (
            patch.object(tech_classifier, "_make_tech_pipeline", _espia),
            patch.object(TechnologyClassifier, "_cv_f1", return_value=(None, None)),
        ):
            metrics = TechnologyClassifier().train(df)

        assert metrics["n_train"] == 120
        assert filas == [120, 200, 120, 200]


class TestLabelSources:
    def test_las_metricas_llevan_el_conteo_por_origen(self) -> None:
        metrics = TechnologyClassifier().train(_df(80, humanas=60))
        assert metrics["label_sources"] == {
            "human": 60,
            "llm": 0,
            "keywords": 20,
            "sin_etiqueta": 0,
            "conflicto": 0,
        }
        # El gate de publicación lee el nombre viejo; los dos son el mismo dato.
        assert metrics["label_source_counts"] == metrics["label_sources"]

    def test_el_registro_guarda_label_sources(self, tmp_path: Path) -> None:
        destino = tmp_path / "tech_registry.json"
        metrics: dict[str, Any] = {
            "label_sources": {"human": 60, "llm": 5, "keywords": 20, "sin_etiqueta": 0},
            "label_column": "tecnologia_resuelta",
            "labels_circulares": False,
            "n_samples": 85,
            "n_models": 1,
            "macro_f1_all_labels": 0.71,
        }
        registrar_entrenamiento(metrics, path=destino)
        entradas = json.loads(destino.read_text(encoding="utf-8"))
        assert entradas[-1]["label_sources"] == metrics["label_sources"]
        assert entradas[-1]["modelo"] == "tech_classifier"
        assert entradas[-1]["trained_at"]

    def test_el_registro_es_append_only(self, tmp_path: Path) -> None:
        destino = tmp_path / "tech_registry.json"
        registrar_entrenamiento({"label_sources": {"human": 1}}, path=destino)
        registrar_entrenamiento({"label_sources": {"human": 2}}, path=destino)
        entradas = json.loads(destino.read_text(encoding="utf-8"))
        assert [e["label_sources"] for e in entradas] == [{"human": 1}, {"human": 2}]

    def test_tambien_registra_el_entrenamiento_rechazado(self, tmp_path: Path) -> None:
        """Un rechazo sin conteo no informa: lo que hay que mirar es justo con
        qué etiquetas se intentó."""
        destino = tmp_path / "tech_registry.json"
        registrar_entrenamiento(
            {"error": "no_ml_techs", "label_sources": {"human": 0, "keywords": 900}},
            path=destino,
        )
        entrada = json.loads(destino.read_text(encoding="utf-8"))[-1]
        assert entrada["error"] == "no_ml_techs"
        assert entrada["label_sources"]["keywords"] == 900


class TestTrainFromDb:
    """El SQL vive en ``db/`` (ADR-022): aquí se sustituyen sus funciones."""

    def test_lee_la_poblacion_acotada_y_las_etiquetas_no_circulares(self) -> None:
        filas = [
            {
                "id_externo": "PLACSP-1",
                "titulo": "Mantenimiento del ERP",
                "descripcion": "soporte",
                "cpv": "72000000",
                "importe": 1000.0,
                "fecha_publicacion": "2026-01-01",
                "tecnologia": "SAP",
                "raw_keywords": "SAP",
            }
        ]
        repo = MagicMock()
        repo.return_value.etiquetas_tecnologia_no_circulares.return_value = {
            "PLACSP-1": {"tecnologia_humana": "ORACLE", "tecnologia_llm": None}
        }
        clf = MagicMock()
        clf.train.return_value = {"error": "insufficient_data", "label_sources": {"human": 1}}

        with (
            patch(
                "db.repositories.ml_dataset.filas_entrenamiento_tecnologia", return_value=filas
            ) as mock_filas,
            patch("db.repositories.licitaciones.LicitacionRepository", repo),
            patch("services.ml.tech_classifier.TechnologyClassifier", return_value=clf),
            patch("services.ml.tech_classifier.registrar_entrenamiento") as mock_registro,
        ):
            from services.ml.tech_classifier import train_from_db

            train_from_db()

        mock_filas.assert_called_once()
        df = clf.train.call_args[0][0]
        assert df.loc[0, "tecnologia_humana"] == "ORACLE"
        # El registro se escribe siempre, también cuando el entrenamiento falla.
        mock_registro.assert_called_once()
        clf.save.assert_not_called()
