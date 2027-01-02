"""``scraper/codice_parser.py``: summary, plazo, lotes, adjudicaciones y documentos."""

from __future__ import annotations

from unittest.mock import MagicMock, call

import pytest
from lxml import etree

from scraper.codice_parser import (
    _float,
    _int,
    _text,
    parse_adjudicaciones,
    parse_document_references,
    parse_entry,
    parse_lotes,
    parse_summary,
)
from tests.codice_comun import ATOM, LOS_DOS_PARSERS, TITULO, adjudicacion, entry, entry_xml
from tests.feeds import parse_feed

_PLIEGO = "https://contrataciondelestado.es/pliego.pdf"


@pytest.mark.parametrize(
    ("importe", "esperado"),
    [
        pytest.param("150000.00 EUR", {"importe": 150000.0, "moneda": "EUR"}, id="punto-decimal"),
        pytest.param("9,99 GBP", {"importe": 9.99, "moneda": "GBP"}, id="coma-decimal"),
        pytest.param("5000", {"importe": 5000.0, "moneda": "EUR"}, id="sin-moneda-es-euros"),
        pytest.param("1.234,56 EUR", {"moneda": "EUR"}, id="miles-y-decimales-sin-importe"),
    ],
)
def test_parse_summary(importe: str, esperado: dict[str, object]) -> None:
    summary = (
        "Id licitación: ABC-123; Órgano de Contratación: Ministerio de Hacienda;"
        f" Importe: {importe}; Estado: PUB"
    )
    fijos = {
        "id_externo": "ABC-123",
        "organo_contratacion": "Ministerio de Hacienda",
        "estado": "PUB",
    }
    assert parse_summary(summary) == fijos | esperado


@pytest.mark.parametrize("summary", [None, "", "Texto sin formato esperado"])
def test_un_summary_ausente_o_sin_el_formato_no_da_nada(summary: str | None) -> None:
    assert parse_summary(summary) == {}


@pytest.mark.parametrize(
    ("lee", "xml", "esperado"),
    [
        (_text, "<v>hello</v>", "hello"),
        (_text, "<v/>", None),
        (_text, "", None),
        (_float, "<v>1234.56</v>", 1234.56),
        (_float, "<v>1234,56</v>", 1234.56),
        (_float, "<v>not_a_number</v>", None),
        (_int, "<v>7</v>", 7),
        (_int, "", None),
    ],
)
def test_lectura_de_un_nodo(lee, xml: str, esperado: object) -> None:
    assert lee(etree.fromstring(f"<r>{xml}</r>"), "./v") == esperado


def test_text_lee_atributos_y_admite_un_elemento_ausente() -> None:
    assert _text(entry(), "./atom:link/@href") == "https://example.com/e1"
    assert _text(None, "./a") is None


def test_una_entry_sin_ningun_id_se_descarta() -> None:
    sin_id = f'<entry xmlns="{ATOM}"><title>{TITULO}</title></entry>'

    assert parse_entry(etree.fromstring(sin_id)) is None


# ── Plazo de presentación ────────────────────────────────────────────────────

# Fin de la ejecución: otro nodo y otro significado que el plazo de presentación.
_EJECUCION = (
    "<cac:ProcurementProject><cac:PlannedPeriod><cbc:EndDate>2027-12-31</cbc:EndDate>"
    "</cac:PlannedPeriod></cac:ProcurementProject>"
)
_PRESENTACION = "TenderSubmissionDeadlinePeriod"


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("periodo", "dia", "hora", "fecha_limite"),
    [
        # En invierno la península va una hora por delante de UTC; en verano, dos.
        (_PRESENTACION, "2026-01-15", "23:59:00", "2026-01-15T22:59:00+00:00"),
        (_PRESENTACION, "2026-04-10", "09:00:00", "2026-04-10T07:00:00+00:00"),
        (
            "ParticipationRequestReceptionPeriod",
            "2026-03-01",
            "12:00:00",
            "2026-03-01T11:00:00+00:00",
        ),
    ],
)
def test_fecha_limite_en_utc(parse, periodo: str, dia: str, hora: str, fecha_limite: str) -> None:
    plazo = (
        f"<cac:TenderingProcess><cac:{periodo}><cbc:EndDate>{dia}</cbc:EndDate>"
        f"<cbc:EndTime>{hora}</cbc:EndTime></cac:{periodo}></cac:TenderingProcess>"
    )
    lic = parse(entry(_EJECUCION + plazo))

    assert (lic.fecha_limite, lic.fecha_fin) == (fecha_limite, "2027-12-31")


