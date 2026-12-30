"""Avisos de ejemplo y APIs falsas que comparten los tests de los conectores."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import requests
from lxml import etree

from scraper.connectors.base import RawNotice
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector

#: Estructura validada contra la API de TED; sin importe, que cada test añade el suyo.
AVISO_TED: dict[str, Any] = {
    "publication-number": "371218-2026",
    "notice-type": "cn-standard",
    "notice-title": {"spa": ["España - Servicios TIC - Contratación de los servicios de CPD"]},
    "description-proc": {"spa": ["Implantación y soporte de SAP S/4HANA en el hospital"]},
    "buyer-name": {"spa": ["Servicio Andaluz de Salud"]},
    "classification-cpv": ["72000000", "72500000"],
    "publication-date": "2026-06-01+02:00",
    "deadline-receipt-tender-date-lot": ["2026-06-17+02:00"],
    "place-of-performance": ["ESP", "ES618"],
    "contract-nature": ["services"],
    "links": {
        "pdf": {"SPA": "https://ted.europa.eu/es/notice/371218-2026/pdf"},
        "xml": {"MUL": "https://ted.europa.eu/en/notice/371218-2026/xml"},
    },
}

#: UUID de la ficha: el conector acota con él el ``codi_expedient``.
UUID_PSCP = "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c"
#: Nombres de campo del dataset real ``ybgg-dgi6``; sin importe, como el de TED.
REGISTRO_PSCP: dict[str, Any] = {
    "codi_expedient": "CTTI-2026-00123",
    "objecte_contracte": "Implantació i suport de SAP S/4HANA al CTTI",
    "nom_organ": "Centre de Telecomunicacions i Tecnologies de la Informació",
    "data_publicacio_anunci": "2026-05-20T00:00:00.000",
    "termini_presentacio_ofertes": "2026-06-15T14:00:00.000",
    "codi_cpv": "72000000, 48000000",
    "codi_nuts": "ES511",
    "tipus_contracte": "Serveis",
    "fase_publicacio": "Anunci de licitació",
    "enllac_publicacio": {
        "url": f"https://contractaciopublica.cat/ca/detall-publicacio/{UUID_PSCP}/300000001"
    },
}


def _con(base: dict[str, Any], campos: dict[str, Any]) -> dict[str, Any]:
    """*base* con *campos* encima; un valor ``None`` quita el campo."""
    return {k: v for k, v in {**base, **campos}.items() if v is not None}


def parsear_ted(campos: dict[str, Any] | None = None, conector: TedConnector | None = None) -> Any:
    """``parse`` del aviso de ejemplo con *campos* encima."""
    aviso = _con(AVISO_TED, campos or {})
    raw = RawNotice(natural_id=aviso["publication-number"], payload=aviso)
    return (conector or TedConnector()).parse(raw)


def parsear_pscp(conector: PscpConnector | None = None, **campos: Any) -> Any:
    """``parse`` del registro de ejemplo con *campos* encima."""
    registro = _con(REGISTRO_PSCP, campos)
    raw = RawNotice(natural_id=registro["codi_expedient"], payload=registro)
    return (conector or PscpConnector(dataset_id="test-test")).parse(raw)


def respuesta(cuerpo: Any, status: int = 200) -> requests.Response:
    """Una ``requests.Response`` de verdad: su ``raise_for_status`` y su ``json`` son los reales."""
    resp = requests.Response()
    resp.status_code = status
    resp.url = "https://ejemplo.invalid/"
    resp._content = json.dumps(cuerpo).encode()
    return resp


SINDICACIONES = Path(__file__).parent / "fixtures" / "placsp_sindicaciones"
_ATOM = "{http://www.w3.org/2005/Atom}"


def entradas_atom(fichero: str) -> list[RawNotice]:
    """Las ``<entry>`` de un recorte real, como se las da el feed al conector."""
    raiz = etree.fromstring((SINDICACIONES / fichero).read_bytes())
    pares = [(e, e.findtext(f"{_ATOM}updated") or "") for e in raiz.findall(f"{_ATOM}entry")]
    return [RawNotice(natural_id=updated, payload=(e, updated)) for e, updated in pares]


def servir_feed(monkeypatch: pytest.MonkeyPatch, fichero: str) -> list[dict[str, Any]]:
    """``iter_live_entries`` servido desde *fichero*; devuelve las llamadas que reciba."""
    llamadas: list[dict[str, Any]] = []

    def iter_live_entries(**kw: Any) -> tuple[list[Any], dict[str, Any]]:
        llamadas.append(kw)
        entries = [raw.payload for raw in entradas_atom(fichero)]
        meta = {"newest_updated": max(u for _, u in entries), "etag": '"e1"', "last_modified": None}
        return entries, meta

    monkeypatch.setattr("scraper.atom_live.iter_live_entries", iter_live_entries)
    return llamadas
