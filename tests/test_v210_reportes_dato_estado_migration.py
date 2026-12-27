"""v210: los reportes de dato guardan en qué acabaron, y ``downgrade`` lo deshace."""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.database import connect

_COLUMNAS = {
    "reporte_estado",
    "reporte_resuelto_por",
    "reporte_resuelto_en",
    "reporte_intentos",
    "reporte_huella",
}


def _correr(funcion: str, ejecutar: Any, *, dialecto: str = "postgresql") -> None:
    modulo = importlib.import_module("db.alembic.versions.v210_reportes_dato_estado")
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = ejecutar
        getattr(modulo, funcion)()


def test_fuera_de_postgres_no_emite_nada() -> None:
    emitido: list[str] = []
    _correr("upgrade", emitido.append, dialecto="sqlite")
    _correr("downgrade", emitido.append, dialecto="sqlite")
    assert emitido == []


@pytest.mark.schema_propio  # cambia las columnas de la tabla
def test_ida_y_vuelta(tmp_db: tuple[ModuleType, Any]) -> None:
    with connect() as c:

        def columnas() -> set[str]:
            filas = c.execute(
                "SELECT attname FROM pg_attribute "
                "WHERE attrelid = 'ml_feedback'::regclass AND NOT attisdropped"
            ).fetchall()
            return {str(f[0]) for f in filas} & _COLUMNAS

        assert columnas() == _COLUMNAS  # la cadena de Alembic ya lo ha aplicado
        _correr("downgrade", c.execute)
        assert columnas() == set()
        _correr("upgrade", c.execute)
        _correr("upgrade", c.execute)  # reejecutarla no falla
        assert columnas() == _COLUMNAS


def test_un_estado_que_no_existe_se_rechaza(tmp_db: tuple[ModuleType, Any]) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, nota, source, created_at, "
            "reporte_estado) VALUES ('X', 0, '', 'reporte:importe', '2026-12-26', 'resuelto')"
        )
