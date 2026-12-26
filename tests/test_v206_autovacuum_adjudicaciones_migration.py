"""v206: ``adjudicaciones`` se limpia al 2 % de filas muertas, y ``downgrade`` lo deshace."""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect

_UMBRAL = "autovacuum_vacuum_scale_factor=0.02"


def _correr(funcion: str, ejecutar: Any, *, dialecto: str = "postgresql") -> None:
    modulo = importlib.import_module("db.alembic.versions.v206_autovacuum_adjudicaciones")
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = ejecutar
        getattr(modulo, funcion)()


def test_fuera_de_postgres_no_emite_nada() -> None:
    emitido: list[str] = []
    _correr("upgrade", emitido.append, dialecto="sqlite")
    _correr("downgrade", emitido.append, dialecto="sqlite")
    assert emitido == []


@pytest.mark.schema_propio  # cambia los parámetros de la tabla
def test_ida_y_vuelta(tmp_db: tuple[ModuleType, Any]) -> None:
    with connect() as c:

        def opciones() -> list[str]:
            fila = c.execute(
                "SELECT reloptions FROM pg_class WHERE oid = 'adjudicaciones'::regclass"
            ).fetchone()
            return fila[0] or []

        assert _UMBRAL in opciones()  # la cadena de Alembic ya lo ha aplicado
        _correr("downgrade", c.execute)
        assert not [o for o in opciones() if o.startswith("autovacuum_vacuum")]
        _correr("upgrade", c.execute)
        assert _UMBRAL in opciones()
