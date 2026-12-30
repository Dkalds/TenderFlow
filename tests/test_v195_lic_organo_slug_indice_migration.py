"""v195: ``idx_lic_organo_slug`` sirve al filtro de órgano de la superficie pública.

Un índice de expresión solo se usa si la consulta repite su expresión carácter a
carácter; si divergen no falla nada y el filtro vuelve al escaneo completo. La
corrección es una revisión nueva que reconstruya el índice, no editar ``v195``.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v195_lic_organo_slug_indice import ORGANO_SLUG_SQL
from db.repositories.publico import _organo_slug_sql
from tests.planes import plan


def test_la_copia_congelada_es_la_expresion_del_filtro() -> None:
    assert _organo_slug_sql("licitaciones") == ORGANO_SLUG_SQL


@pytest.mark.usefixtures("tmp_db")
def test_el_listado_de_un_organo_recorre_el_indice() -> None:
    sql = f"SELECT l.id_externo FROM licitaciones l WHERE {_organo_slug_sql('l')} = %s"  # noqa: S608 -- constante de código
    assert "idx_lic_organo_slug" in plan(sql, ("ayuntamiento-de-sepulveda",))
