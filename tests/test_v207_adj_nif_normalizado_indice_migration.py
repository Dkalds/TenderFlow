"""v207: ``idx_adj_nif_norm`` sirve a la búsqueda de lo propio por NIF normalizado.

Como con ``v195``: si la expresión de la consulta diverge de la del índice no falla
nada, se recorre la tabla. La corrección es una revisión nueva, no editar ``v207``.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v207_adj_nif_normalizado_indice import NIF_NORMALIZADO_SQL
from db.repositories.competencia_esperada import _NIF_NORMALIZADO
from tests.planes import plan


def test_la_copia_congelada_es_la_expresion_del_filtro() -> None:
    assert _NIF_NORMALIZADO.replace("a.nif", "nif") == NIF_NORMALIZADO_SQL


@pytest.mark.usefixtures("tmp_db")
def test_el_filtro_de_lo_propio_recorre_los_dos_indices() -> None:
    """Empresa **o** NIF: sin índice en una de las dos ramas, se recorre la tabla."""
    sql = (
        "SELECT a.licitacion_id FROM adjudicaciones a "  # noqa: S608 -- constante de código
        f"WHERE a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s)"
    )
    obtenido = plan(sql, ([1], ["B12345674"]))
    assert "idx_adj_nif_norm" in obtenido
    assert "idx_adj_empresa" in obtenido
