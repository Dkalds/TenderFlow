"""Los filtros de segmento de las dos rutas de Renovaciones, contra Postgres.

El listado, la cartera por empresa y los totales responden al mismo segmento: si
uno ignorase un filtro, la pantalla enseñaría una lista y unas cifras de otra cosa.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.database import connect


def _contrato(id_externo: str, *, importe: float | None = 100_000.0, **campos: Any) -> None:
    fila: dict[str, Any] = {
        "id_externo": id_externo,
        "titulo": "Mantenimiento",
        "estado": "ADJ",
        "organo_contratacion": "Ayuntamiento de Pruebas",
        "tecnologia": "SAP",
        "ccaa": "Madrid",
        "cpv": "72000000",
        "fecha_publicacion": "2024-01-01",
        "fecha_extraccion": "2024-01-01",
        "fecha_fin": (date.today() + timedelta(days=90)).isoformat(),
        "analysis_universe": "technology_observed",
        "fuente": "placsp",
        **campos,
    }
    with connect() as c:
        c.execute(
            f"INSERT INTO licitaciones ({', '.join(fila)}) VALUES ({', '.join(['%s'] * len(fila))})",  # noqa: S608 -- columnas fijadas por el test, valores parametrizados
            tuple(fila.values()),
        )
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_extraccion) VALUES (%s, 'Incumbente SA', %s, '2024-02-01')",
            (id_externo, importe),
        )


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
    _contrato("GRANDE", importe=2_000_000.0)
    _contrato("MINI", importe=50.0)
    _contrato("SIN-IMPORTE", importe=None)
    # Un 0 es «no informado»: tampoco cumple un máximo.
    _contrato("CERO", importe=0.0)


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
    lista = client.get(
        "/api/v1/competitive/renovaciones", params={"months": 12, **filtros}, headers=auth
    )
    assert lista.status_code == 200, lista.text
    assert {f["licitacion_id"] for f in lista.json()["items"]} == esperados

    resumen = client.get(
        "/api/v1/competitive/renovaciones/resumen", params={"months": 12, **filtros}, headers=auth
    )
    assert resumen.status_code == 200, resumen.text
    cuerpo = resumen.json()
    assert cuerpo["totales"]["contratos_venciendo"] == len(esperados)
    assert sum(e["contratos_venciendo"] for e in cuerpo["items"]) == len(esperados)
