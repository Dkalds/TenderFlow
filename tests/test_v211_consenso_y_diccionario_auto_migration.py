"""v211: la vuelta atrás deja el esquema anterior sin tocar lo que puso una persona."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from db.alembic.versions import v211_consenso_y_diccionario_auto as v211
from db.database import connect
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository
from tests.conftest import _pg_test_url


def test_downgrade_y_upgrade_conservan_los_terminos_de_una_persona(tmp_db: Any) -> None:
    repo = TecnologiasKeywordsRepository()
    repo.upsert(tecnologia="T", keyword="manual-x", origen="manual")
    repo.guardar_auto(tecnologia="T", keyword="auto-x", activa=True, medida={"organos": 20})

    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]
    engine = sa.create_engine(
        _pg_test_url().replace("postgresql://", "postgresql+psycopg://", 1),
        connect_args={"options": f"-csearch_path={esquema},public"},
    )
    existe = sa.text("SELECT to_regclass('etiquetas_consenso') IS NOT NULL")
    try:
        with engine.begin() as conexion:
            with Operations.context(MigrationContext.configure(conexion)):
                v211.downgrade()
            assert conexion.execute(existe).scalar() is False
        with engine.begin() as conexion:
            with Operations.context(MigrationContext.configure(conexion)):
                v211.upgrade()
            assert conexion.execute(existe).scalar() is True
    finally:
        engine.dispose()
    assert [(f["keyword"], f["origen"]) for f in repo.decisiones()] == [("manual-x", "manual")]


def test_la_tabla_queda_con_rls(tmp_db: Any) -> None:
    with connect() as c:
        fila = c.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid = 'etiquetas_consenso'::regclass"
        ).fetchone()
    assert fila[0] is True
