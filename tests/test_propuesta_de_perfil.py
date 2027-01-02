"""``GET /me/profile/propuesta`` con el NIF: lo que el alta enseña de una empresa.

Caso de uso: CU-53 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from db.database import connect
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion

NIF = "B12345674"
ANIO = hoy_peninsular().year


@pytest.fixture()
def empresa_id(api_db) -> int:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO empresas (nombre_canonico, nif_canonico) VALUES (%s, %s) "
            "RETURNING empresa_id",
            ("ACME SERVICIOS SL", NIF),
        ).fetchone()
    return int(fila[0])


@pytest.fixture()
def gana(empresa_id) -> Callable[..., None]:
    """Un contrato ganado: ``anio``, ``tecnologia`` y lo que diga su adjudicación."""

    def _gana(expediente: str, tecnologia: str | None, anio: int = ANIO - 1, **campos: Any) -> None:
        sembrar_licitacion(
            expediente,
            "Servicio",
            tecnologia=tecnologia,
            organo_contratacion=f"Org {expediente}",
            # De este universo solo cuenta lo que lleva tecnología.
            analysis_universe="pscp_observed",
        )
        sembrar_adjudicacion(
            expediente,
            "ACME",
            empresa_id=empresa_id,
            fecha_adjudicacion=f"{anio}-06-01",
            **campos,
        )

    return _gana


@pytest.fixture()
def propuesta(client, auth) -> Callable[..., Any]:
    def _propuesta(codigo: int = 200, **params: object) -> Any:
        r = client.get("/api/v1/me/profile/propuesta", params=params, headers=auth)
        assert r.status_code == codigo, r.text
        return r.json()

    return _propuesta


def test_por_nif_cuenta_todas_sus_tecnologias_de_mas_a_menos(gana, propuesta):
    for i, tecnologia in enumerate(["ORACLE", "SAP,CRM", "SAP", "ERP", "GIS", "IBM"]):
        gana(f"T-{i}", tecnologia)

    p = propuesta(nif=NIF)

    assert (p["empresa"], p["nif"], p["contratos"]) == ("ACME SERVICIOS SL", NIF, 6)
    assert p["tecnologias"][0] == {"tecnologia": "SAP", "contratos": 2}
    assert {t["tecnologia"] for t in p["tecnologias"]} == {
        "SAP",
        "ORACLE",
        "CRM",
        "ERP",
        "GIS",
        "IBM",
    }


def test_una_tecnologia_retirada_del_diccionario_no_se_propone(gana, propuesta):
    """Guardarla haría fallar el alta entera: los ajustes rechazan las que no conocen."""
    gana("T-1", "SAP,RETIRADA")
    assert propuesta(nif=NIF)["tecnologias"] == [{"tecnologia": "SAP", "contratos": 1}]


def test_pyme_sale_del_contrato_mas_reciente_que_lo_diga(gana, propuesta):
    gana("P-1", "SAP", anio=ANIO - 3, es_pyme=1)
    assert propuesta(nif=NIF)["es_pyme"] is True
    gana("P-2", "SAP", anio=ANIO - 1, es_pyme=0)
    gana("P-3", "SAP", anio=ANIO, es_pyme=None)
    assert propuesta(nif=NIF)["es_pyme"] is False


def test_si_ninguno_dice_si_es_pyme_no_se_sabe(gana, propuesta):
    gana("P-1", "SAP")
    assert propuesta(nif=NIF)["es_pyme"] is None


def test_las_referencias_son_de_tecnologia_y_de_los_tres_ultimos_anios(gana, propuesta):
    gana("R-CHICA", "SAP", importe_adjudicado=10_000.0)
    gana("R-GRANDE", "ORACLE,SAP", importe_adjudicado=90_000.0)
    gana("R-SIN-IMPORTE", "SAP")
    gana("R-VIEJA", "SAP", anio=ANIO - 4, importe_adjudicado=500_000.0)
    gana("R-OTRA-COSA", None, importe_adjudicado=500_000.0)

    referencias = propuesta(nif=NIF)["referencias"]

    assert [(r["expediente_id"], r["importe_eur"]) for r in referencias] == [
        ("R-GRANDE", 90_000.0),
        ("R-CHICA", 10_000.0),
        ("R-SIN-IMPORTE", None),
    ]
    assert referencias[0]["organo"] == "Org R-GRANDE"
    assert referencias[0]["anio"] == ANIO - 1


def test_una_empresa_sin_contratos_de_tecnologia_se_reconoce(gana, propuesta):
    gana("O-1", None, importe_adjudicado=500_000.0)
    p = propuesta(nif=NIF)
    assert (p["empresa"], p["contratos"], p["tecnologias"], p["referencias"]) == (
        "ACME SERVICIOS SL",
        0,
        [],
        [],
    )


def test_el_nif_se_entiende_con_guiones_y_el_que_no_esta_da_404(empresa_id, propuesta):
    assert propuesta(nif="es-b12.345.674")["nif"] == NIF
    assert propuesta(empresa_id=empresa_id)["nif"] == NIF
    propuesta(404, nif="B11111119")
    propuesta(404, nif="B12345675")


def test_hay_que_dar_la_empresa_o_el_nif_y_no_los_dos(empresa_id, propuesta):
    propuesta(422)
    propuesta(422, nif=NIF, empresa_id=empresa_id)
