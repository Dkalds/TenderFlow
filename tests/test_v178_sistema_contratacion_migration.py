"""v178: ``sistema_contratacion`` y ``marco_ref`` en ``licitaciones``.

Lo que se fija sin base de datos: que el ``CHECK`` admite todo el vocabulario de
``shared.sistema_contratacion``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v178_sistema_contratacion.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v178_sistema_contratacion", _RUTA)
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


def test_el_check_admite_los_valores_del_vocabulario() -> None:
    from shared.sistema_contratacion import SISTEMAS

    (check,) = [s for s in _sql_emitido("upgrade") if "ADD CONSTRAINT" in s]
    assert all(f"'{valor}'" in check for valor in SISTEMAS)
