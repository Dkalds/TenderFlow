"""La consulta que construye ``hybrid_search_docs``, con una conexión falsa.

La fusión ejecutándose sobre ``documento_chunks`` está en
``tests/test_search_semantic_hybrid.py``.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.repositories.base import ambito_busqueda_sql, pg_vector_literal
from db.search_backend import RRF_K, fusion_weights, hybrid_search_docs
from db.sql_fragments import tecnologia_en_csv_sql

_QVEC = "[0.1,0.2]"


@pytest.mark.parametrize(
    ("vector", "literal"),
    [([0.1, 0.2, 0.3], "[0.1,0.2,0.3]"), ([], "[]"), ([1, 2], "[1.0,2.0]")],
)
def test_pg_vector_literal(vector: list[float], literal: str) -> None:
    assert pg_vector_literal(vector) == literal


def _consulta(**kwargs: Any) -> tuple[str, list[Any]]:
    """El SQL y los parámetros que llegan a la conexión."""
    conn = MagicMock()
    conn.execute.return_value.configure_mock(description=(), **{"fetchall.return_value": []})
    hybrid_search_docs("q", [0.1, 0.2], conn=conn, **kwargs)
    sql, params = conn.execute.call_args.args
    assert sql.count("%s") == len(params)
    return sql, params


_W_FTS, _W_VEC = fusion_weights(0.7)


@pytest.mark.parametrize(
    ("kwargs", "params"),
    [
        pytest.param(
            {"limit": 7, "candidate_k": 30},
            # ts_rank_cd y @@ | fts LIMIT | vec ROW_NUMBER y ORDER BY | vec LIMIT | fusión | LIMIT
            ["q", "q", 30, _QVEC, _QVEC, 30, RRF_K, 7],
            id="sin filtros",
        ),
        pytest.param(
            {"ccaa": ["Madrid"], "tecnologia": ["SAP"], "limit": 5, "candidate_k": 20},
            ["q", "q", "Madrid", "SAP", 20, _QVEC, "Madrid", "SAP", _QVEC, 20, RRF_K, 5],
            id="con filtros",
        ),
        pytest.param(
            {"tecnologia": ["SAP"], "limit": 5, "candidate_k": 20, "alpha": 0.7},
            [_W_FTS, "q", "q", "SAP", 20, _W_VEC, _QVEC, "SAP", _QVEC, 20, RRF_K, 5],
            id="con filtros y alpha",
        ),
    ],
)
def test_orden_de_los_parametros(kwargs: dict[str, Any], params: list[Any]) -> None:
    assert _consulta(**kwargs)[1] == params


def test_alpha_pondera_la_fusion_y_el_rag_no_lo_nota() -> None:
    """Sin ``alpha`` (la consulta de ``/ask``) no hay ni columna de peso ni filtro."""
    sin_alpha, _ = _consulta()
    assert "<=> %s::halfvec" in sin_alpha  # el tipo del índice: con otro no lo usaría
    assert "SUM(1.0 / (%s + rnk))" in sin_alpha
    assert "AS w" not in sin_alpha
    assert "WHERE f.rrf_score > 0" not in sin_alpha

    con_alpha, _ = _consulta(alpha=0.0)
    assert "SUM(w / (%s + rnk))" in con_alpha
    # En los extremos una lista pesa 0: sus documentos exclusivos no ocupan plazas del LIMIT.
    assert "WHERE f.rrf_score > 0" in con_alpha


def _cte(sql: str, nombre: str) -> str:
    """Cuerpo del CTE ``nombre``, hasta su paréntesis de cierre."""
    inicio = sql.index(f"{nombre} AS (") + len(f"{nombre} AS (")
    nivel = 1
    for i in range(inicio, len(sql)):
        nivel += {"(": 1, ")": -1}.get(sql[i], 0)
        if nivel == 0:
            return sql[inicio:i]
    raise AssertionError(f"el CTE {nombre} no se cierra")


def test_los_filtros_acotan_las_dos_listas_de_la_fusion() -> None:
    """Sin ellos en la vectorial, ``/ask`` filtrado por SAP citaba pliegos de otra tecnología."""
    filtros: dict[str, Any] = {
        "ccaa": ["Galicia", "Madrid"],
        "tecnologia": ["SAP"],
        "fecha_desde": "2026-01-01",
        "fecha_hasta": "2026-06-30",
    }
    sql, _ = _consulta(**filtros)
    fts, vec = _cte(sql, "fts_ranked"), _cte(sql, "vec_ranked")

    assert "JOIN licitaciones l ON l.id_externo = d.licitacion_id" in vec
    clausulas, _ = ambito_busqueda_sql("l", **filtros)
    # El CSV de la fila, no igualdad: «ERP,SAP» también es SAP.
    assert tecnologia_en_csv_sql("l.tecnologia", n=1) in clausulas
    for clausula in clausulas:
        assert clausula in fts, clausula
        assert clausula in vec, clausula

    assert "licitaciones" not in _cte(_consulta()[0], "vec_ranked"), "sin filtros, ni un JOIN"


def test_el_csv_y_la_lista_dan_la_misma_consulta() -> None:
    """``/ask`` manda listas; otros llamantes, el CSV de la barra de ámbito, un
    parámetro por código."""
    sql, params = _consulta(ccaa="Madrid", tecnologia="SAP, ORACLE")

    assert (sql, params) == _consulta(ccaa=["Madrid"], tecnologia=["SAP", "ORACLE"])
    assert params[:5] == ["q", "q", "Madrid", "SAP", "ORACLE"]
    assert tecnologia_en_csv_sql("l.tecnologia", n=2) in sql


def test_los_documentos_conservan_el_orden_y_traen_sus_fragmentos() -> None:
    chunks = [{"chunk_id": 1, "chunk_index": 0, "texto": "fragmento"}]
    conn = MagicMock()
    conn.execute.return_value.description = (("id_externo",), ("rrf_score",), ("chunks",))
    conn.execute.return_value.fetchall.return_value = [
        ("EXP-A", 0.05, chunks),
        # Algunos drivers devuelven json/jsonb sin parsear.
        ("EXP-B", 0.03, json.dumps(chunks)),
        # Solo la encontró el FTS: el LEFT JOIN no trae fragmentos.
        ("EXP-C", 0.02, None),
    ]

    docs = hybrid_search_docs("q", [0.1], conn=conn)

    assert [(d["id_externo"], d["rrf_score"], d["chunks"]) for d in docs] == [
        ("EXP-A", 0.05, chunks),
        ("EXP-B", 0.03, chunks),
        ("EXP-C", 0.02, []),
    ]


def test_un_fallo_de_la_consulta_no_pasa_por_lista_vacia() -> None:
    conn = MagicMock()
    conn.execute.side_effect = RuntimeError("relation documento_chunks does not exist")

    with pytest.raises(RuntimeError, match="documento_chunks"):
        hybrid_search_docs("q", [0.1], conn=conn)