def test_sin_tendering_process_no_se_infiere_el_plazo_de_la_ejecucion() -> None:
    lic = parse_entry(entry(_EJECUCION))

    assert lic is not None
    assert (lic.fecha_limite, lic.fecha_fin) == (None, "2027-12-31")


# ── Lotes y adjudicaciones ───────────────────────────────────────────────────


def _lote(
    numero: str, titulo: str, cpv: str, importe: str, campo: str = "TaxExclusiveAmount"
) -> str:
    return (
        f"<cac:ProcurementProjectLot><cbc:ID>{numero}</cbc:ID><cac:ProcurementProject>"
        f"<cbc:Name>{titulo}</cbc:Name><cac:RequiredCommodityClassification>"
        f"<cbc:ItemClassificationCode>{cpv}</cbc:ItemClassificationCode>"
        "</cac:RequiredCommodityClassification><cac:BudgetAmount>"
        f"<cbc:{campo}>{importe}</cbc:{campo}></cac:BudgetAmount>"
        "</cac:ProcurementProject></cac:ProcurementProjectLot>"
    )


def test_parse_lotes_hereda_el_plazo_del_expediente_y_dice_la_base_del_importe() -> None:
    lotes = parse_lotes(
        entry(
            _lote("1", "Lote informático", "72000000-5", "10000.00")
            # Con solo el total, no se simula una base sin IVA.
            + _lote("2", "Lote soporte", "72200000-7", "20000.00", campo="TotalAmount")
        ),
        "LOTE-001",
        fallback_fecha_limite="2026-08-15T21:59:00+00:00",
    )

    assert [(x.numero, x.titulo, x.cpv, x.importe, x.importe_tipo) for x in lotes] == [
        ("1", "Lote informático", "72000000-5", 10_000.0, "sin_iva"),
        ("2", "Lote soporte", "72200000-7", 20_000.0, "con_iva"),
    ]
    assert {(x.licitacion_id, x.fecha_limite) for x in lotes} == {
        ("LOTE-001", "2026-08-15T21:59:00+00:00")
    }


def test_sin_lotes_ni_resultado_las_listas_quedan_vacias() -> None:
    assert parse_lotes(entry(), "E-1") == []
    assert parse_adjudicaciones(entry(), "E-1") == []


def test_parse_adjudicaciones() -> None:
    (adj,) = parse_adjudicaciones(entry(adjudicacion()), "ADJ-001")

    assert (adj.nombre, adj.nif, adj.n_ofertas_recibidas) == ("Empresa SL", "B12345678", 5)
    assert (adj.importe_adjudicado, adj.importe_pagable) == (47_000.5, 56_870.61)
    assert (adj.oferta_minima, adj.oferta_maxima) == (40_000.0, 55_000.0)
    assert (adj.fecha_adjudicacion, adj.lote_numero_raw) == ("2024-04-01", None)


@pytest.mark.parametrize(
    ("lee", "numero"),
    [
        *((_float, n) for n in ("NaN", "-INF", "9" * 401, "1000000000000")),
        *((_int, n) for n in ("2147483648", "9" * 401)),
    ],
)
def test_un_numero_que_no_cabe_en_su_columna_no_es_un_dato(lee, numero: str) -> None:
    assert lee(etree.fromstring(f"<r><v>{numero}</v></r>"), "./v") is None


