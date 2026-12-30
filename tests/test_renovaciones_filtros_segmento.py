"""Los filtros de segmento de las dos rutas de Renovaciones, contra Postgres.

El listado, la cartera por empresa y los totales responden al mismo segmento: si
uno ignorase un filtro, la pantalla enseñaría una lista y unas cifras de otra cosa.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion


def _contrato(
    id_externo: str,
    *,
    titulo: str = "Mantenimiento",
    adjudicado: float | None = 100_000.0,
    **campos: Any,
) -> None:
    base = {
        "tecnologia": "SAP",
        "ccaa": "Madrid",
        "fecha_fin": (date.today() + timedelta(days=90)).isoformat(),
        "analysis_universe": "technology_observed",
    }
    sembrar_licitacion(id_externo, titulo, **{**base, **campos})
    sembrar_adjudicacion(id_externo, "Incumbente SA", importe_adjudicado=adjudicado)


@pytest.fixture()
def contratos(api_db) -> None:
    _contrato("BASE")
    _contrato("TITULO", titulo="Gestión de nóminas")
    _contrato("CPV", cpv="48000000")
    _contrato("CCAA", ccaa="Galicia")
    _contrato("ORGANO", organo_contratacion="Diputación de Lugo")
    _contrato("TEC", tecnologia="Oracle")
    _contrato("PROVINCIA", provincia="Ávila")
    _contrato("PROV-UNI", provincia="Madrid")
    _contrato("TIPO", tipo_contrato="1")
    _contrato("PROC", procedimiento="3")
    _contrato("GRANDE", adjudicado=2_000_000.0)
    _contrato("MINI", adjudicado=50.0)
    _contrato("SIN-IMPORTE", adjudicado=None)
    # Un 0 es «no informado»: tampoco cumple un máximo.
    _contrato("CERO", adjudicado=0.0)


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        ({"q": "nominas"}, {"TITULO"}),
        ({"cpv": "480"}, {"CPV"}),
        ({"ccaa": "Galicia"}, {"CCAA"}),
        ({"organo": "DIPUTACION DE LUGO"}, {"ORGANO"}),
        ({"tecnologia": "Oracle"}, {"TEC"}),
        ({"provincia": "Avila"}, {"PROVINCIA"}),
        ({"provincia": "Madrid,Ávila"}, {"PROVINCIA", "PROV-UNI"}),
        ({"tipo_contrato": "1"}, {"TIPO"}),
        ({"procedimiento": "3"}, {"PROC"}),
        ({"min_importe": 1_000_000}, {"GRANDE"}),
        ({"max_importe": 60}, {"MINI"}),
        # Entre campos es «y»; dentro de uno, «o».
        ({"ccaa": "Galicia,Madrid", "cpv": "480"}, {"CPV"}),
        ({"ccaa": "Galicia", "cpv": "480"}, set()),
    ],
)
def test_lista_totales_y_cartera_miran_el_mismo_segmento(
    client, auth, contratos, filtros, esperados
):
    ruta, params = "/api/v1/competitive/renovaciones", {"months": 12, **filtros}
    lista = client.get(ruta, params=params, headers=auth)
    assert lista.status_code == 200, lista.text
    assert {f["licitacion_id"] for f in lista.json()["items"]} == esperados

    resumen = client.get(f"{ruta}/resumen", params=params, headers=auth)
    assert resumen.status_code == 200, resumen.text
    cuerpo = resumen.json()
    assert cuerpo["totales"]["contratos_venciendo"] == len(esperados)
    assert sum(e["contratos_venciendo"] for e in cuerpo["items"]) == len(esperados)
