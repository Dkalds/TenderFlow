"""v211: la vuelta atrás deja el esquema anterior sin tocar lo que puso una persona."""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v211_consenso_y_diccionario_auto")


@pytest.mark.parametrize("funcion", ["upgrade", "downgrade"])
def test_fuera_de_postgres_no_hace_nada(funcion: str) -> None:
    modulo = _migracion()
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "sqlite"
        getattr(modulo, funcion)()
        op_falso.execute.assert_not_called()
        op_falso.create_table.assert_not_called()


def test_downgrade_y_upgrade_conservan_los_terminos_de_una_persona(tmp_db: Any) -> None:
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    repo = TecnologiasKeywordsRepository()
    repo.upsert(tecnologia="T", keyword="manual-x", origen="manual")
    repo.guardar_auto(tecnologia="T", keyword="auto-x", activa=True, medida={"organos": 20})

    modulo = _migracion()
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()
    assert esquema is not None
    from tests.conftest import _pg_test_url

    engine = sa.create_engine(
        _pg_test_url().replace("postgresql://", "postgresql+psycopg://", 1),
        connect_args={"options": f"-csearch_path={esquema[0]},public"},
    )
    try:
        for funcion in ("downgrade", "upgrade"):
            with engine.begin() as conexion:
                with Operations.context(MigrationContext.configure(conexion)):
                    getattr(modulo, funcion)()
                existe = conexion.execute(
                    sa.text("SELECT to_regclass('etiquetas_consenso') IS NOT NULL")
                ).scalar()
                assert existe is (funcion == "upgrade")
    finally:
        engine.dispose()
    assert [(f["keyword"], f["origen"]) for f in repo.decisiones()] == [("manual-x", "manual")]


def test_la_tabla_queda_con_rls(tmp_db: Any) -> None:
    with connect() as c:
        fila = c.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid = 'etiquetas_consenso'::regclass"
        ).fetchone()
    assert fila is not None and fila[0] is True
