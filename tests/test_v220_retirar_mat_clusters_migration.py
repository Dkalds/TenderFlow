"""v220: retira ``mat_clusters``.

Lo que se fija: encadena con ``v219``, la base migrada ya no tiene la tabla, bajar
devuelve la que había en ``v219`` y subir la borra también con filas.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v220_retirar_mat_clusters")


def _existe(c: Any) -> bool:
    return bool(c.execute("SELECT to_regclass('mat_clusters') IS NOT NULL").fetchone()[0])


def test_encadena_con_v219() -> None:
    modulo = _migracion()
    assert modulo.revision == "v220_retirar_mat_clusters"
    assert modulo.down_revision == "v219_totp_ultimo_contador"


@pytest.mark.schema_propio  # recrea la tabla retirada
def test_ida_y_vuelta(tmp_db: object) -> None:
    modulo = _migracion()
    with connect() as c, patch.object(modulo, "op") as op_falso:
        op_falso.execute.side_effect = c.execute
        assert not _existe(c)

        modulo.downgrade()
        assert [
            tuple(fila)
            for fila in c.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'mat_clusters' "
                "ORDER BY ordinal_position"
            ).fetchall()
        ] == [
            ("id_externo", "text", "NO"),
            ("cluster_id", "integer", "NO"),
            ("cluster_label", "text", "NO"),
            ("updated_at", "text", "NO"),
        ]
        assert {
            fila[0]: fila[1].split(" USING ")[1]
            for fila in c.execute(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = current_schema() AND tablename = 'mat_clusters'"
            ).fetchall()
        } == {
            "mat_clusters_pkey": "btree (id_externo)",
            "idx_mat_clusters_cluster": "btree (cluster_id)",
        }
        assert c.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid = 'mat_clusters'::regclass"
        ).fetchone()[0]

        c.execute("INSERT INTO mat_clusters VALUES ('x', 1, 'etiqueta', '2026-11-07')")
        modulo.upgrade()
        modulo.upgrade()  # repetible
        assert not _existe(c)
