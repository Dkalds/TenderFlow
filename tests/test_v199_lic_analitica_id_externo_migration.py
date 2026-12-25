"""v199: ``idx_lic_analitica`` incluye ``id_externo``.

Qué columnas tiene que cubrir lo fija ``tests/test_v144_indices_analitica.py``
contra las consultas. Aquí, que el cambio de índice nunca deja la tabla sin
ninguno de los dos y que un intento fallido se puede repetir.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect


def _migracion(nombre: str = "v199_lic_analitica_id_externo") -> Any:
    return importlib.import_module(f"db.alembic.versions.{nombre}")


def _emitido(
    funcion: str, *, dialecto: str = "postgresql", valido: bool | None = None
) -> list[str]:
    """``valido``: cómo está el índice nuevo antes de empezar (``None`` = no existe)."""
    modulo = _migracion()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.get_bind.return_value.exec_driver_sql.return_value.fetchone.return_value = (
            None if valido is None else (valido,)
        )
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_encadena_con_v198() -> None:
    modulo = _migracion()
    assert modulo.revision == "v199_lic_analitica_id_externo"
    assert modulo.down_revision == "v198_mv_canonicas_organo_slug"


def test_solo_suma_id_externo_a_las_columnas_de_v144() -> None:
    modulo = _migracion()
    assert _migracion("v144_lic_indices_analitica").COLUMNAS_CUBIERTAS == modulo.COLUMNAS_V144
    assert (*modulo.COLUMNAS_V144, "id_externo") == modulo.COLUMNAS_CUBIERTAS


@pytest.mark.parametrize(
    ("funcion", "columnas"),
    [("upgrade", "COLUMNAS_CUBIERTAS"), ("downgrade", "COLUMNAS_V144")],
)
def test_crea_el_nuevo_antes_de_tirar_el_viejo(funcion: str, columnas: str) -> None:
    incluidas = ", ".join(getattr(_migracion(), columnas))
    assert _emitido(funcion) == [
        "SET statement_timeout = 0",
        "SET lock_timeout = '30s'",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_lic_analitica_v199 "
        f"ON licitaciones (fecha_publicacion) INCLUDE ({incluidas})",
        "DROP INDEX CONCURRENTLY IF EXISTS idx_lic_analitica",
        "ALTER INDEX idx_lic_analitica_v199 RENAME TO idx_lic_analitica",
        "RESET lock_timeout",
        "RESET statement_timeout",
    ]


def test_un_indice_invalido_de_un_intento_fallido_se_tira_antes_de_crearlo() -> None:
    """Si no, el ``IF NOT EXISTS`` del reintento lo daría por bueno."""
    tirar = "DROP INDEX CONCURRENTLY IF EXISTS idx_lic_analitica_v199"
    emitido = _emitido("upgrade", valido=False)
    crear = next(i for i, s in enumerate(emitido) if s.startswith("CREATE INDEX"))
    assert emitido.index(tirar) < crear
    assert tirar not in _emitido("upgrade", valido=True)


def test_fuera_de_postgres_no_emite_nada() -> None:
    assert _emitido("upgrade", dialecto="sqlite") == []
    assert _emitido("downgrade", dialecto="sqlite") == []


@pytest.mark.usefixtures("tmp_db")
def test_en_la_base_migrada_queda_un_solo_indice_valido_con_la_columna() -> None:
    with connect() as c:
        filas = c.execute(
            "SELECT c.relname, i.indisvalid, pg_get_indexdef(i.indexrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            # Los tests en paralelo comparten catálogo: solo el schema de este.
            "WHERE c.relname LIKE 'idx_lic_analitica%' "
            "AND c.relnamespace = current_schema()::regnamespace"
        ).fetchall()
    [(nombre, valido, definicion)] = [tuple(f) for f in filas]
    assert nombre == "idx_lic_analitica"
    assert valido
    # `v200` añade `fuente` detrás.
    assert "tecnologia, id_externo" in definicion
