"""v221: ``empresas_agregados`` deja de sumar los duplicados confirmados.

Lo que se fija: encadena con ``v220``; el cuerpo congelado lleva la exclusión que
usa el listado; bajar devuelve el cuerpo de ``v190``; y subir o bajar deja la
vista poblada, con sus tres índices y sin el nombre transitorio. Que las cifras y
el orden no cuenten la copia lo fija ``tests/test_empresas_listado_pagina_primero.py``.
"""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.sql_fragments import exclude_duplicados_sql


def _migracion(nombre: str = "v221_mv_empresas_sin_duplicados") -> Any:
    return importlib.import_module(f"db.alembic.versions.{nombre}")


def test_encadena_con_v220() -> None:
    modulo = _migracion()
    assert modulo.revision == "v221_mv_empresas_sin_duplicados"
    assert modulo.down_revision == "v220_retirar_mat_clusters"


def test_el_cuerpo_solo_anade_la_exclusion_al_de_v190() -> None:
    modulo = _migracion()
    v190 = _migracion("v190_mv_empresas_agregados")
    exclusion = f" AND {exclude_duplicados_sql('a.licitacion_id')}"
    assert exclusion in modulo.CUERPO
    assert modulo.CUERPO.replace(exclusion, "") == modulo.CUERPO_ANTERIOR == v190.CUERPO


@pytest.mark.schema_propio  # recrea la vista
def test_ida_y_vuelta(tmp_db: object) -> None:
    modulo = _migracion()
    with connect() as c, patch.object(modulo, "op") as op_falso:
        op_falso.execute.side_effect = c.execute
        c.execute("INSERT INTO empresas (nombre_canonico) VALUES ('Solo Copias SL')")
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('V221-COPIA', 'Copia', CURRENT_TIMESTAMP), "
            "('V221-ORIGINAL', 'Original', CURRENT_TIMESTAMP)"
        )
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, importe_adjudicado, empresa_id, fecha_extraccion) "
            "SELECT 'V221-COPIA', nombre_canonico, 10, empresa_id, CURRENT_TIMESTAMP FROM empresas"
        )
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, status) "
            "VALUES ('V221-COPIA', 'V221-ORIGINAL', 'confirmed')"
        )

        for paso, esperado in (("downgrade", (1, 10)), ("upgrade", (0, 0)), ("upgrade", (0, 0))):
            getattr(modulo, paso)()
            fila = c.execute(
                "SELECT n_adjudicaciones, importe_total FROM empresas_agregados"
            ).fetchone()
            assert tuple(fila) == esperado, paso
            indices = c.execute(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = current_schema() AND tablename = 'empresas_agregados'"
            ).fetchall()
            assert {i[0] for i in indices} == {
                "uq_empresas_agregados_empresa",
                "idx_empresas_agregados_importe",
                "idx_empresas_agregados_contratos",
            }, paso
            assert c.execute(f"SELECT to_regclass('{modulo.VISTA_NUEVA}')").fetchone()[0] is None
