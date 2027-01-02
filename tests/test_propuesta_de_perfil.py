"""``GET /me/profile/propuesta`` con el NIF: lo que el alta enseña de una empresa.

Caso de uso: CU-53 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.certificados_ens import reemplazar
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion
from tests.test_registro_ens import certificado

NIF = "B12345674"
ANIO = hoy_peninsular().year
EN_UN_ANIO = hoy_peninsular() + timedelta(days=365)
EN_DOS_ANIOS = hoy_peninsular() + timedelta(days=730)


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


def test_pyme_con_lotes_de_varios_anios_manda_el_ultimo_que_lo_diga(gana, empresa_id, propuesta):
    """Un acuerdo marco de hace años puede ser también lo último que ha ganado."""
    gana("P-MARCO", "SAP", anio=ANIO - 5, es_pyme=1)
    gana("P-ENTRE", "SAP", anio=ANIO - 3, es_pyme=1)
    sembrar_adjudicacion(
        "P-MARCO",
        "ACME LOTE 2",
        empresa_id=empresa_id,
        fecha_adjudicacion=f"{ANIO - 1}-06-01",
        es_pyme=0,
    )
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


def test_trae_un_ens_por_categoria_con_la_caducidad_mas_lejana(empresa_id, propuesta):
    reemplazar(
        [
            certificado(1, caduca_en=EN_UN_ANIO),
            certificado(2, caduca_en=EN_DOS_ANIOS),
            certificado(3, categoria="ALTA", caduca_en=EN_UN_ANIO),
        ]
    )
    assert [(c["nombre"], c["vigente_hasta"]) for c in propuesta(nif=NIF)["certificaciones"]] == [
        ("ENS, categoría alta", EN_UN_ANIO.isoformat()),
        ("ENS, categoría media", EN_DOS_ANIOS.isoformat()),
    ]


def test_con_ens_y_sin_contratos_se_reconoce_con_el_nombre_del_registro(client, propuesta):
    reemplazar([certificado(1, nombre="ACME " * 50, caduca_en=EN_UN_ANIO)])
    p = propuesta(nif="ES-B12345674")
    # 200 es lo que admite el nombre de una organización.
    assert (p["empresa"], p["nif"]) == (("ACME " * 40).strip(), NIF)
    assert (p["contratos"], p["tecnologias"], p["referencias"]) == (0, [], [])
    assert p["certificaciones"][0]["nombre"] == "ENS, categoría media"


def test_el_nombre_de_los_contratos_gana_al_del_registro(gana, propuesta):
    gana("E-1", "SAP")
    reemplazar([certificado(1, nombre="OTRO NOMBRE, S.L.", caduca_en=EN_UN_ANIO)])
    p = propuesta(nif=NIF)
    assert (p["empresa"], p["contratos"]) == ("ACME SERVICIOS SL", 1)
    assert p["domicilio"] == "CALLE SOL, 1, GRANADA"


@pytest.mark.parametrize(
    ("domicilio", "localidad", "sale"),
    [
        ("CALLE SOL, 1", "18014 GRANADA", "CALLE SOL, 1, 18014 GRANADA"),
        ("CALLE SOL, 1, GANDÍA,", "VALENCIA", "CALLE SOL, 1, GANDÍA, VALENCIA"),
        ("PLAZA MAYOR, 2 - 34005 - PALENCIA", "Palencia", "PLAZA MAYOR, 2 - 34005 - PALENCIA"),
        # Está dentro de otra palabra: la ciudad sigue faltando.
        ("Cortes Valencianas, 58", "Valencia", "Cortes Valencianas, 58, Valencia"),
        ("CALLE SOL, 1", None, "CALLE SOL, 1"),
        (None, "GRANADA", None),
    ],
)
def test_el_domicilio_no_repite_la_localidad(client, propuesta, domicilio, localidad, sale):
    reemplazar([certificado(1, domicilio=domicilio, localidad=localidad, caduca_en=EN_UN_ANIO)])
    assert propuesta(nif=NIF)["domicilio"] == sale


def test_uno_caducado_no_reconoce_ni_ofrece_nada(client, propuesta):
    reemplazar([certificado(1, caduca_en=hoy_peninsular() - timedelta(days=1))])
    propuesta(404, nif=NIF)


def test_sin_certificado_no_hay_ens_ni_domicilio(gana, propuesta):
    gana("E-1", "SAP")
    p = propuesta(nif=NIF)
    assert (p["certificaciones"], p["domicilio"]) == ([], None)


def test_hay_que_dar_la_empresa_o_el_nif_y_no_los_dos(empresa_id, propuesta):
    propuesta(422)
    propuesta(422, nif=NIF, empresa_id=empresa_id)
