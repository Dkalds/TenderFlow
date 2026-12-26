"""v204: importe máximo, provincia y ventana de cierre en ``watchlist_rules``.

Lo que se fija: encadena con ``v203``, en la base migrada las cuatro columnas
existen con su tipo y admiten ``NULL``, y bajar y volver a subir conserva las
reglas que había.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

from db.database import connect

_TIPOS = {
    "max_importe": "double precision",
    "provincia": "text",
    "cierre_desde": "date",
    "cierre_hasta": "date",
}


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v204_watchlist_rules_ambito")


def _columnas(c: Any) -> dict[str, str]:
    filas = c.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'watchlist_rules' "
        "AND column_name = ANY(%s) AND is_nullable = 'YES' AND column_default IS NULL",
        (list(_TIPOS),),
    ).fetchall()
    return {str(f[0]): str(f[1]) for f in filas}


def test_encadena_con_v203() -> None:
    modulo = _migracion()
    assert modulo.revision == "v204_watchlist_rules_ambito"
    assert modulo.down_revision == "v203_perfil_por_organizacion"


def test_baja_y_sube_sin_perder_las_reglas(tmp_db: object) -> None:
    modulo = _migracion()
    with connect() as c:
        assert _columnas(c) == _TIPOS
        c.execute("INSERT INTO watchlist_rules (user_key, keyword) VALUES ('k', 'SAP')")
        with patch.object(modulo, "op") as op_falso:
            op_falso.execute.side_effect = c.execute
            modulo.downgrade()
            assert _columnas(c) == {}
            modulo.upgrade()
            modulo.upgrade()  # repetible
        assert _columnas(c) == _TIPOS
        fila = c.execute("SELECT keyword, provincia, max_importe FROM watchlist_rules").fetchone()
        assert fila is not None and tuple(fila) == ("SAP", None, None)