def test_un_summary_con_un_importe_desmedido_se_lee_sin_importe() -> None:
    texto = "Id licitación: A; Órgano de Contratación: B; Importe: {} EUR; Estado: PUB"

    assert "importe" in parse_summary(texto.format("9" * 6))
    assert "importe" not in parse_summary(texto.format("9" * 401))


@pytest.mark.parametrize("importe", ["NaN", "INF", "9" * 401])
def test_un_importe_ilegible_o_una_fecha_que_no_existe_quedan_sin_informar(importe: str) -> None:
    (adj,) = parse_adjudicaciones(entry(adjudicacion(importe=importe, fecha="2024-02-31")), "E-1")

    assert (adj.importe_adjudicado, adj.fecha_adjudicacion) == (None, None)
    assert (adj.nombre, adj.importe_pagable) == ("Empresa SL", 56_870.61)


@LOS_DOS_PARSERS
def test_las_fechas_que_no_existen_no_llegan_a_la_licitacion(parse) -> None:
    publicacion = (
        "<cacext:ValidNoticeInfo><cacext:AdditionalPublicationStatus>"
        "<cacext:AdditionalPublicationDocumentReference><cbc:IssueDate>2026-02-30</cbc:IssueDate>"
        "</cacext:AdditionalPublicationDocumentReference></cacext:AdditionalPublicationStatus>"
        "</cacext:ValidNoticeInfo>"
    )
    plazo = (
        "<cac:TenderingProcess><cac:TenderSubmissionDeadlinePeriod>"
        "<cbc:EndDate>2026-09-31</cbc:EndDate><cbc:EndTime>14:00:00</cbc:EndTime>"
        "</cac:TenderSubmissionDeadlinePeriod></cac:TenderingProcess>"
    )
    ejecucion = _EJECUCION.replace("2027-12-31", "2027-11-31")

    lic = parse(entry(publicacion + ejecucion + plazo))

    assert (lic.fecha_limite, lic.fecha_fin) == (None, None)
    # Sin un día de anuncio legible queda el de la propia entrada.
    assert lic.fecha_publicacion == "2026-10-01"


def test_dos_lotes_con_la_misma_empresa_e_importe_se_distinguen_por_su_lote() -> None:
    """Sin ``lote_numero_raw`` la clave única de la BD descartaba una de las dos."""
    adjudicaciones = parse_adjudicaciones(
        entry(adjudicacion(lote="1") + adjudicacion(lote="2")), "LOTE-001"
    )

    assert [a.lote_numero_raw for a in adjudicaciones] == ["1", "2"]


def test_del_feed_salen_las_tecnologicas_con_sus_adjudicaciones() -> None:
    """El CPV informático no basta: «Mantenimiento vial» lo lleva y se descarta."""

    def _expediente(id_externo: str, titulo: str, resto: str = "") -> str:
        cfs = (
            f"<cbc:ContractFolderID>{id_externo}</cbc:ContractFolderID>"
            f"<cac:ProcurementProject><cbc:Name>{titulo}</cbc:Name>"
            "<cac:RequiredCommodityClassification><cbc:ItemClassificationCode>72267100-0"
            "</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>"
            f"</cac:ProcurementProject>{resto}"
        )
        return entry_xml(cfs, titulo=titulo)

    feed = (
        f'<feed xmlns="{ATOM}">'
        + _expediente("SAP-001", "Sistema SAP módulo FI", adjudicacion())
        + _expediente("VIAL-001", "Mantenimiento vial")
        + _expediente("SAP-002", "Soporte SAP HANA")
        + "</feed>"
    )

    assert [(lic.id_externo, len(adjs)) for lic, adjs in parse_feed(feed.encode())] == [
        ("SAP-001", 1),
        ("SAP-002", 0),
    ]


