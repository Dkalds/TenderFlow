"""v156: los importes pasan de ``real`` a ``double precision`` rehaciendo la vista.

El caso de producción: una base recién migrada crea las columnas ya en
``double precision`` (``baseline002``), así que el test las baja a ``real`` con
el propio downgrade —que es lo que hay en producción— y comprueba que la subida
las deja en float8, que la vista vuelve con su índice único y que un importe con
céntimos hace el viaje de ida y vuelta exacto.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v156_importes_double_precision.py"
)

_COLUMNAS = {
    ("licitaciones", "importe"),
    ("licitaciones", "duracion_valor"),
    ("adjudicaciones", "importe_adjudicado"),
    ("adjudicaciones", "importe_pagable"),
    ("adjudicaciones", "oferta_minima"),
    ("adjudicaciones", "oferta_maxima"),
}


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v156_importes_double_precision", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _sql_emitido(funcion: str) -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def _tipos(c: Any) -> dict[tuple[str, str], str]:
    filas = c.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() "
        "AND table_name IN ('licitaciones', 'adjudicaciones')"
    ).fetchall()
    return {(str(t), str(col)): str(tipo) for t, col, tipo in filas if (t, col) in _COLUMNAS}


@pytest.mark.schema_propio
def test_de_real_a_double_con_la_vista_viva(tmp_db) -> None:
    importe = 11_782_154.55
    with connect() as c:
        # v190 lee ``importe_adjudicado`` y v233 ``importe``: un downgrade real las
        # quita antes de llegar aquí.
        c.execute("DROP MATERIALIZED VIEW IF EXISTS empresas_agregados")
        c.execute("DROP VIEW IF EXISTS licitaciones_unicas")
        for sentencia in _sql_emitido("downgrade"):
            c.execute(sentencia)
        assert set(_tipos(c).values()) == {"real"}
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, importe, fecha_extraccion) "
            "VALUES ('V155-1', 'Contrato de prueba con importe de once millones', %s, "
            "'2026-10-23T00:00:00+00:00')",
            (importe,),
        )
        # float4 se come los céntimos: el estado de producción.
        guardado = c.execute(
            "SELECT importe FROM licitaciones WHERE id_externo = 'V155-1'"
        ).fetchone()
        assert guardado is not None and float(guardado[0]) != importe

        for sentencia in _sql_emitido("upgrade"):
            c.execute(sentencia)
        assert set(_tipos(c).values()) == {"double precision"}

        c.execute("UPDATE licitaciones SET importe = %s WHERE id_externo = 'V155-1'", (importe,))
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            "fecha_extraccion) VALUES ('V155-1', 'Empresa', %s, '2026-10-23T00:00:00+00:00')",
            (importe,),
        )
        lic = c.execute("SELECT importe FROM licitaciones WHERE id_externo = 'V155-1'").fetchone()
        adj = c.execute(
            "SELECT importe_adjudicado FROM adjudicaciones WHERE licitacion_id = 'V155-1'"
        ).fetchone()
        assert lic is not None and float(lic[0]) == importe
        assert adj is not None and float(adj[0]) == importe

        indice = c.execute(
            "SELECT 1 FROM pg_indexes WHERE schemaname = current_schema() "
            "AND indexname = 'uq_licitaciones_canonicas_id_externo'"
        ).fetchone()
        assert indice is not None, "sin el índice único, REFRESH CONCURRENTLY falla"
        # La vista vuelve poblada y con el contrato publicable dentro.
        en_vista = c.execute(
            "SELECT count(*) FROM licitaciones_canonicas WHERE id_externo = 'V155-1'"
        ).fetchone()
        assert en_vista is not None and en_vista[0] == 1
