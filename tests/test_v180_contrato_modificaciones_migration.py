"""v180: ``contrato_modificaciones`` casa con lo que escribe el repositorio (CU-38)."""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from db.database import connect
from db.repositories.modificaciones import ModificacionContrato
from tests.escenarios import sembrar_licitacion


def test_las_columnas_son_las_que_escribe_el_repositorio(tmp_db: Any) -> None:
    with connect() as c:
        columnas = {
            str(f[0])
            for f in c.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'contrato_modificaciones'"
            ).fetchall()
        }
    assert columnas - {"id"} == set(ModificacionContrato.__dataclass_fields__)


def test_la_clave_es_unica_y_la_fila_sigue_a_su_expediente(tmp_db: Any) -> None:
    """Una re-key la arrastra; borrar el expediente la deja sin enlazar."""
    sembrar_licitacion("EXP-1", "t")
    insertar = (
        "INSERT INTO contrato_modificaciones (clave, fuente, licitacion_id, fecha_extraccion) "
        "VALUES ('k', 'placsp', 'EXP-1', '2026-12-26')"
    )
    with connect() as c:
        c.execute(insertar)
    with pytest.raises(psycopg.errors.UniqueViolation), connect() as c:
        c.execute(insertar)
    with connect() as c:
        enlazado = "SELECT licitacion_id FROM contrato_modificaciones"
        c.execute("UPDATE licitaciones SET id_externo = 'EXP-2'")
        assert c.execute(enlazado).fetchone()[0] == "EXP-2"
        c.execute("DELETE FROM licitaciones")
        assert c.execute(enlazado).fetchone()[0] is None
