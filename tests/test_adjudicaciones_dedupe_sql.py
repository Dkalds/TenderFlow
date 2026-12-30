"""El SQL analítico de `db/repositories/adjudicaciones.py` tras sembrar el dedupe.

Sembrar una condición en un constructor de `WHERE` puede desalinear los `%s` con los
parámetros sin dar error: solo resultados incorrectos. Sin Postgres: se captura el SQL.
"""

from __future__ import annotations

import re
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.adjudicaciones import AdjudicacionRepository

# Con licitacion_id NULL, `<>` solo da NULL y la fila caería en silencio.
_MENORES = "(a.licitacion_id IS NULL OR split_part(a.licitacion_id, ':', 1) <> 'placsp_menores')"


def _capture(method: str, **kwargs: Any) -> tuple[str, list[Any]]:
    """El (sql, params) que emite un método del repositorio."""
    captured: dict[str, Any] = {}

    def _execute(sql: str, params: Any = None) -> MagicMock:
        captured["sql"] = re.sub(r"\s+", " ", sql)
        captured["params"] = list(params) if params is not None else []
        return MagicMock(**{"fetchone.return_value": None})

    cursor_ctx = MagicMock()
    cursor_ctx.__enter__.return_value.execute.side_effect = _execute

    with (
        patch("db.repositories.adjudicaciones.connect_read", return_value=cursor_ctx),
        patch("db.repositories.adjudicaciones.rows_to_dicts", return_value=[]),
    ):
        getattr(AdjudicacionRepository(), method)(**kwargs)

    return captured["sql"], captured["params"]


@pytest.mark.parametrize(
    ("metodo", "kwargs"),
    [
        ("load_for_competitors", {}),
        ("load_for_competitors", {"ccaa": "Madrid", "fecha_desde": "2026-01-01"}),
        ("ute_kpis", {"pattern": "UTE"}),
        ("ute_kpis", {"pattern": "UTE", "ccaa_filter": ("Madrid",)}),
        ("ute_top_miembros", {"pattern": "UTE"}),
        ("ute_top_miembros", {"pattern": "UTE", "fecha_hasta": "2026-12-31"}),
        ("ute_evolucion", {"pattern": "UTE"}),
        ("ute_evolucion", {"pattern": "UTE", "ccaa_filter": ("Madrid",)}),
        ("load_ute_rows", {"pattern": "UTE", "limite": 10}),
        ("load_ute_rows", {"pattern": "UTE", "fecha_desde": "2026-01-01", "limite": 10}),
    ],
)
def test_las_analiticas_excluyen_duplicados_y_menores_con_y_sin_filtros(
    metodo: str, kwargs: dict[str, Any]
) -> None:
    sql, params = _capture(metodo, **kwargs)

    assert "licitaciones_duplicados" in sql, "perdió la exclusión de duplicados"
    assert _MENORES in sql, "cuenta los contratos menores"
    assert sql.count("%s") == len(params), sql
    assert " WHERE AND " not in sql
    assert " AND AND " not in sql
    assert not re.search(r"WHERE (ORDER|GROUP|LIMIT|\))", sql), sql


def test_el_dedupe_referencia_la_columna_del_lado_izquierdo_del_join() -> None:
    """Sobre `l.id_externo`, el LEFT JOIN sin licitación daría `NULL NOT IN` y perdería la fila."""
    sql, _ = _capture("load_for_competitors")
    assert "a.licitacion_id NOT IN" in sql
    assert "l.id_externo NOT IN" not in sql
