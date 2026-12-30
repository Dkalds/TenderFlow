"""v207: ``idx_adj_nif_norm`` sobre el NIF normalizado de ``adjudicaciones``.

Como con ``v195``, un índice de expresión solo se usa si la consulta repite su
expresión; si divergen no falla nada, la búsqueda de lo propio vuelve a recorrer
la tabla entera. La migración congela su copia, así que aquí se fija que es la de
``db.repositories.competencia_esperada`` y que el filtro la recorre. Si diverge,
la corrección es una revisión nueva, no editar ``v207``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from db.database import connect
from db.repositories.competencia_esperada import _NIF_NORMALIZADO

_REVISION = "v207_adj_nif_normalizado_indice"
_RUTA = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions" / f"{_REVISION}.py"


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location(_REVISION, _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_encadena_con_v206_y_copia_la_expresion_del_filtro() -> None:
    modulo = _cargar()
    assert modulo.revision == _REVISION
    assert modulo.down_revision == "v206_autovacuum_adjudicaciones"
    assert _NIF_NORMALIZADO.replace("a.nif", "nif") == modulo.NIF_NORMALIZADO_SQL


@pytest.mark.usefixtures("tmp_db")
def test_el_filtro_de_lo_propio_recorre_los_dos_indices() -> None:
    """Empresa **o** NIF: sin índice en una de las dos ramas, se recorre la tabla.

    Con ``enable_seqscan`` apagado el plan solo puede usar índices que casen, que
    es lo que se puede romper; con una tabla vacía elegiría el escaneo igual.
    """
    # S608 no aplica: la expresión es constante de código y los valores van ligados.
    sql = (
        "SELECT a.licitacion_id FROM adjudicaciones a "  # noqa: S608
        f"WHERE a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s)"
    )
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        plan = "\n".join(
            str(f[0]) for f in c.execute("EXPLAIN " + sql, ([1], ["B12345674"])).fetchall()
        )
    assert "idx_adj_nif_norm" in plan
    assert "idx_adj_empresa" in plan