# ── Documentos ───────────────────────────────────────────────────────────────


def _documento(
    tag: str,
    uri: str | None,
    *,
    id_: str = "documento.pdf",
    nombre: str | None = None,
    hash_: str | None = None,
    codigo: str | None = None,
) -> str:
    """``*DocumentReference``; sin ``uri`` no lleva adjunto (reservado o no publicado)."""
    campos = "".join(
        f"<cbc:{campo}>{valor}</cbc:{campo}>"
        for campo, valor in (("URI", uri), ("FileName", nombre), ("DocumentHash", hash_))
        if valor
    )
    adjunto = (
        f"<cac:Attachment><cac:ExternalReference>{campos}</cac:ExternalReference></cac:Attachment>"
        if uri
        else ""
    )
    tipo = f"<cbc:DocumentTypeCode>{codigo}</cbc:DocumentTypeCode>" if codigo else ""
    return f"<{tag}><cbc:ID>{id_}</cbc:ID>{tipo}{adjunto}</{tag}>"


def test_document_references_con_su_tipo_nombre_y_hash() -> None:
    """PLACSP no manda ``FileName``: el nombre viaja en ``cbc:ID``, pero si viene, gana.

    El hash es la identidad del documento cuando rota la URI: partido en líneas por
    el serializador tiene que dar el mismo.
    """
    refs = parse_document_references(
        entry(
            _documento(
                "cac:LegalDocumentReference",
                _PLIEGO,
                id_="PCAP-expediente.pdf",
                nombre="PCAP.pdf",
                hash_="OCbO5xyQntBE\n        y+cK1a0r9pRmwO4=",  # pragma: allowlist secret
            )
            + _documento("cac:TechnicalDocumentReference", "http://example.com/ppt", id_="PPT.pdf")
            + _documento("cac:AdditionalDocumentReference", f"{_PLIEGO}?anexo=1", id_="anexo1.pdf")
            + _documento("cac:AdditionalDocumentReference", f"{_PLIEGO}?anexo=2", id_="anexo2.pdf")
        )
    )

    assert [(r.tipo, r.uri, r.filename, r.source_hash) for r in refs] == [
        ("legal", _PLIEGO, "PCAP.pdf", "OCbO5xyQntBEy+cK1a0r9pRmwO4="),  # pragma: allowlist secret
        ("technical", "http://example.com/ppt", "PPT.pdf", None),
        ("additional", f"{_PLIEGO}?anexo=1", "anexo1.pdf", None),
        ("additional", f"{_PLIEGO}?anexo=2", "anexo2.pdf", None),
    ]


@pytest.mark.parametrize("cfs", ["", _documento("cac:LegalDocumentReference", None)])
def test_sin_adjuntos_no_hay_referencias(cfs: str) -> None:
    assert parse_document_references(entry(cfs)) == []


@pytest.mark.parametrize(
    "uri",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "//evil.example/pliego.pdf",
        "/relativa/pliego.pdf",
        "ftp://evil.example/pliego.pdf",
        "https:///sin-host.pdf",
        "https://evil.example/con espacio.pdf",
        "http://[::1/pliego.pdf",
    ],
)
def test_una_uri_que_no_es_http_no_se_guarda(uri: str) -> None:
    """``cbc:URI`` la escribe quien publica y la consola la pinta como enlace."""
    refs = parse_document_references(
        entry(
            _documento("cac:LegalDocumentReference", uri)
            + _documento("cac:TechnicalDocumentReference", _PLIEGO)
        )
    )

    assert [(r.tipo, r.uri) for r in refs] == [("technical", _PLIEGO)]


def _general(codigo: str, uri: str | None, **campos: str) -> str:
    """Un documento que el órgano cuelga del expediente tras la licitación."""
    referencia = _documento("cacext:GeneralDocumentDocumentReference", uri, codigo=codigo, **campos)
    return f"<cacext:GeneralDocument>{referencia}</cacext:GeneralDocument>"


