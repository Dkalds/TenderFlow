"""Etiquetas no circulares del clasificador multi-tecnología (S6.2).

``licitaciones.tecnologia`` la escribe ``matches_technology()`` sobre el mismo texto
que después ve el modelo: entrenar contra ella mide cuánto **imita** al regex. El aviso
``circular_labels`` desaparece cuando las etiquetas independientes son *suficientes*,
no cuando hay una.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from config import settings
from services.ml import tech_classifier
from services.ml.tech_classifier import (
    _LABEL_COL_RESOLVED,
    TechnologyClassifier,
    _es_circular,
    _resolver_label_column,
    _split_indices,
    registrar_entrenamiento,
    train_from_db,
)


def _df(n: int, *, humanas: int = 0, llm: int = 0) -> pd.DataFrame:
    """Corpus de keywords META4 donde ninguna etiqueta llega al tier ML: ``train()``
    recorre la resolución de etiquetas sin ajustar un solo modelo."""
    return pd.DataFrame(
        {
            "titulo": [f"contrato de servicios {i}" for i in range(n)],
            "descripcion": ["objeto del contrato"] * n,
            "tecnologia": ["META4"] * n,
            "tecnologia_humana": ["ORACLE"] * humanas + [None] * (n - humanas),
            "tecnologia_llm": [None] * (n - llm) + ["SAP:0.91"] * llm,
        }
    )


def _filas(*fuentes: tuple[str | None, str | None, str | None]) -> pd.DataFrame:
    """Una fila por cada ``(keywords, llm, humana)``."""
    df = pd.DataFrame(fuentes, columns=["tecnologia", "tecnologia_llm", "tecnologia_humana"])
    return df.assign(titulo="Mantenimiento de la aplicación", descripcion="objeto del contrato")


@pytest.mark.parametrize(
    ("humanas", "keywords", "circular"),
    [
        # Un dataset pequeño pero enteramente humano es pequeño, no circular.
        (3, 0, False),
        # El suelo es ML_TECH_MIN_POS_READY: por debajo ninguna tecnología llega al
        # tier con filas independientes.
        (6, 10, True),
        (7, 10, False),
    ],
)
def test_suficiencia_de_etiquetas_independientes(
    monkeypatch: pytest.MonkeyPatch, humanas: int, keywords: int, circular: bool
) -> None:
    monkeypatch.setattr(settings, "ML_TECH_MIN_POS_READY", 7)
    assert _es_circular({"human": humanas, "llm": 0, "keywords": keywords}) is circular


@pytest.mark.parametrize(
    ("origen", "positivos", "circular"),
    [
        ({"humanas": 80}, {"ORACLE": 80, "META4": 0}, False),
        ({"llm": 80}, {"SAP": 80, "META4": 0}, False),
        ({"humanas": 2}, {"ORACLE": 2, "META4": 78}, True),
    ],
)
def test_train_avisa_solo_si_las_independientes_no_llegan_al_suelo(
    origen: dict[str, int], positivos: dict[str, int], circular: bool
) -> None:
    with patch("services.ml.tech_classifier.log") as mock_log:
        metrics = TechnologyClassifier().train(_df(80, **origen))
    avisos = [c[0][0] for c in mock_log.warning.call_args_list]
    assert ("tech_classifier.circular_labels" in avisos) is circular
    assert metrics["labels_circulares"] is circular
    assert {t: metrics["per_tech"][t]["n_positive"] for t in positivos} == positivos


class TestConflictoEsAbstencion:
    """El LLM dice «ninguna tecnología» y las keywords sí ven una: dos fuentes que se
    contradicen no son un negativo, y la fila sale del entrenamiento."""

    @pytest.mark.parametrize(
        ("filas", "etiquetas", "conteo"),
        [
            pytest.param([("DESARROLLO", "", None)], [], {"conflicto": 1}, id="llm-vacio"),
            # Un SAP a 0.3 es una respuesta vacía, no una etiqueta.
            pytest.param([("SAP", "SAP:0.3000", None)], [], {"conflicto": 1}, id="llm-bajo-umbral"),
            pytest.param(
                [(None, "", None), ("", "", None)], ["", ""], {"llm": 2}, id="coinciden-en-nada"
            ),
            # Una keyword que el modelo no conoce no es un positivo que contradecir.
            pytest.param(
                [("COBOL_LEGACY", "", None)], [""], {"llm": 1}, id="fuera-del-vocabulario"
            ),
            pytest.param(
                [("DESARROLLO", "", ""), ("DESARROLLO", "", "ORACLE")],
                ["", "ORACLE"],
                {"human": 2},
                id="gana-el-humano",
            ),
            # La abstención no suma a las independientes ni al peso del regex.
            pytest.param(
                [("DESARROLLO", "", None)] * 3 + [("SAP", None, None)],
                ["SAP"],
                {"conflicto": 3, "keywords": 1},
                id="solo-queda-la-de-keywords",
            ),
        ],
    )
    def test_resolucion(
        self,
        monkeypatch: pytest.MonkeyPatch,
        filas: list[tuple[str | None, str | None, str | None]],
        etiquetas: list[str],
        conteo: dict[str, int],
    ) -> None:
        monkeypatch.setattr(settings, "ML_TECH_LLM_MIN_SCORE", 0.5)

        resolucion = _resolver_label_column(_filas(*filas))

        assert list(resolucion.df[_LABEL_COL_RESOLVED]) == etiquetas
        assert {origen: n for origen, n in resolucion.counts.items() if n} == conteo
        assert resolucion.circular is ("keywords" in conteo)

    def test_las_filas_en_conflicto_no_llegan_a_la_matriz(self) -> None:
        df = pd.concat(
            [_df(80, humanas=60), _filas(*[("META4", "", None)] * 20)], ignore_index=True
        )

        metrics = TechnologyClassifier().train(df)

        assert metrics["n_samples"] == 80
        assert metrics["label_sources"] == {
            "human": 60,
            "llm": 0,
            "keywords": 20,
            "sin_etiqueta": 0,
            "conflicto": 20,
        }
        # El gate de publicación lee el nombre viejo; los dos son el mismo dato.
        assert metrics["label_source_counts"] == metrics["label_sources"]


class TestSoloMideLoJuzgado:
    """Las keywords completan el entrenamiento; ni hacen de negativo lo que no
    vieron ni deciden el umbral o la nota del modelo."""

    def test_la_fila_sin_etiqueta_no_entrena_como_negativo(self) -> None:
        df = pd.concat([_df(80, humanas=60), _filas(*[(None, None, None)] * 30)], ignore_index=True)

        resolucion = _resolver_label_column(df)

        assert resolucion.counts["sin_etiqueta"] == 30
        assert len(resolucion.df) == 80
        assert resolucion.juzgadas == [True] * 60 + [False] * 20

    def test_validacion_y_test_salen_solo_de_lo_juzgado(self) -> None:
        y = np.zeros((300, 2), dtype=np.int8)
        y[::3, 0] = 1

        split = _split_indices(y, juzgadas=[i % 2 == 0 for i in range(300)])

        assert len(split.val) == len(split.test) == 30
        assert not {*split.val, *split.test} & set(range(1, 300, 2))
        assert sorted([*split.train, *split.val, *split.test]) == list(range(300))

    def test_con_pocas_juzgadas_se_reparte_todo(self) -> None:
        split = _split_indices(np.zeros((300, 2), dtype=np.int8), juzgadas=[True] + [False] * 299)

        assert len(split.val) == len(split.test) == 60

    def test_lo_servido_aprende_tambien_de_validacion_y_test(self) -> None:
        """``n_train`` es lo que midió; lo que se guarda vio las 200 filas."""
        df = _df(200, humanas=200)
        df["tecnologia_humana"] = ["ORACLE", "SAP"] * 100
        df["titulo"] = [f"{'nómina' if i % 2 else 'base de datos'} {i}" for i in range(200)]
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


def test_el_registro_es_append_only_y_guarda_tambien_los_rechazos(tmp_path: Path) -> None:
    destino = tmp_path / "tech_registry.json"
    aceptado = {"human": 60, "llm": 5, "keywords": 20, "sin_etiqueta": 0}
    rechazado = {"human": 0, "keywords": 900}

    registrar_entrenamiento({"label_sources": aceptado, "n_samples": 85}, path=destino)
    registrar_entrenamiento({"error": "no_ml_techs", "label_sources": rechazado}, path=destino)

    entradas = json.loads(destino.read_text(encoding="utf-8"))
    assert [e["label_sources"] for e in entradas] == [aceptado, rechazado]
    assert [e["error"] for e in entradas] == [None, "no_ml_techs"]
    assert all(e["modelo"] == "tech_classifier" and e["trained_at"] for e in entradas)


def test_train_from_db_junta_las_etiquetas_y_registra_aunque_falle() -> None:
    repo = MagicMock()
    repo.return_value.etiquetas_tecnologia_no_circulares.return_value = {
        "PLACSP-1": {"tecnologia_humana": "ORACLE", "tecnologia_llm": None}
    }
    clf = MagicMock()
    clf.train.return_value = {"error": "insufficient_data", "label_sources": {"human": 1}}

    with (
        patch(
            "db.repositories.ml_dataset.filas_entrenamiento_tecnologia",
            return_value=[{"id_externo": "PLACSP-1", "titulo": "ERP", "tecnologia": "SAP"}],
        ),
        patch("db.repositories.licitaciones.LicitacionRepository", repo),
        patch("services.ml.tech_classifier.TechnologyClassifier", return_value=clf),
        patch("services.ml.tech_classifier.registrar_entrenamiento") as mock_registro,
    ):
        train_from_db()

    assert clf.train.call_args[0][0].loc[0, "tecnologia_humana"] == "ORACLE"
    mock_registro.assert_called_once()
    clf.save.assert_not_called()
