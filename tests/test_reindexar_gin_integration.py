"""``scripts/reindexar_gin.sql`` rehace los GIN de ``public`` y limpia lo que dejó un corte.

Va en una base propia: el fichero nombra ``public``, que la suite comparte.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from tests.conftest import _pg_test_url

_FICHERO = Path(__file__).resolve().parents[1] / "scripts" / "reindexar_gin.sql"


def test_integration_rehace_los_gin_y_borra_los_restos_de_un_corte() -> None:
    nombre = f"reindex_{uuid.uuid4().hex[:12]}"
    identificador = sql.Identifier(nombre)
    with psycopg.connect(_pg_test_url(), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identificador))
        try:
            url = make_conninfo(_pg_test_url(), dbname=nombre)
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute("CREATE TABLE t (id int PRIMARY KEY, v tsvector)")
                conn.execute(
                    "INSERT INTO t SELECT g, to_tsvector('n' || g) FROM generate_series(1, 50) g"
                )
                conn.execute("CREATE INDEX idx_t_v ON t USING gin (v)")
                # Un CONCURRENTLY que falla a medias deja el índice inválido, como un corte.
                conn.execute(
                    "CREATE FUNCTION rota(tsvector) RETURNS tsvector IMMUTABLE LANGUAGE plpgsql "
                    "AS $$ BEGIN RAISE EXCEPTION 'corte'; END $$"
                )
                with pytest.raises(psycopg.errors.RaiseException):
                    conn.execute("CREATE INDEX CONCURRENTLY idx_t_v_ccnew ON t USING gin (rota(v))")
                antes = _indices(conn)
                assert antes["idx_t_v_ccnew"][1] is False

                subprocess.run(
                    ["psql", "-X", "-v", "ON_ERROR_STOP=1", url, "-f", str(_FICHERO)],
                    check=True,
                    capture_output=True,
                )

                despues = _indices(conn)
                assert set(despues) == {"idx_t_v", "t_pkey"}
                assert all(valido for _, valido in despues.values())
                # Se rehace el GIN (fichero nuevo) y no se toca el btree.
                assert despues["idx_t_v"][0] != antes["idx_t_v"][0]
                assert despues["t_pkey"][0] == antes["t_pkey"][0]
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(identificador))


def _indices(conn: psycopg.Connection) -> dict[str, tuple[int, bool]]:
    filas = conn.execute(
        "SELECT c.relname, c.relfilenode, i.indisvalid FROM pg_index i "
        "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relnamespace = 'public'::regnamespace"
    ).fetchall()
    return {relname: (fichero, valido) for relname, fichero, valido in filas}
