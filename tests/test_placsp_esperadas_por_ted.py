"""El expediente de PLACSP que un aviso TED enlaza entra entero aunque la puerta lo descarte.

TED entra por cualquier CPV 48/72 del aviso; PLACSP, por el principal y las palabras clave.
El expediente enlazado (``idEvl``) se ingiere con ``inclusion_reason = 'referencia_ted'`` y el
emparejamiento lo hace canónico (``scraper.connectors.placsp.EsperadasPorTed``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from lxml import etree

from db.database import connect_read
from scraper.connectors.base import run_connector
from scraper.connectors.placsp import EsperadasPorTed, PlacspAtomConnector, _PlacspParseCore
from scraper.connectors.placsp_agregadas import PlacspAgregadasConnector
from services.dedupe import reemparejar_ted_por_id_evl
from tests.codice_comun import entry_xml
from tests.escenarios import sembrar_licitacion

_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="
_CLAVE = "placsp:10000000000001:2026-JARDIN"
_PLIEGO = "https://contrataciondelestado.es/pcap-jardin.pdf"
_JARDINERIA = f"""
<cbc:ContractFolderID>2026-JARDIN</cbc:ContractFolderID>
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
    <cbc:ItemClassificationCode>77310000</cbc:ItemClassificationCode>
  </cac:RequiredCommodityClassification>
</cac:ProcurementProject>
<cac:LegalDocumentReference>
  <cbc:ID>PCAP.pdf</cbc:ID>
  <cac:Attachment><cac:ExternalReference><cbc:URI>{_PLIEGO}</cbc:URI></cac:ExternalReference>
  </cac:Attachment>
</cac:LegalDocumentReference>
"""


def _entry_fuera_de_la_puerta() -> Any:
    """Jardinería (CPV 77, sin keyword): la puerta tecnológica la descarta."""
    xml = entry_xml(_JARDINERIA, titulo="Servicio de limpieza de jardines municipales")
    enlace = f"{_DEEPLINK}JARDIN%3D%3D".replace("&", "&amp;")
    return etree.fromstring(xml.replace("https://example.com/e1", enlace).encode())


@pytest.fixture()
def sin_ml(monkeypatch: pytest.MonkeyPatch) -> None:
    """El fallback ML tampoco la rescata: solo queda la referencia de TED."""
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda entry: None)


def _parsear(esperada: str) -> Any:
    core = _PlacspParseCore()
    core.esperadas = EsperadasPorTed(cargar=lambda: [f"{_DEEPLINK}{esperada}"])
    return core.parse_entry_elem(_entry_fuera_de_la_puerta(), fuente="placsp")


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
    parsed = _parsear("JARDIN%3d%3d")

    lic = parsed.licitacion
    assert lic.id_externo == _CLAVE
    assert lic.inclusion_reason == "referencia_ted"
    assert lic.analysis_universe == "technology_observed"
    assert lic.importe == 90000.0
    assert lic.tecnologia is None
    assert [d.uri for d in parsed.documentos] == [_PLIEGO]


def test_la_entry_que_nadie_espera_sigue_descartada(sin_ml: None) -> None:
    assert _parsear("OTRA") is None


def test_agregadas_no_consulta_los_avisos_ted() -> None:
    conector = PlacspAgregadasConnector(
        "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1044/x.atom"
    )
    assert not conector._core.esperadas.espera(f"{_DEEPLINK}JARDIN%3D%3D")


def test_integration_el_aviso_ted_queda_detras_del_expediente_de_placsp(
    tmp_db: Any, sin_ml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    hoy = datetime.now(UTC).date()
    sembrar_licitacion(
        "ted:500000-2026",
        titulo="Servicio de limpieza de jardines municipales",
        organo_contratacion="Ayuntamiento de Prueba",
        importe=90000.0,
        url=f"{_DEEPLINK}JARDIN%3d%3d",
        fecha_publicacion=(hoy - timedelta(days=1)).isoformat(),
        fecha_limite=(hoy + timedelta(days=20)).isoformat(),
        estado="PUB",
        fuente="ted",
        analysis_universe="technology_observed",
    )
    monkeypatch.setattr(
        "scraper.atom_live.iter_live_entries",
        lambda **_: ([(_entry_fuera_de_la_puerta(), "2026-06-14T09:12:33+02:00")], {}),
    )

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
