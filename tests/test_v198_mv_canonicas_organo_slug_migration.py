"""v198: la vista de canónicas lleva el órgano y su slug.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``. Aquí, que la página de un órgano
recorre el índice nuevo.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from db.database import connect
from db.repositories.publico import PublicoRepository


@pytest.mark.usefixtures("tmp_db")
def test_la_pagina_de_un_organo_recorre_su_indice_ya_ordenada() -> None:
    """Sin ``Sort``: el índice da el orden, y ``LIMIT`` corta en la primera página.

    Se explica la consulta que emite ``listar``, no una copia. Con la base vacía
    el planificador elegiría otra cosa; apagar las alternativas deja solo ver si
    el filtro y el orden casan con el índice.
    """
    with connect() as c:
        espia = MagicMock(wraps=c)
        PublicoRepository().listar(organo_slug="ayuntamiento-de-x", limite=25, conn=espia)
        sql, params = espia.execute.call_args.args
        for camino in ("seqscan", "bitmapscan", "hashjoin", "mergejoin"):
            c.execute(f"SET LOCAL enable_{camino} = off")
        plan = "\n".join(str(f[0]) for f in c.execute("EXPLAIN " + sql, params).fetchall())
    assert "idx_licitaciones_canonicas_organo" in plan
    assert "Sort" not in plan
