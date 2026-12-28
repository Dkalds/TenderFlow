"""Los filtros opcionales de los listados arman SQL que Postgres acepta.

Son condiciones que solo se concatenan cuando llega su parámetro. Se ejecutan
contra el Postgres del test en vez de inspeccionar la cadena: contar ``%s`` no
detecta un ``%`` sin duplicar dentro de un literal, y el motor sí. Que devuelvan
vacío es lo esperado: se comprueba que la sentencia sea válida y ligue sus
parámetros.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.product_metrics import ProductMetricsRepository
from services.competitive.bajas import bajas_agregadas
from services.competitive.renovaciones import proximas_renovaciones
from services.resoluciones import resoluciones

pytestmark = pytest.mark.usefixtures("tmp_db")


def test_bajas_agregadas_con_cpv_y_ccaa():
    assert bajas_agregadas(cpv_prefix="7220", ccaa="Madrid") == ([], "mixta")


@pytest.mark.parametrize(
    "filtros",
    [
        {
            "empresa_id": 1,
            "ccaa": "Madrid",
            "tecnologias": ["SAP", "Cloud"],
            "min_importe": 1000.0,
        },
        # `''` y `None` no son códigos: se limpian antes de armar el fragmento.
        {"tecnologias": ["", None]},
    ],
    ids=["todos_los_filtros", "tecnologias_vacias"],
)
def test_proximas_renovaciones(filtros: dict[str, Any]):
    assert proximas_renovaciones(**filtros) == []


def test_resoluciones_con_organo_sentido_y_desde():
    assert resoluciones(organo="Ministerio", sentido="ESTIMADO", desde="2026-01-01") == []


def test_pursuit_rows_acota_por_periodo():
    filas = ProductMetricsRepository().pursuit_rows(
        period_from="2026-01-01", period_to="2026-12-31"
    )
    assert filas == []
