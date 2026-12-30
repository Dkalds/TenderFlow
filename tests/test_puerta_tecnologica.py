"""La puerta tecnológica de PSCP también decide en PLACSP.

El título es el único texto que decide: el ``summary`` de PLACSP lleva el nombre del órgano,
que no es una keyword. Y las keywords ambiguas necesitan un CPV de TI, mirando **todos** los
CPV del aviso y no solo el primero.
"""

from __future__ import annotations

import pytest

import scraper.connectors.pscp as pscp
import scraper.puerta_tecnologica as puerta
from scraper.codice_parser import parse_entry
from tests.codice_comun import entry

_SOFTWARE, _LEGAL = "72267000-4", "79000000-4"


def _tecnologia(titulo: str, cpvs: list[str], organo: str = "Ayuntamiento de Pinto") -> str | None:
    """La etiqueta con la que entra el aviso, o ``None`` si se queda fuera."""
    clasificaciones = "".join(
        "<cac:RequiredCommodityClassification>"
        f"<cbc:ItemClassificationCode>{cpv}</cbc:ItemClassificationCode>"
        "</cac:RequiredCommodityClassification>"
        for cpv in cpvs
    )
    cfs = f"""
        <cbc:ContractFolderID>EXP-1</cbc:ContractFolderID>
        <cacext:LocatedContractingParty><cac:Party><cac:PartyName>
          <cbc:Name>{organo}</cbc:Name>
        </cac:PartyName></cac:Party></cacext:LocatedContractingParty>
        <cac:ProcurementProject>
          <cbc:Name>{titulo}</cbc:Name>{clasificaciones}
        </cac:ProcurementProject>"""
    summary = (
        f"Id licitación: EXP-1; Órgano de Contratación: {organo}; Importe: 1000 EUR; Estado: PUB"
    )
    lic = parse_entry(entry(cfs, titulo=titulo, summary=summary))
    if lic is None:
        return None
    assert lic.tecnologia is not None
    return lic.tecnologia


@pytest.mark.usefixtures("diccionario_semilla")
@pytest.mark.parametrize(
    ("titulo", "cpvs", "tecnologia"),
    [
        ("Mantenimiento de SAP S/4HANA", [_SOFTWARE], "SAP"),
        # Una ambigua pide un CPV de TI, y vale con que no sea el primero.
        ("Servicio de mantenimiento correctivo", ["50750000-7"], None),
        ("Servicio de mantenimiento correctivo", ["50750000-7", _SOFTWARE], "DESARROLLO"),
        (
            "Mantenimiento correctivo del sistema de información corporativo",
            [_SOFTWARE],
            "DESARROLLO",
        ),
        # Entra por «aplicación de nóminas»: la ambigua no le suma DESARROLLO.
        (
            "Mantenimiento correctivo de la aplicación de nóminas",
            [_LEGAL, _SOFTWARE],
            "RRHH_NOMINA",
        ),
        # Títulos reales de 2026: `sap` a secas se caía al casar otra etiqueta.
        (
            "Servicios de Mantenimiento de las Licencias del ERP SAP",
            [_LEGAL, "72267100-0"],
            "ERP,SAP",
        ),
        (
            "Servicio tipo SaaS de SAP Business Data Cloud",
            [_LEGAL, "72267100-0"],
            "CLOUD_INFRA,SAP",
        ),
        (
            "Contratación de la asistencia técnica de SAP y Oracle",
            [_LEGAL, "72267100-0"],
            "ORACLE,SAP",
        ),
        # Compra real de la FNMT: CPV de fibras, «Cod SAP» es una referencia.
        (
            "Suministro de fibra de pino Cod SAP 17301001 Expediente electrónico 2026/60162668",
            ["03400000-4"],
            "ADMIN_ELECTRONICA",
        ),
        # Los contratos menores traen CPV absurdos: una keyword firme basta.
        ("Licencias de Oracle Database", ["33696500-0"], "ORACLE"),
    ],
)
def test_que_entra_y_con_que_etiqueta(titulo: str, cpvs: list[str], tecnologia: str | None) -> None:
    assert _tecnologia(titulo, cpvs) == tecnologia


@pytest.mark.usefixtures("diccionario_semilla")
def test_el_nombre_del_organo_no_es_una_keyword() -> None:
    organo = "Instituto Nacional de Ciberseguridad de España"
    titulo = "Servicio de limpieza de la sede de León"
    assert _tecnologia(titulo, ["90910000-9"], organo) is None


def test_pscp_y_placsp_deciden_con_la_misma_funcion() -> None:
    assert pscp.senal_tecnologica is puerta.senal_tecnologica
    assert pscp.KEYWORDS_AMBIGUAS is puerta.KEYWORDS_AMBIGUAS
