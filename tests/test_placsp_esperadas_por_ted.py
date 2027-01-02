"""El expediente de PLACSP que un aviso TED enlaza entra entero aunque la puerta lo descarte.

TED entra por cualquier CPV 48/72 del aviso; PLACSP, por el principal y las palabras clave.
El expediente enlazado (``idEvl``) se ingiere con ``inclusion_reason = 'referencia_ted'`` y el
emparejamiento lo hace canónico (``scraper.connectors.placsp.EsperadasPorTed``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from lxml import etree

from db.database import connect, connect_read
from db.dlq import list_unresolved
from db.events import append_domain_event
from db.repositories.dedupe import marcar_duplicados, ted_esperando_placsp
from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository
from db.sql_fragments import UNIVERSO_AVISO_MODIFICACION, UNIVERSO_OTRO_SECTOR
from scraper.codice_parser import parse_entry_unfiltered
from scraper.connectors.base import run_connector
from scraper.connectors.placsp import EsperadasPorTed, PlacspAtomConnector, _PlacspParseCore
from scraper.connectors.placsp_agregadas import PlacspAgregadasConnector
from scraper.reglas_guardadas import de_otro_sector
from services.dedupe import reemparejar_ted_por_id_evl
from tests.codice_comun import entry_xml
from tests.conectores_comun import AVISO_TED, parsear_ted
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_organizacion

_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="
_CLAVE = "placsp:10000000000001:2026-JORNADAS"
_PLIEGO = "https://contrataciondelestado.es/pcap-jornadas.pdf"
_JORNADAS = f"""
<cbc:ContractFolderID>2026-JORNADAS</cbc:ContractFolderID>
<cbcext:ContractFolderStatusCode>PUB</cbcext:ContractFolderStatusCode>
<cacext:LocatedContractingParty><cac:Party>
  <cac:PartyIdentification>
    <cbc:ID schemeName="ID_PLATAFORMA">10000000000001</cbc:ID>
  </cac:PartyIdentification>
  <cac:PartyName><cbc:Name>Ayuntamiento de Prueba</cbc:Name></cac:PartyName>
</cac:Party></cacext:LocatedContractingParty>
<cac:ProcurementProject>
  <cac:BudgetAmount><cbc:TaxExclusiveAmount>90000.00</cbc:TaxExclusiveAmount></cac:BudgetAmount>
  <cac:RequiredCommodityClassification>
    <cbc:ItemClassificationCode>79952000</cbc:ItemClassificationCode>
  </cac:RequiredCommodityClassification>
</cac:ProcurementProject>
<cac:LegalDocumentReference>
  <cbc:ID>PCAP.pdf</cbc:ID>
  <cac:Attachment><cac:ExternalReference><cbc:URI>{_PLIEGO}</cbc:URI></cac:ExternalReference>
  </cac:Attachment>
