"""Los filtros opcionales de los listados arman SQL que Postgres acepta.

Son condiciones que solo se concatenan cuando llega su parámetro. Se ejecutan
contra el Postgres del test en vez de inspeccionar la cadena: contar ``%s`` no
detecta un ``%`` sin duplicar dentro de un literal, y el motor sí. Que devuelvan
vacío es lo esperado: se comprueba que la sentencia sea válida y ligue sus
parámetros. Donde el filtro no tiene que aplicarse, el test siembra una fila que
debe salir.
"""

from __future__ import annotations

import pytest

import db.database as db_mod
from db.repositories.product_metrics import ProductMetricsRepository
from db.resoluciones import listar_resoluciones
from services.competitive.bajas import bajas_agregadas
from services.competitive.renovaciones import proximas_renovaciones
from tests.analitica_comun import dia
from tests.test_competitive import insert_contract, resolve

pytestmark = pytest.mark.usefixtures("tmp_db")


def test_bajas_agregadas_con_cpv_y_ccaa():
    assert bajas_agregadas(cpv_prefix="7220", ccaa="Madrid") == ([], "mixta")


def test_proximas_renovaciones_con_todos_sus_filtros():
    filtros = {"empresa_id": 1, "ccaa": "Madrid", "tecnologias": ["SAP", "Cloud"]}
    assert proximas_renovaciones(**filtros, min_importe=1000.0) == []


def test_proximas_renovaciones_descarta_tecnologias_vacias():
    """`''` y `None` no son códigos: filtrar por ellos es no filtrar, y no dejar cero filas."""
    insert_contract(db_mod, "REN-1", "Acme SL", fecha_fin=dia(30), tecnologia="SAP")
    resolve(db_mod)

    filas = proximas_renovaciones(tecnologias=["", None])

    assert [fila["licitacion_id"] for fila in filas] == ["REN-1"]


def test_resoluciones_con_organo_sentido_y_desde():
    filtros = {"organo": "Ministerio", "sentido": "estimado", "licitacion_id": "NO-ESTA"}
    assert listar_resoluciones(**filtros, desde="2026-01-01") == []


def test_pursuit_rows_acota_por_periodo():
    filas = ProductMetricsRepository().pursuit_rows(
        period_from="2026-01-01", period_to="2026-12-31"
    )
    assert filas == []
