"""Frontera services↔db de ``services/ml/scoring.py`` (ADR-022, ratchet TID251).

Ni conexiones ni SQL, y la división de la baja real —dominio— hecha aquí sobre lo que
da el repositorio. La regla del denominador, contra Postgres, está en
``tests/test_ml_baja_model.py`` (``test_baja_real_*``).
"""

from __future__ import annotations

import ast
import pathlib
import re
from typing import Any
from unittest.mock import patch

import pytest

import services.ml.scoring as scoring

_SQL = re.compile(
    r"\bSELECT\b[\s\S]*?\bFROM\b"
    r"|\bINSERT\s+INTO\b"
    r"|\bUPDATE\s+\w+\s+SET\b"
    r"|\bDELETE\s+FROM\b",
    re.IGNORECASE,
)


def test_ni_abre_conexiones_ni_lleva_sql_crudo():
    """TID251 veta abrir la conexión, no escribir la query."""
    nodos = list(ast.walk(ast.parse(pathlib.Path(scoring.__file__).read_text(encoding="utf-8"))))
    importados = {
        alias.name
        for n in nodos
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("db.")
        for alias in n.names
    }
    literales = [n.value for n in nodos if isinstance(n, ast.Constant) and isinstance(n.value, str)]

    assert not importados & {"connect", "connect_read"}
    # Los docstrings nombran tablas y columnas, pero ninguno arma una sentencia.
    assert not [lit for lit in literales if _SQL.search(lit)]


class _Repo:
    """``PrediccionesRepository`` de mentira para el camino del expediente."""

    def __init__(self, baja: dict[str, Any] | None) -> None:
        self.baja = baja
        self.pedidas: list[str] = []

    def baja_real_de_expediente(self, licitacion_id: str) -> dict[str, Any] | None:
        self.pedidas.append(licitacion_id)
        return self.baja

    def prediccion_materializada(
        self, licitacion_id: str, lote_numero: str | None = None
    ) -> dict[str, Any] | None:
        return None

    def predicciones_por_lote(self, licitacion_id: str) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize(
    "fila",
    [
        None,
        {"presupuesto_efectivo": None, "total_adjudicado": 1_000.0},
        {"presupuesto_efectivo": 1_000.0, "total_adjudicado": None},
        {"presupuesto_efectivo": 0.0, "total_adjudicado": 1_000.0},
    ],
)
def test_sin_denominador_o_sin_adjudicacion_no_hay_baja_real(fila):
    assert scoring._baja_real(_Repo(fila), "X") is None


def test_la_prediccion_del_expediente_pide_la_baja_real_al_repositorio():
    """La baja es la de lo adjudicado sobre el presupuesto efectivo del repositorio."""
    repo = _Repo({"presupuesto_efectivo": 50_000.0, "total_adjudicado": 39_000.0})
    with patch.object(scoring, "PrediccionesRepository", return_value=repo):
        datos = scoring.prediccion_baja("PRE-V65")

    assert datos == {
        "licitacion_id": "PRE-V65",
        "baja_real": pytest.approx(1 - 39_000 / 50_000),
        "importe_adjudicado": 39_000.0,
    }
    assert repo.pedidas == ["PRE-V65"]


def test_sin_prediccion_ni_baja_real_el_expediente_da_none():
    with patch.object(scoring, "PrediccionesRepository", return_value=_Repo(None)):
        assert scoring.prediccion_baja("NADA") is None