</cac:LegalDocumentReference>
"""


def _entry_fuera_de_la_puerta(cpv: str = "79952000") -> Any:
    """Organización de eventos (CPV 79, sin keyword): la puerta tecnológica la descarta."""
    xml = entry_xml(
        _JORNADAS.replace("79952000", cpv), titulo="Organización de jornadas municipales"
    )
    enlace = f"{_DEEPLINK}JORNADAS%3D%3D".replace("&", "&amp;")
    return etree.fromstring(xml.replace("https://example.com/e1", enlace).encode())


@pytest.fixture()
def sin_ml(monkeypatch: pytest.MonkeyPatch) -> None:
    """El fallback ML tampoco la rescata: solo queda la referencia de TED."""
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda entry: None)


def _parsear(esperada: str) -> Any:
    core = _PlacspParseCore()
    core.esperadas = EsperadasPorTed(cargar=lambda: [f"{_DEEPLINK}{esperada}"])
    return core.parse_entry_elem(_entry_fuera_de_la_puerta(), fuente="placsp")


def _sembrar_ted(**campos: Any) -> None:
    hoy = datetime.now(UTC).date()
    fila: dict[str, Any] = {
        "titulo": "Organización de jornadas municipales",
        "organo_contratacion": "Ayuntamiento de Prueba",
        "importe": 90000.0,
        "url": f"{_DEEPLINK}JORNADAS%3d%3d",
        "fecha_publicacion": (hoy - timedelta(days=1)).isoformat(),
        "fecha_limite": (hoy + timedelta(days=20)).isoformat(),
        "estado": "PUB",
        "fuente": "ted",
        "analysis_universe": "technology_observed",
    }
    sembrar_licitacion("ted:500000-2026", **(fila | campos))


def _feed(monkeypatch: pytest.MonkeyPatch, cpv: str = "79952000") -> None:
    monkeypatch.setattr(
        "scraper.atom_live.iter_live_entries",
        lambda **_: ([(_entry_fuera_de_la_puerta(cpv), "2026-06-14T09:12:33+02:00")], {}),
    )


def test_espera_compara_el_idevl_decodificado_y_carga_el_mapa_una_vez() -> None:
    # El ATOM escribe el escape en mayúsculas y TED a veces en minúsculas.
    cargar = MagicMock(return_value=[f"{_DEEPLINK}CEGLc1%2fkxg%2fE6P%2fuLemXRw%3d%3d"])
    esperadas = EsperadasPorTed(cargar=cargar)

    assert not esperadas.espera("https://example.com/sin-idevl")
    cargar.assert_not_called()
    assert esperadas.espera(f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D")
    assert not esperadas.espera(f"{_DEEPLINK}OTRO")
    cargar.assert_called_once()


def test_si_la_carga_falla_no_espera_nada_y_no_lanza() -> None:
    cargar = MagicMock(side_effect=RuntimeError("DATABASE_URL no está configurada"))
    esperadas = EsperadasPorTed(cargar=cargar)

    assert not esperadas.espera(f"{_DEEPLINK}AAA")
    assert not esperadas.espera(f"{_DEEPLINK}AAA")


def test_la_entry_que_espera_un_aviso_ted_entra_entera(sin_ml: None) -> None:
    parsed = _parsear("JORNADAS%3d%3d")

    lic = parsed.licitacion
    assert lic.id_externo == _CLAVE
    assert lic.inclusion_reason == "referencia_ted"
    assert lic.analysis_universe == "technology_observed"
    assert lic.importe == 90000.0
    assert lic.tecnologia is None
    assert [d.uri for d in parsed.documentos] == [_PLIEGO]


def test_la_entry_que_nadie_espera_sigue_descartada(sin_ml: None) -> None:
    assert _parsear("OTRA") is None


@pytest.mark.parametrize(
    ("universo", "entra"),
    [("technology_observed", 1), (UNIVERSO_AVISO_MODIFICACION, 1), (UNIVERSO_OTRO_SECTOR, 0)],
)
def test_integration_de_otro_sector_entra_salvo_que_su_aviso_ted_tambien_lo_sea(
    universo: str, entra: int, tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TED le da otro CPV principal: con el aviso escondido detrás, nadie vería el contrato.

    El aviso de modificación no está en el radar, pero lo que modifica es este contrato.
    """
    _sembrar_ted(analysis_universe=universo)
    _feed(monkeypatch, cpv="60112000")

    assert run_connector(PlacspAtomConnector()).parsed == entra
    assert reemparejar_ted_por_id_evl().confirmados == entra
    assert run_connector(PlacspAtomConnector()).parsed == entra
    # Con su expediente dentro, el reproceso de TED no lo busca cada noche.
    assert ted_esperando_placsp("2999-01-01") == []


