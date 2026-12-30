"""Las dos fases de ``candidatos_desacuerdo``, sin BD: qué se le pide a cada una.

Lo que devuelve el SQL se prueba en ``tests/test_revision_ti_desacuerdo.py``. Aquí, que
la fase B —que recorre ``licitaciones``— solo corre si A no llena el cupo, y acotada.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from db.repositories import revision_ti


def _pedidos(
    monkeypatch: pytest.MonkeyPatch, limite: int, *fases: list[tuple[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(filas, parámetros de cada consulta)``; cada consulta devuelve su fase."""
    pendientes = list(fases)
    parametros: list[dict[str, Any]] = []

    def execute(_sql: str, params: dict[str, Any]) -> SimpleNamespace:
        parametros.append(params)
        filas = pendientes.pop(0)
        return SimpleNamespace(description=[("id_externo",), ("motivo",)], fetchall=lambda: filas)

    conexion = contextlib.nullcontext(SimpleNamespace(execute=execute))
    monkeypatch.setattr(revision_ti, "connect_read", lambda: conexion)
    return revision_ti.candidatos_desacuerdo(limite), parametros


def test_si_la_fase_a_llena_el_cupo_no_se_mira_la_zona_dudosa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fase_a = [("A", "llm_no_reglas_si"), ("B", "llm_si_reglas_no")]

    filas, (unica,) = _pedidos(monkeypatch, 2, fase_a)

    assert [f["id_externo"] for f in filas] == ["A", "B"]
    assert unica["limit"] == 2
    # Orden de gravedad con el que ordena el SQL.
    assert unica["motivos"] == [
        "muestra_evaluacion",
        "llm_no_reglas_si",
        "llm_si_reglas_no",
        "llm_no_cpv_si",
        "familias_distintas",
        "legado",
        "lecturas_en_desacuerdo",
        "modelo_dudoso",
    ]


def test_la_zona_dudosa_rellena_solo_lo_que_falta_sin_repetir_y_reciente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def desde() -> str:
        hace = datetime.now(UTC) - timedelta(days=revision_ti.VENTANA_DUDOSO_DIAS)
        return hace.date().isoformat()

    antes = desde()
    filas, (_, fase_b) = _pedidos(
        monkeypatch, 5, [("A", "llm_no_reglas_si")], [("F", "modelo_dudoso")]
    )

    assert [f["id_externo"] for f in filas] == ["A", "F"]
    assert fase_b["faltan"] == 4
    assert fase_b["excluir"] == ["A"]
    # `antes` y el `desde()` de después cubren un cambio de día a mitad de la llamada.
    assert fase_b["desde"] in {antes, desde()}
