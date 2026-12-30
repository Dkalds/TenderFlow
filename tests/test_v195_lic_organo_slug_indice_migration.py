"""v195: ``idx_lic_organo_slug`` sobre el slug de órgano de la superficie pública.

Un índice de expresión solo se usa si la expresión de la consulta coincide
carácter a carácter con la suya; si divergen no falla nada, el filtro de órgano
vuelve al escaneo completo con regexp. La migración congela su copia (no importa
la app), así que aquí se fija que esa copia es la de
``db.repositories.publico._organo_slug_sql`` y que el listado de un órgano la
recorre en la base migrada. Si diverge, la corrección es una revisión nueva que
reconstruya el índice, no editar ``v195``.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v195_lic_organo_slug_indice import ORGANO_SLUG_SQL
from db.database import connect
from db.repositories.publico import _organo_slug_sql


def test_la_copia_congelada_es_la_expresion_del_filtro() -> None:
    """El alias de la migración es el nombre de la tabla; en la consulta, ``l``."""
    assert _organo_slug_sql("licitaciones") == ORGANO_SLUG_SQL


@pytest.mark.usefixtures("tmp_db")
def test_el_listado_de_un_organo_recorre_el_indice() -> None:
    """Con ``enable_seqscan`` apagado el plan solo puede usar un índice que case.

    Con cuatro filas el planificador elegiría el escaneo igualmente; apagarlo
    prueba que la expresión del filtro y la del índice son la misma, que es lo
    que se puede romper.
    """
    # S608 no aplica: la expresión es constante de código y el slug va ligado.
    sql = "SELECT l.id_externo FROM licitaciones l WHERE " + _organo_slug_sql("l") + " = %s"  # noqa: S608
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        plan = "\n".join(
            str(f[0])
            for f in c.execute("EXPLAIN " + sql, ("ayuntamiento-de-sepulveda",)).fetchall()
        )
    assert "idx_lic_organo_slug" in plan