@pytest.mark.parametrize("campo", ["nombre", "id_"])
@pytest.mark.parametrize(
    ("codigo", "nombre", "es_acta"),
    [
        ("12", "Acta del órgano de asistencia", True),
        ("ZZZ", "Informe de valoración", True),
        ("ZZZ", "Informe criterios automaticos", True),
        ("ZZZ", "Adjudicación definitiva 0027", True),
        ("ZZZ", "Propuesta de adjudicación", True),
        ("ZZZ", "Anuncio de licitación", False),
        ("9", "Memoria justificativa", False),
        ("11", "Aprobación del expediente", False),
        ("14", "Informe ofertas anormales", False),
    ],
)
def test_de_los_documentos_generales_solo_entran_las_actas(
    codigo: str, nombre: str, es_acta: bool, campo: str
) -> None:
    """Las que traen las puntuaciones; el nombre sale de ``FileName`` y, sin él, de ``ID``."""
    refs = parse_document_references(entry(_general(codigo, _PLIEGO, **{campo: nombre})))

    esperado = [("acta", _PLIEGO, nombre)] if es_acta else []
    assert [(r.tipo, r.uri, r.filename) for r in refs] == esperado


def _publicacion(codigo: str, uri: str, nombre: str) -> str:
    """Un documento que cuelga del anuncio, como la resolución de adjudicación."""
    referencia = _documento(
        "cacext:AdditionalPublicationDocumentReference", uri, codigo=codigo, nombre=nombre
    )
    estado = (
        f"<cacext:AdditionalPublicationStatus>{referencia}</cacext:AdditionalPublicationStatus>"
    )
    return f"<cacext:ValidNoticeInfo>{estado}</cacext:ValidNoticeInfo>"


def test_la_resolucion_de_adjudicacion_entra_como_acta_y_no_depende_del_token() -> None:
    """El token de la URI rota: la identidad es el nombre y su repetición dentro del expediente."""

    def leidas(token: str) -> list[tuple[str, str | None]]:
        xml = (
            _publicacion("ACTA_ADJ", f"{_PLIEGO}?t={token}1", "DECRETO.pdf")
            + _publicacion("ACTA_ADJ", f"{_PLIEGO}?t={token}2", "DECRETO.pdf")
            + _publicacion("ACTA_FORM", f"{_PLIEGO}?t={token}3", "Contrato.pdf")
        )
        return [(r.tipo, r.source_hash) for r in parse_document_references(entry(xml))]

    assert leidas("a") == leidas("b")
    assert leidas("a") == [
        ("acta", "adjudicacion-DECRETO.pdf#1"),
        ("acta", "adjudicacion-DECRETO.pdf#2"),
    ]


@pytest.mark.parametrize(
    ("documento", "avisos"),
    [
        pytest.param(_general("12", None, id_="Acta"), [], id="acta-sin-uri"),
        pytest.param(
            _general("12", "javascript:alert(1)", nombre="Acta"),
            [call("codice_documento_uri_descartada", esquema="javascript")],
            id="acta-con-uri-no-http",
        ),
        # Lo que no es acta no se mira: su URI rara no es un descarte que avisar.
        pytest.param(_general("9", "javascript:alert(1)", nombre="Memoria"), [], id="memoria"),
        pytest.param(_general("ZZZ", "ftp://example.com/a", nombre="Anuncio"), [], id="anuncio"),
    ],
)
def test_solo_se_avisa_de_la_uri_descartada_de_un_acta(
    monkeypatch: pytest.MonkeyPatch, documento: str, avisos: list[object]
) -> None:
    registro = MagicMock()
    monkeypatch.setattr("scraper.codice_parser.log", registro)

    assert parse_document_references(entry(documento)) == []
    assert registro.warning.call_args_list == avisos
