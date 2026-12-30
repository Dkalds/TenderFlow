"""v190: ``empresas_agregados`` da las mismas columnas que el agregado vivo del listado.

Qué filas no suman lo cambia ``v221``.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.alembic.versions import v190_mv_empresas_agregados as v190
from db.database import connect
from db.repositories import empresas


@pytest.mark.parametrize("sql", [v190.CUERPO, empresas._LISTA_SELECT], ids=["vista", "listado"])
def test_la_vista_y_el_listado_cuentan_igual(sql: str) -> None:
    assert "COUNT(a.id) AS n_adjudicaciones" in sql
    assert "COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total" in sql


def test_el_refresco_cubre_a_la_empresa_sin_adjudicaciones(tmp_db: Any) -> None:
    with connect() as c:
        c.execute("INSERT INTO empresas (nombre_canonico) VALUES ('Sin Contratos SL')")

    assert empresas.refrescar_agregados_empresas() == 1
    # El segundo ya va CONCURRENTLY, que exige la vista poblada y su índice único.
    assert empresas.refrescar_agregados_empresas() == 1
    with connect() as c:
        fila = c.execute(
            f"SELECT n_adjudicaciones, importe_total FROM {empresas.VISTA_AGREGADOS}"  # noqa: S608 -- constante del repositorio
        ).fetchone()
    assert tuple(fila) == (0, 0)
