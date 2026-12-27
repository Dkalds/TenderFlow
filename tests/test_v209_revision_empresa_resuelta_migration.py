"""v209: ``empresa_review_queue.empresa_resuelta_id``.

Lo que se fija: la columna existe en la base migrada y admite ``NULL``, bajar y
volver a subir conserva la cola, y borrar la ficha no borra la decisión.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

from db.database import connect
from db.empresas import create_empresa


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v209_revision_empresa_resuelta")


def _columna(c: Any) -> list[tuple[str, str]]:
    return [
        (str(f[0]), str(f[1]))
        for f in c.execute(
            "SELECT data_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'empresa_review_queue' "
            "AND column_name = 'empresa_resuelta_id'"
        ).fetchall()
    ]


def test_baja_y_sube_sin_perder_la_cola(tmp_db: object) -> None:
    modulo = _migracion()
    with connect() as c:
        assert _columna(c) == [("integer", "YES")]
        c.execute(
            "INSERT INTO empresa_review_queue (nombre_original, alias_normalizado, score, "
            " status, created_at) VALUES ('Acme', 'ACME', 1.0, 'pending', now())"
        )
        with patch.object(modulo, "op") as op_falso:
            op_falso.execute.side_effect = c.execute
            modulo.downgrade()
            assert _columna(c) == []
            modulo.upgrade()
            modulo.upgrade()  # repetible
        assert _columna(c) == [("integer", "YES")]
        assert c.execute("SELECT count(*) FROM empresa_review_queue").fetchone()[0] == 1


def test_borrar_la_ficha_no_borra_la_decision(tmp_db: object) -> None:
    with connect() as c:
        ficha = create_empresa(c, nombre_canonico="Acme")
        c.execute(
            "INSERT INTO empresa_review_queue (nombre_original, alias_normalizado, score, "
            " status, created_at, empresa_resuelta_id) "
            "VALUES ('Acme', 'ACME', 1.0, 'rejected', now(), %s)",
            (ficha,),
        )
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (ficha,))
        filas = c.execute("SELECT empresa_resuelta_id FROM empresa_review_queue").fetchall()
    assert [f[0] for f in filas] == [None]
