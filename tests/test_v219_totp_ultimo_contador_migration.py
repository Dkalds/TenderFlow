"""v219: ``totp_secrets.last_counter``, el último código TOTP aceptado.

Lo que se fija: encadena con ``v218``, en la base migrada la columna existe y
admite ``NULL``, y bajar y volver a subir conserva los secretos que había.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

from db.database import connect
from db.totp import get_totp_secret, save_totp_secret


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v219_totp_ultimo_contador")


def _columna(c: Any) -> tuple[str, str] | None:
    fila = c.execute(
        "SELECT data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'totp_secrets' "
        "AND column_name = 'last_counter'"
    ).fetchone()
    return None if fila is None else (str(fila[0]), str(fila[1]))


def test_encadena_con_v218() -> None:
    modulo = _migracion()
    assert modulo.revision == "v219_totp_ultimo_contador"
    assert modulo.down_revision == "v218_costes_y_biblioteca"


def test_baja_y_sube_sin_perder_los_secretos(tmp_db: object) -> None:
    modulo = _migracion()
    save_totp_secret(7, "GUARDADO", confirmed=True)
    with connect() as c:
        assert _columna(c) == ("bigint", "YES")
        with patch.object(modulo, "op") as op_falso:
            op_falso.execute.side_effect = c.execute
            modulo.downgrade()
            assert _columna(c) is None
            modulo.upgrade()
            modulo.upgrade()  # repetible
        assert _columna(c) == ("bigint", "YES")
    guardado = get_totp_secret(7)
    assert guardado is not None and guardado["confirmed"] is True
