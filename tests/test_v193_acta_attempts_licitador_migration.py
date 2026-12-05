"""v193: ``acta_extracciones.attempts`` e ``idx_acta_puntuaciones_licitador``.

Lo que se fija: encadena con ``v192``; añade la columna entera ``NOT NULL`` con
``DEFAULT 0`` y el índice por ``licitador_normalizado``; el downgrade quita los
dos; fuera de Postgres no hace nada; y en la base migrada a head existen.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

from db.database import connect

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v193_acta_attempts_licitador.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v193_acta_attempts_licitador", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _op_falso(funcion: str, *, dialecto: str = "postgresql") -> MagicMock:
    modulo = _cargar()
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        getattr(modulo, funcion)()
    return op_falso


def test_encadena_con_v192() -> None:
    modulo = _cargar()
    assert modulo.revision == "v193_acta_attempts_licitador"
    assert modulo.down_revision == "v192_api_keys_validar_dueno"


def test_anade_attempts_no_nula_con_default_cero() -> None:
    op_falso = _op_falso("upgrade")
    (llamada,) = op_falso.add_column.call_args_list
    tabla, columna = llamada.args
    assert tabla == "acta_extracciones"
    assert columna.name == "attempts"
    assert columna.nullable is False
    assert str(columna.server_default.arg) == "0"


def test_crea_el_indice_por_licitador() -> None:
    op_falso = _op_falso("upgrade")
    op_falso.create_index.assert_called_once_with(
        "idx_acta_puntuaciones_licitador", "acta_puntuaciones", ["licitador_normalizado"]
    )


def test_downgrade_quita_indice_y_columna() -> None:
    op_falso = _op_falso("downgrade")
    op_falso.drop_index.assert_called_once_with(
        "idx_acta_puntuaciones_licitador", table_name="acta_puntuaciones"
    )
    op_falso.drop_column.assert_called_once_with("acta_extracciones", "attempts")


def test_fuera_de_postgres_no_hace_nada() -> None:
    op_falso = _op_falso("upgrade", dialecto="sqlite")
    op_falso.add_column.assert_not_called()
    op_falso.create_index.assert_not_called()


def test_la_base_migrada_tiene_columna_e_indice(tmp_db: tuple[ModuleType, Path]) -> None:
    # `current_schema()`: con xdist la base tiene un schema por worker además
    # de `public`, y sin acotar `fetchone()` devolvía el de cualquiera.
    with connect() as c:
        columna = c.execute(
            "SELECT is_nullable, column_default FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'acta_extracciones' AND column_name = 'attempts'"
        ).fetchone()
        indice = c.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND indexname = 'idx_acta_puntuaciones_licitador'"
        ).fetchone()
    assert columna is not None
    assert (columna[0], str(columna[1])) == ("NO", "0")
    assert indice is not None
    assert "(licitador_normalizado)" in indice[0]
