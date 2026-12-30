"""Contrato de ``PlacspAtomConnector`` y ``PlacspBulkConnector``.

El contenido campo a campo del parseo lo fija ``test_codice_parser_golden.py``. El nombre
del fichero viene de cuando se comparaba con el pipeline legacy.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from lxml import etree

from scraper.connectors.base import RawNotice, run_connector
from scraper.connectors.placsp import PlacspAtomConnector, PlacspBulkConnector
from tests.codice_comun import ATOM, TITULO, entry, entry_xml

_ACTUALIZADO = "2026-07-05T10:00:00Z"
# El título trae SAP: la entry pasa la puerta tecnológica.
_CFS = """
<cbc:ContractFolderID>TEST-001</cbc:ContractFolderID>
<cacext:LocatedContractingParty><cac:Party><cac:PartyIdentification>
  <cbc:ID schemeName="ID_PLATAFORMA">10000000000001</cbc:ID>
</cac:PartyIdentification></cac:Party></cacext:LocatedContractingParty>
"""


def _feed_vivo(**meta: Any) -> Any:
    """El feed ATOM con la entry de muestra."""
    return patch(
        "scraper.atom_live.iter_live_entries",
        return_value=([(entry(_CFS), _ACTUALIZADO)], {"newest_updated": _ACTUALIZADO, **meta}),
    )


def test_el_cursor_sale_de_la_pasada() -> None:
    connector = PlacspAtomConnector()
    # `source_id` es la clave con la que se guarda el cursor.
    assert (connector.source_id, connector.new_cursor()) == ("placsp", None)

    with _feed_vivo(etag='"abc123"', last_modified="lm") as leer:
        (notice,) = connector.fetch({"last_seen_updated": "2026-07-04T00:00:00Z", "etag": None})

    assert leer.call_args.kwargs["last_seen_updated"] == "2026-07-04T00:00:00Z"
    assert notice.payload[1] == _ACTUALIZADO
    assert connector.new_cursor() == {
        "last_seen_updated": _ACTUALIZADO,
        "etag": '"abc123"',
        "last_modified": "lm",
    }


def test_un_304_conserva_el_cursor_anterior() -> None:
    meta = {"newest_updated": None, "etag": '"prev"', "last_modified": None}
    previo = {"last_seen_updated": "2026-07-04T00:00:00Z", "etag": '"prev"'}
    connector = PlacspAtomConnector()
    with patch("scraper.atom_live.iter_live_entries", return_value=([], meta)):
        assert list(connector.fetch(previo)) == []
    assert connector.new_cursor() == {**previo, "last_modified": None}


def test_parse_da_la_licitacion_de_la_entry() -> None:
    parsed = PlacspAtomConnector().parse(RawNotice("n", (entry(_CFS), _ACTUALIZADO)))

    assert parsed is not None
    assert (parsed.licitacion.titulo, parsed.licitacion.fuente) == (TITULO, "placsp")


def test_un_payload_corrupto_lanza() -> None:
    """``run_connector`` necesita la excepción para mandarlo a la DLQ."""
    with pytest.raises((TypeError, AttributeError)):
        PlacspAtomConnector().parse(RawNotice(natural_id="bad", payload=(object(), None)))


def test_repetir_la_pasada_no_duplica(tmp_db) -> None:
    with _feed_vivo():
        nuevas = [run_connector(PlacspAtomConnector()).nuevas for _ in range(2)]
    assert nuevas == [1, 0]


@pytest.mark.parametrize(("year", "month", "campo"), [(2026, 13, "month"), (1999, 1, "year")])
def test_el_bulk_rechaza_un_mes_imposible(year: int, month: int, campo: str) -> None:
    with pytest.raises(ValueError, match=campo):
        PlacspBulkConnector(year, month)


@pytest.mark.parametrize("publicado", [False, True])
def test_el_bulk_emite_las_entries_del_zip_de_su_mes(tmp_path: Path, publicado: bool) -> None:
    zip_path = tmp_path / "mes.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("licitaciones_202607.atom", f'<feed xmlns="{ATOM}">{entry_xml(_CFS)}</feed>')

    connector = PlacspBulkConnector(2026, 7)
    with patch(
        "scraper.bulk_downloader.download_month", return_value=zip_path if publicado else None
    ):
        notices = list(connector.fetch(None))

    assert [etree.QName(n.payload[0]).localname for n in notices] == ["entry"] * publicado
    # Parametrizado por mes: no deja cursor.
    assert (connector.source_id, connector.new_cursor()) == ("bulk_202607", None)
