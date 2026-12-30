"""Entries CODICE mínimas y expedientes reales para los tests del parser de PLACSP."""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree

from scraper.codice_parser import NS, parse_entry, parse_entry_unfiltered

FIXTURES = Path(__file__).parent / "fixtures" / "placsp"
ATOM = NS["atom"]
TITULO = "Mantenimiento SAP ERP"  # dentro del universo que deja pasar `parse_entry`
_DECLARACIONES = f'xmlns="{ATOM}" ' + " ".join(f'xmlns:{p}="{u}"' for p, u in NS.items())

# El filtrado y el que alimenta el dataset ML tienen que leer lo mismo.
LOS_DOS_PARSERS = pytest.mark.parametrize("parse", [parse_entry, parse_entry_unfiltered])


def entry_xml(
    cfs: str | None = "",
    *,
    titulo: str | None = TITULO,
    summary: str | None = None,
    actualizado: str | None = "2026-10-01T10:00:00Z",
) -> str:
    """Una entry de Atom con ``cfs`` dentro de ``ContractFolderStatus``; ``None`` omite el nodo."""
    nodos = (
        ("title", titulo),
        ("updated", actualizado),
        ("summary", summary),
        ("cacext:ContractFolderStatus", cfs),
    )
    cuerpo = "".join(f"<{tag}>{valor}</{tag}>" for tag, valor in nodos if valor is not None)
    return (
        f"<entry {_DECLARACIONES}><id>https://example.com/atom-1</id>"
        f'<link href="https://example.com/e1"/>{cuerpo}</entry>'
    )


def entry(cfs: str | None = "", **atom: str | None) -> etree._Element:
    return etree.fromstring(entry_xml(cfs, **atom).encode())


def entry_real(nombre: str) -> etree._Element:
    """El expediente de un fixture, venga suelto o dentro de su feed."""
    return next(etree.parse(str(FIXTURES / nombre)).getroot().iter(f"{{{ATOM}}}entry"))


def anuncio(*fechas: str, codigo: str | None = None) -> str:
    """``ValidNoticeInfo`` con una publicación por fecha."""
    publicaciones = "".join(
        "<cacext:AdditionalPublicationStatus><cacext:AdditionalPublicationDocumentReference>"
        f"<cbc:IssueDate>{fecha}</cbc:IssueDate>"
        "</cacext:AdditionalPublicationDocumentReference></cacext:AdditionalPublicationStatus>"
        for fecha in fechas
    )
    tipo = f"<cbcext:NoticeTypeCode>{codigo}</cbcext:NoticeTypeCode>" if codigo else ""
    return f"<cacext:ValidNoticeInfo>{tipo}{publicaciones}</cacext:ValidNoticeInfo>"


def adjudicacion(
    *,
    importe: str = "47000.5",
    pagable: str = "56870.61",
    minima: str = "40000",
    maxima: str = "55000",
    fecha: str = "2024-04-01",
    lote: str | None = None,
) -> str:
    """``TenderResult`` con cinco ofertas y un ganador."""
    ref_lote = (
        f"<cac:ProcurementProjectLotReference><cbc:ID>{lote}</cbc:ID>"
        "</cac:ProcurementProjectLotReference>"
        if lote
        else ""
    )
    return (
        f"<cac:TenderResult>{ref_lote}<cbc:AwardDate>{fecha}</cbc:AwardDate>"
        "<cbc:ReceivedTenderQuantity>5</cbc:ReceivedTenderQuantity>"
        f"<cbc:LowerTenderAmount>{minima}</cbc:LowerTenderAmount>"
        f"<cbc:HigherTenderAmount>{maxima}</cbc:HigherTenderAmount>"
        "<cac:WinningParty>"
        "<cac:PartyIdentification><cbc:ID>B12345678</cbc:ID></cac:PartyIdentification>"
        "<cac:PartyName><cbc:Name>Empresa SL</cbc:Name></cac:PartyName></cac:WinningParty>"
        "<cac:AwardedTenderedProject><cac:LegalMonetaryTotal>"
        f"<cbc:TaxExclusiveAmount>{importe}</cbc:TaxExclusiveAmount>"
        f"<cbc:PayableAmount>{pagable}</cbc:PayableAmount>"
        "</cac:LegalMonetaryTotal></cac:AwardedTenderedProject></cac:TenderResult>"
    )
