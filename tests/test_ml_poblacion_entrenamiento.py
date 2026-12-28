"""Población de entrenamiento y de scoring del clasificador, sin base de datos.

La población son los universos que filtraron por señal tecnológica **en ingesta**,
y no ``universo_tecnologico_sql``, que admitiría filas por ``tecnologia`` (la
etiqueta positiva) o ``ml_tecnologias`` (la salida del modelo anterior). Lo que
ese SQL deja entrar contra Postgres está en ``tests/test_ml_poblacion_db.py``.
"""

from __future__ import annotations

import re
from unittest.mock import MagicMock

import pytest

import db.repositories.ml_dataset as ml_dataset
from db.repositories.licitaciones import etiqueta_humana
from db.repositories.ml_dataset import (
    PATRON_SECUNDARIAS_CON_TECNOLOGIA,
    POBLACION_SAP_UNIVERSOS,
    TRAIN_POPULATION_SAP,
    limpiar_ml_proba_fuera_de_poblacion,
    poblacion_clasificador_sql,
)
from db.sql_fragments import UNIVERSO_NEGATIVOS_SEMBRADOS
from scripts.audit_domain_truth import UMBRAL_ML_PROBA_ALTA, evaluar


def test_la_poblacion_son_los_universos_filtrados_en_ingesta() -> None:
    sql = poblacion_clasificador_sql()
    for universo in (*POBLACION_SAP_UNIVERSOS, UNIVERSO_NEGATIVOS_SEMBRADOS):
        assert f"'{universo}'" in sql
    assert "pscp_observed" not in sql
    # Un expediente republicado ya marcado no puede pesar doble al entrenar.
    assert "licitaciones_duplicados" in sql
    assert "status = 'confirmed'" in sql
    # Ni por la etiqueta positiva ni por la salida del modelo anterior.
    assert "tecnologia IS NOT NULL" not in sql
    assert "ml_tecnologias" not in sql


def test_el_alias_llega_a_las_dos_mitades_del_predicado() -> None:
    sql = poblacion_clasificador_sql("x")
    assert "COALESCE(x.analysis_universe, 'technology_observed')" in sql
    assert "x.id_externo NOT IN" in sql
    assert "l." not in sql


@pytest.mark.parametrize(
    "secundarias",
    ['["SAP"]', '["SAP", "ORACLE"]', '["  "]', "[]", '[""]', "null", "SAP", ""],
)
def test_el_patron_sql_de_secundarias_decide_como_etiqueta_humana(secundarias: str) -> None:
    """El SQL decide sin parsear el JSON, para que uno roto no tumbe el dataset. El
    patrón es POSIX y se escribe igual en Postgres que en ``re``."""
    pronuncia = etiqueta_humana("human", 1, None, secundarias) is not None
    assert bool(re.search(PATRON_SECUNDARIAS_CON_TECNOLOGIA, secundarias)) is pronuncia


@pytest.mark.parametrize(
    ("puntuadas", "por_encima", "fuera", "violacion"),
    [
        # Un binario que dice SAP a nueve de cada diez es una constante.
        pytest.param(10_000, 9_064, 0, "no discrimina", id="constante"),
        pytest.param(10_000, 3_000, 0, None, id="por_debajo_de_la_mitad"),
        pytest.param(100, 10, 683_076, "fuera de la población", id="scores_heredados"),
        # Con la columna a NULL no hay veredicto, y no un 0% que parezca una mejora.
        pytest.param(0, 0, 0, None, id="sin_filas_puntuadas"),
    ],
)
def test_umbral_de_discriminacion(puntuadas, por_encima, fuera, violacion) -> None:
    pct = round(100.0 * por_encima / puntuadas, 2) if puntuadas else None
    dentro = {"total": puntuadas, "puntuadas": puntuadas, "por_encima": por_encima}
    medicion = {
        "umbral": UMBRAL_ML_PROBA_ALTA,
        "poblacion": TRAIN_POPULATION_SAP,
        "total_corpus": puntuadas + fuera,
        "puntuadas": puntuadas,
        "por_encima": por_encima,
        "pct_corpus_por_encima": 0.0,
        "pct_puntuadas_por_encima": pct,
        "dentro_poblacion": dentro,
        "fuera_poblacion": {"total": fuera, "puntuadas": fuera, "por_encima": 0},
    }
    violaciones = evaluar({"ml_proba": medicion})
    if violacion is None:
        assert violaciones == []
    else:
        assert any(violacion in v for v in violaciones), violaciones


def test_la_limpieza_de_scores_va_acotada_por_defecto(monkeypatch) -> None:
    """Corre en el cierre de cada ingesta sobre la tabla en la que escribe el
    scraper: sin ``LIMIT`` la bloquearía minutos o la mataría el ``statement_timeout``."""
    conexion = MagicMock()
    conexion.__enter__.return_value = conexion
    monkeypatch.setattr(ml_dataset, "connect", lambda: conexion)

    limpiar_ml_proba_fuera_de_poblacion()

    sql, params = conexion.execute.call_args.args
    assert "LIMIT %s" in sql
    assert tuple(params) == (ml_dataset._LIMPIEZA_BATCH,)
    assert 500 <= ml_dataset._LIMPIEZA_BATCH <= 20_000
