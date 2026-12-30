"""v208: en la vista de canónicas, un expediente cerrado de PSCP no tapa a su relanzamiento.

Que el cuerpo nuevo sea el que componen los fragmentos lo fija
``tests/test_mv_canonicas_definicion.py``, y que la vista elija el relanzamiento,
``tests/test_canonica_orden_pg.py``. Aquí, que la gemela se busca por el índice.
"""

from __future__ import annotations

import importlib

from db.sql_fragments import clave_canonica_sql


def test_la_gemela_se_busca_por_la_expresion_del_indice() -> None:
    """Sin la expresión exacta de ``idx_lic_clave_canonica_v101``, el EXISTS recorre la tabla."""
    v208 = importlib.import_module("db.alembic.versions.v208_mv_canonicas_relanzamiento_pscp")
    assert v208._huella("licitaciones") == clave_canonica_sql("licitaciones")
