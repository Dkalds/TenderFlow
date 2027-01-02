"""La puerta tecnológica de PSCP también decide en PLACSP.

El título es el único texto que decide: el ``summary`` de PLACSP lleva el nombre del órgano,
que no es una keyword. Y las keywords ambiguas necesitan un CPV de TI, mirando **todos** los
CPV del aviso y no solo el primero.
"""

from __future__ import annotations

import pytest

import scraper.connectors.pscp as pscp
import scraper.puerta_tecnologica as puerta
from config.keywords import TECHNOLOGY_KEYWORDS
from scraper.codice_parser import parse_entry
from scraper.connectors.placsp import _PlacspParseCore
from tests.codice_comun import entry
from tests.conectores_comun import parsear_ted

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


# Títulos y CPV reales de 2026: los cinco primeros estaban entre los mayores importes.
@pytest.mark.usefixtures("diccionario_semilla")
@pytest.mark.parametrize(
    ("titulo", "cpv", "fuera"),
    [
        ("Modernización y desarrollo evolutivo de plataformas aéreas", "50211100", True),
        ("Servicio de modernización y desarrollo evolutivo NH90", "50212000", True),
        ("Servicio público de transporte colectivo urbano de viajeros/las", "60112000", True),
        ("Suministro de un sistema de almacenamiento de combustible", "34221000", True),
        ("Servicio de limpieza. Tramitación electrónica", "90910000-9", True),
        # Nombra un producto de fabricante: el CPV es el que está mal.
        ("Adquisición de 95 licencias Microsoft 365 Business Standard", "39000000", False),
        # `sap` a secas no nombra nada: aquí es una referencia de almacén.
        ("Suministro de 50.000 (SAP 401330) bobinas de film", "19520000", True),
        # Una marca o una red que el catálogo pone en una categoría, no en un fabricante.
        ("Servicio de renovación de licencias de VMware vSphere Standard 8", "50116000", False),
        ("Renovación de licencias VMware", "39000000", False),
        ("Suministro de firewalls Fortinet", "39000000", False),
        ("Instalación de una red wifi en el Casco Antiguo de Calp", "45310000", False),
        ("Instalaciones Cableado Estructurado Comunicaciones Agp", "45314320", False),
        ("Obras de cableado de comunicaciones en el Museo de las Ciencias", "45314000", False),
        # Los equipos se compran, se alquilan o se mantienen; también se mudan y se reciclan.
        ("Suministro de equipos informáticos para el Aula de Futuro", "18000000", False),
        ("Adquisición de equipos informáticos, pantallas o monitores", "22113000", False),
        ("Renting de equipos informáticos", "66110000", False),
        ("Mantenimiento de equipos informáticos", "50700000", False),
        ("Servicio de transporte de mobiliario y equipos informáticos", "60100000", True),
        ("Apoyo logístico y distribución de material informático", "63100000", True),
        ("Retirada, destrucción y reciclado de material informático", "90500000", True),
        ("Suministro de ordenadores portátiles para los centros docentes", "39162100", False),
        ("Suministro de licencias de ofimática", "39000000", False),
        ("Ekipamendu informatikoa", "39162100", False),
        # Dice «software» o «programari», en la lengua que sea, aunque no sea una keyword.
        ("Desarrollo de software de gestión", "39000000", False),
        ("Manteniment de programari", "39000000", False),
        ("Softwarearen mantentzea", "42000000", False),
        ("Mantemento de software", "60000000", False),
        ("Acuerdo marco de desarrollo de software aeronáutico", "50650000", False),
        ("Suministro de software de gestión de farmacia", "33600000", False),
        ("Licencias de software", "39000000", False),
        ("Llicències de software", "39000000", False),
        ("Programari de gestió de residus", "42000000", False),
        ("Software lizentziak", "39000000", False),
        ("Software development services for the hospital", "85000000", False),
        ("Desarrollo de SW aeronáutico", "34000000", False),
        # Una keyword de categoría que no nombra otra cosa con ese CPV.
        ("Desarrollo de aplicaciones web para el transporte", "60000000", False),
        ("Desarrollo de una aplicación móvil", "60000000", False),
        ("Hosting y mantenimiento de la web", "70000000", False),
        ("Implantación de un ERP", "60000000", False),
        ("Implantación de un ERP", "90000000", False),
        ("Implantación de la historia clínica electrónica", "85000000", False),
        ("Mantenimiento de la sede electrónica", "60000000", False),
        ("Suministro de servidores", "39000000", False),
        ("Subministrament de servidors", "42000000", False),
        ("Zerbitzarien hornidura", "39000000", False),
        ("Migración a la nube de los servidores", "45000000", False),
        ("Ciberseguridad gestionada SOC 24x7", "66000000", False),
        ("Suministro de un sistema de almacenamiento NAS", "39173000", False),
        # `sap` decide con el trabajo que se hace en él.
        ("Implantación de SAP en la empresa de transporte", "60000000", False),
        ("Implantació de SAP a l'empresa de transport", "60000000", False),
        ("Diseño e implantación de la solución SAP GRC", "85312320", False),
        ("Suministro de fibra de pino Cod SAP 17301001. Expediente electrónico", "03400000", True),
        ("Licencia de obra, material (SAP 401330)", "39000000", True),
        # También en una obra.
        ("Licencias SaaS", "45000000", False),
        ("Renovación del antivirus corporativo", "45000000", False),
        ("Suministro de ordenadores portátiles", "45000000", False),
        # Lo que solo se compra como informática, salvo en una obra.
        ("Plataforma SaaS de ticketing para el transporte", "60000000", False),
        ("Suministro de servidores y cabina de almacenamiento", "42000000", False),
        ("Biltegiratze kabina berritzea", "42000000", False),
        ("Renovación de antivirus Sophos Endpoint", "39000000", False),
        ("Sistema d'intel·ligència artificial per al cribratge de mama", "85000000", False),
        ("Adimen artifizialeko sistema eta adimen artifiziala", "85000000", False),
        ("Obras del Centro de Inteligencia Artificial", "45213100", True),
        # Nombran tecnología, pero la compra es otra.
        ("Sistema de climatización del CPD", "42512000", True),
        ("Seguro de ciberseguridad del Ayuntamiento", "66510000", True),
        ("Suministro de dos turismos Dacia Docker", "34110000", True),
        ("Obras de la sede del Centro de Proceso de Datos", "45200000", True),
        ("Edificio para incubadora de empresas de ciberseguridad", "45211350", True),
        ("Mantenimiento evolutivo de los equipos de guerra electrónica", "50660000", True),
        ("Auditoría de seguridad viaria de las carreteras", "50230000", True),
        ("Limpieza de la Agencia para la Administración Digital", "90910000", True),
        ("Programa de trastornos en su desarrollo evolutivo", "85310000", True),
        # Sistemas dentro de una división de otro sector.
        ("Ampliación de la nube privada de los sistemas ATM", "34962220", False),
        ("Renovación del software NAC en modalidad SaaS", "42961100", False),
        # Divisiones mixtas, y el aviso sin CPV.
        ("Desarrollo evolutivo de la aplicación de gestión", "79411000", False),
        ("Desarrollo evolutivo de la aplicación de gestión", None, False),
    ],
)
def test_un_cpv_principal_de_otro_sector_pesa_mas_que_una_palabra(
    titulo: str, cpv: str | None, fuera: bool
) -> None:
    assert puerta.es_de_otro_sector(cpv, titulo) is fuera


