"""El índice de v146 y la expresión con la que las cuentas casan órganos son la misma.

Si divergen no falla nada visible: el planificador ignora el índice funcional y
/cuentas vuelve al escaneo completo. La corrección **no** es tocar la constante
de v146 —describe el índice que existe en producción—: es una revisión nueva que
lo reconstruya, y apuntar ``_revision`` a ella.
"""

from __future__ import annotations

import contextlib
from importlib import import_module
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from db.repositories import cuentas
from db.sql_fragments import fold_expr, organo_normalizado_sql

_revision = import_module("db.alembic.versions.v146_lic_organo_norm_index")


def _sql_emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    emitido: list[str] = []
    with patch.object(_revision, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(_revision, funcion)()
    return emitido


def test_el_indice_indexa_la_expresion_con_la_que_casan_las_cuentas() -> None:
    assert organo_normalizado_sql("licitaciones") == _revision._ORGANO_NORMALIZADO_SQL


def test_upgrade_construye_sin_bloquear_ni_morir_por_timeout() -> None:
    """El scraper sigue escribiendo mientras se construye, y tarda más que los 30 s
    del rol. ``ANALYZE`` al final, para que el planificador sepa que existe."""
    emitido = _sql_emitido("upgrade")

    assert "SET statement_timeout = 0" in emitido
    crear = next(s for s in emitido if s.startswith("CREATE INDEX"))
    assert "CONCURRENTLY" in crear
    assert "IF NOT EXISTS idx_lic_organo_norm " in crear
    assert organo_normalizado_sql("licitaciones") in crear
    assert emitido[-1] == "ANALYZE licitaciones"


def test_downgrade_retira_el_indice_tambien_sin_bloquear() -> None:
    assert _sql_emitido("downgrade") == ["DROP INDEX CONCURRENTLY IF EXISTS idx_lic_organo_norm"]


@pytest.mark.parametrize("funcion", ["upgrade", "downgrade"])
def test_fuera_de_postgres_no_emite_nada(funcion: str) -> None:
    assert _sql_emitido(funcion, dialecto="sqlite") == []


def test_el_buscador_de_organos_lleva_la_expresion_del_trigram_de_v143(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin el predicado de ``idx_lic_organo_plegado_trgm`` (v143, fijado en
    ``tests/test_indices_busqueda.py``) cada tecla del buscador recorre la tabla: la
    clave de las cuentas lleva ``btrim``/``nullif`` y no casa con el trigram."""
    llamadas: list[tuple[str, tuple[Any, ...]]] = []

    def _ejecutar(sql: str, params: tuple[Any, ...]) -> SimpleNamespace:
        llamadas.append((sql, params))
        return SimpleNamespace(description=[], fetchall=list)

    conexion = SimpleNamespace(execute=_ejecutar)
    monkeypatch.setattr(cuentas, "connect_read", lambda: contextlib.nullcontext(conexion))

    assert cuentas.CuentasRepository().buscar_organos(7, "  Madrid ", 20) == []

    ((sql, params),) = llamadas
    assert f"WHERE {fold_expr('l.organo_contratacion')} LIKE %s " in sql
    assert f"AND {organo_normalizado_sql('l')} LIKE %s " in sql
    assert params == ("%madrid%", "%madrid%", 20, 7)
