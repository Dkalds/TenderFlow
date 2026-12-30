"""v180: ``contrato_modificaciones``.

Lo que se fija sin base de datos: que la escritura del repositorio casa con sus
columnas. El esquema aplicado lo recorren el escenario CU-38 y la suite con BD.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

from db.repositories.modificaciones import ModificacionContrato

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v180_contrato_modificaciones.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v180_contrato_modificaciones", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _sql_emitido(funcion: str) -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_las_columnas_son_las_que_escribe_el_repositorio() -> None:
    (create,) = [s for s in _sql_emitido("upgrade") if "CREATE TABLE" in s]
    columnas = set(re.findall(r"^\s+([a-z_]+) (?:text|double precision|bigint)", create, re.M))

    assert columnas - {"id"} == set(ModificacionContrato.__dataclass_fields__)
    assert "clave text NOT NULL UNIQUE" in create
    # Borrar el expediente deja la modificación sin enlazar; una re-key la arrastra.
    assert "ON DELETE SET NULL ON UPDATE CASCADE" in create