@pytest.mark.usefixtures("diccionario_semilla")
def test_de_ted_cuenta_tambien_la_descripcion() -> None:
    titulo, cpv = "Actualización de la máquina de ensayos dinámicos", "42000000"
    assert puerta.es_de_otro_sector(cpv, titulo, "Cambio del controlador y la consola")
    assert not puerta.es_de_otro_sector(cpv, titulo, "Cambio del controlador y su software")


def test_lo_que_nombra_otra_cosa_es_una_keyword_del_diccionario() -> None:
    """Una errata en la lista no fallaría: la keyword seguiría decidiendo."""
    conocidas = {kw.casefold() for kws in TECHNOLOGY_KEYWORDS.values() for kw in kws}
    listadas = {kw for _, keywords in puerta._NOMBRAN_OTRA_COSA for kw in keywords}
    assert listadas <= conocidas


@pytest.fixture()
def nadie_los_sigue(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo que dice la base cuando ningún cliente tiene entre manos el aviso."""
    monkeypatch.setattr("scraper.reglas_guardadas._se_quedan", lambda ids: set())


@pytest.mark.usefixtures("diccionario_semilla", "nadie_los_sigue")
def test_placsp_descarta_el_helicoptero_y_lo_cuenta() -> None:
    core = _PlacspParseCore()
    aviso = entry(
        """<cbc:ContractFolderID>2026SP0339010200000566</cbc:ContractFolderID>
        <cac:ProcurementProject><cbc:Name>Servicio de desarrollo evolutivo NH90</cbc:Name>
          <cac:RequiredCommodityClassification>
            <cbc:ItemClassificationCode>50212000</cbc:ItemClassificationCode>
          </cac:RequiredCommodityClassification></cac:ProcurementProject>"""
    )
    assert core.parse_entry_elem(aviso, fuente="placsp") is None
    assert core.contadores_de_descarte()["placsp_cpv_de_otro_sector"] == 1


@pytest.mark.usefixtures("diccionario_semilla")
def test_placsp_lo_admite_si_otro_cpv_del_proyecto_es_de_informatica() -> None:
    aviso = entry(
        """<cbc:ContractFolderID>1/2026</cbc:ContractFolderID>
        <cacext:LocatedContractingParty><cac:Party><cac:PartyIdentification>
          <cbc:ID schemeName="ID_PLATAFORMA">1</cbc:ID>
        </cac:PartyIdentification></cac:Party></cacext:LocatedContractingParty>
        <cac:ProcurementProject><cbc:Name>Desarrollo evolutivo de la tarjeta</cbc:Name>
          <cac:RequiredCommodityClassification>
            <cbc:ItemClassificationCode>60112000</cbc:ItemClassificationCode>
          </cac:RequiredCommodityClassification>
          <cac:RequiredCommodityClassification>
            <cbc:ItemClassificationCode>72267000</cbc:ItemClassificationCode>
          </cac:RequiredCommodityClassification></cac:ProcurementProject>""",
        titulo="Desarrollo evolutivo de la tarjeta",
    )
    parsed = _PlacspParseCore().parse_entry_elem(aviso, fuente="placsp")
    assert parsed is not None
    # El motivo es lo que le dice al reproceso que no la retire: el CPV 72 no se guarda.
    assert (parsed.licitacion.cpv, parsed.licitacion.inclusion_reason) == (
        "60112000",
        puerta.MOTIVO_OTRO_CPV_TI,
    )


@pytest.mark.usefixtures("nadie_los_sigue")
def test_ted_mira_el_cpv_principal_y_no_cualquiera() -> None:
    autobuses = {"classification-cpv": ["60112000", "72267000"], "description-proc": None}
    assert parsear_ted(autobuses) is None
    assert parsear_ted({"classification-cpv": ["72267000", "60112000"]}) is not None


def test_pscp_y_placsp_deciden_con_la_misma_funcion() -> None:
    assert pscp.senal_tecnologica is puerta.senal_tecnologica
    assert pscp.KEYWORDS_AMBIGUAS is puerta.KEYWORDS_AMBIGUAS