def test_integration_el_expediente_que_se_queda_se_sigue_refrescando_tras_el_reproceso(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Solo el aviso es de otro sector: retirarlo congelaría el expediente a la vista."""
    _sembrar_ted(cpv="60112000")
    _feed(monkeypatch)
    assert run_connector(PlacspAtomConnector()).parsed == 1
    assert reemparejar_ted_por_id_evl().confirmados == 1

    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET analysis_universe = %s WHERE id_externo = ANY(%s)",
            (UNIVERSO_OTRO_SECTOR, de_otro_sector()),
        )
    assert run_connector(PlacspAtomConnector()).parsed == 1


def test_integration_si_no_se_sabe_si_alguien_lo_sigue_va_a_la_dlq(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El cursor avanza igual: contarlo como descartado perdería la actualización."""
    _feed(monkeypatch, cpv="60112000")
    monkeypatch.setattr("scraper.codice_parser.parse_entry", parse_entry_unfiltered)
    monkeypatch.setattr(
        "scraper.reglas_guardadas.canonicas_de", MagicMock(side_effect=RuntimeError("sin conexión"))
    )

    resultado = run_connector(PlacspAtomConnector())

    assert (resultado.errores, resultado.descartadas) == (1, 0)
    assert [(f["scope"], f["error_message"]) for f in list_unresolved()] == [
        ("parse", "sin conexión")
    ]


def test_integration_la_emparejada_por_expediente_se_sigue_refrescando(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin ``idEvl`` en el aviso TED, lo que la sostiene es la marca."""
    _sembrar_ted(url="https://ted.europa.eu/es/notice/-/detail/500000-2026")
    sembrar_licitacion(_CLAVE, "Jornadas", analysis_universe="technology_observed")
    _feed(monkeypatch, cpv="60112000")
    # Solo cuenta la marca: la entry con keyword llega al CPV sin que nadie la espere.
    monkeypatch.setattr("scraper.codice_parser.parse_entry", parse_entry_unfiltered)

    assert run_connector(PlacspAtomConnector()).parsed == 0
    marcar_duplicados([("ted:500000-2026", _CLAVE, "expediente:2026-JORNADAS", 1.0, "confirmed")])
    assert run_connector(PlacspAtomConnector()).parsed == 1


def _seguir(id_externo: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO follows (user_key, target_type, target_id, kind) "
            "VALUES ('uk', 'licitacion', %s, 'seguir')",
            (id_externo,),
        )


def _revisar(id_externo: str, *, relevante: bool = True) -> None:
    FeedbackRepository().insert(
        expediente=id_externo, relevante=relevante, nota="", source=FUENTE_REVISION_TI
    )


def _casar_con_una_alerta(id_externo: str) -> None:
    append_domain_event(
        "watchlist_rule.matched",
        1,
        "watchlist_rule",
        {"rule_id": 1, "user_key": "uk", "total_matches": 1, "licitaciones": [id_externo]},
        organization_id=crear_organizacion("avisada"),
    )


@pytest.mark.parametrize(
    "marcar",
    [_seguir, _revisar, _casar_con_una_alerta],
    ids=["la sigue", "la revisó como TI", "casó con su alerta"],
)
def test_integration_lo_que_una_persona_guarda_se_sigue_refrescando(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch, marcar: Callable[[str], None]
) -> None:
    sembrar_licitacion(_CLAVE, "Jornadas", analysis_universe="technology_observed")
    _feed(monkeypatch, cpv="60112000")
    monkeypatch.setattr("scraper.codice_parser.parse_entry", parse_entry_unfiltered)

    assert run_connector(PlacspAtomConnector()).parsed == 0
    marcar(_CLAVE)
    assert run_connector(PlacspAtomConnector()).parsed == 1


def test_integration_el_aviso_ted_de_un_expediente_seguido_se_queda(tmp_db: Any) -> None:
    """Sin el aviso, el expediente que entró por él dejaría de refrescarse."""
    autobuses = {"classification-cpv": ["60112000", "72267000"], "description-proc": None}
    ted = f"ted:{AVISO_TED['publication-number']}"
    sembrar_licitacion(_CLAVE, "Autobuses", analysis_universe="technology_observed")
    sembrar_licitacion(ted, "Autobuses", fuente="ted", analysis_universe="technology_observed")
    marcar_duplicados([(ted, _CLAVE, "idEvl:JORNADAS==", 1.0, "confirmed")])

    assert parsear_ted(autobuses) is None
    _seguir(_CLAVE)
    assert parsear_ted(autobuses).licitacion.id_externo == ted


def test_agregadas_no_consulta_los_avisos_ted() -> None:
    conector = PlacspAgregadasConnector(
        "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1044/x.atom"
    )
    assert not conector._core.esperadas.espera(f"{_DEEPLINK}JORNADAS%3D%3D")


def test_integration_el_aviso_ted_queda_detras_del_expediente_de_placsp(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sembrar_ted()
    _feed(monkeypatch)

    resultado = run_connector(PlacspAtomConnector())
    reemparejo = reemparejar_ted_por_id_evl()
    # Ya emparejada, la entry sigue entrando: si no, su adjudicación se perdería.
    segunda = run_connector(PlacspAtomConnector())

    assert (resultado.nuevas, reemparejo.confirmados, segunda.parsed) == (1, 1, 1)
    with connect_read() as c:
        marca = c.execute(
            "SELECT canonical_id, status FROM licitaciones_duplicados WHERE licitacion_id = %s",
            ("ted:500000-2026",),
        ).fetchone()
        pliegos = c.execute(
            "SELECT uri FROM documentos WHERE licitacion_id = %s", (_CLAVE,)
        ).fetchall()
    assert tuple(marca) == (_CLAVE, "confirmed")
    assert [p[0] for p in pliegos] == [_PLIEGO]
