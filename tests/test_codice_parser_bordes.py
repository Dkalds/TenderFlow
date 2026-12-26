"""Bordes del parser CODICE que el corpus golden no ejercita.

Los anuncios del corpus traen siempre nombre de proyecto, un ``summary`` que
coincide con CODICE y criterios bien formados. Con eso, una regresión en los
respaldos (título del Atom, órgano o estado del ``summary``), en la clave del
órgano o en los criterios mal formados pasaba sin que ningún test la viera:
lo destapó el muestreo de mutación de 2026-12.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest
from lxml import etree

from db.database import CondicionesCodice, Licitacion
from scraper.codice_parser import (
    ESQUEMAS_ORGANO_AGREGADAS,
    _text,
    acotar_por_organo,
    clave_de_entry,
    cpvs_del_proyecto,
    criterio_es_precio,
    organo_de_entry,
    parse_adjudicaciones,
    parse_condiciones,
    parse_document_references,
    parse_entry,
    parse_entry_unfiltered,
    parse_lotes,
    parse_modificaciones,
    parse_summary,
    peso_precio_de_criterios,
)
from tests.feeds import parse_feed

_ATOM = "http://www.w3.org/2005/Atom"
_NS = {
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cacext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2",
    "cbcext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2",
}
_DECLARACIONES = f'xmlns="{_ATOM}" ' + " ".join(f'xmlns:{p}="{u}"' for p, u in _NS.items())
_TITULO = "Mantenimiento SAP ERP"
_SUMMARY = (
    "Id licitación: S-1; Órgano de Contratación: Órgano del summary; Importe: 9,99 GBP; Estado: PUB"
)


def _entry_xml(
    cfs: str | None = "",
    *,
    titulo: str | None = _TITULO,
    summary: str | None = None,
    actualizado: str | None = "2026-10-01T10:00:00Z",
) -> str:
    partes = ["<id>https://example.com/atom-1</id>"]
    if titulo is not None:
        partes.append(f"<title>{titulo}</title>")
    if actualizado is not None:
        partes.append(f"<updated>{actualizado}</updated>")
    partes.append('<link href="https://example.com/e1"/>')
    if summary is not None:
        partes.append(f"<summary>{summary}</summary>")
    if cfs is not None:
        partes.append(f"<cacext:ContractFolderStatus>{cfs}</cacext:ContractFolderStatus>")
    return f"<entry {_DECLARACIONES}>{''.join(partes)}</entry>"


def _entry(
    cfs: str | None = "",
    *,
    titulo: str | None = _TITULO,
    summary: str | None = None,
    actualizado: str | None = "2026-10-01T10:00:00Z",
) -> etree._Element:
    xml = _entry_xml(cfs, titulo=titulo, summary=summary, actualizado=actualizado)
    return etree.fromstring(xml.encode())


def _organo(*ids: tuple[str | None, str]) -> str:
    """``LocatedContractingParty`` con un ``PartyIdentification`` por (esquema, valor)."""
    nodos = "".join(
        "<cac:PartyIdentification>"
        + (f'<cbc:ID schemeName="{esquema}">' if esquema else "<cbc:ID>")
        + f"{valor}</cbc:ID></cac:PartyIdentification>"
        for esquema, valor in ids
    )
    return (
        "<cacext:LocatedContractingParty><cac:Party>"
        f"{nodos}<cac:PartyName><cbc:Name>Órgano CODICE</cbc:Name></cac:PartyName>"
        "</cac:Party></cacext:LocatedContractingParty>"
    )


# ── Lectura de nodos y summary ───────────────────────────────────────────────


def test_un_nodo_vacio_no_tiene_texto_y_un_atributo_da_su_valor() -> None:
    entry = _entry("<cbc:ContractFolderID/>")

    assert _text(entry, "./cacext:ContractFolderStatus/cbc:ContractFolderID") is None
    assert _text(entry, "./atom:link/@href") == "https://example.com/e1"


def test_el_importe_del_summary_admite_coma_decimal() -> None:
    assert parse_summary(_SUMMARY)["importe"] == 9.99


# ── Adjudicaciones, lotes y documentos ───────────────────────────────────────


def test_el_lote_de_una_adjudicacion_en_la_segunda_forma_y_un_ganador_sin_nombre() -> None:
    """Un ``WinningParty`` sin nombre se salta sin perder a los que van detrás."""
    entry = _entry(
        "<cac:TenderResult>"
        "<cac:WinningParty><cac:PartyName><cbc:Name/></cac:PartyName></cac:WinningParty>"
        "<cac:WinningParty><cac:PartyName><cbc:Name>Empresa B SL</cbc:Name></cac:PartyName>"
        "</cac:WinningParty>"
        "<cac:AwardedTenderedProject><cac:ProcurementProjectLot><cbc:ID>2</cbc:ID>"
        "</cac:ProcurementProjectLot></cac:AwardedTenderedProject>"
        "</cac:TenderResult>"
    )

    adjudicaciones = parse_adjudicaciones(entry, "E-1")

    assert [(a.nombre, a.lote_numero_raw) for a in adjudicaciones] == [("Empresa B SL", "2")]


def test_un_lote_sin_numero_no_se_lleva_por_delante_a_los_siguientes() -> None:
    lote = (
        "<cac:ProcurementProjectLot>{id}<cac:TenderingTerms><cac:AwardingTerms>"
        "<cac:AwardingCriteria><cbc:Description>Precio</cbc:Description>"
        "<cbc:WeightNumeric>100</cbc:WeightNumeric></cac:AwardingCriteria>"
        "</cac:AwardingTerms></cac:TenderingTerms></cac:ProcurementProjectLot>"
    )
    entry = _entry(lote.format(id="") + lote.format(id="<cbc:ID>2</cbc:ID>"))

    assert [lote.numero for lote in parse_lotes(entry, "E-1")] == ["2"]
    assert [c.lote_numero for c in parse_condiciones(entry).criterios] == ["2"]


@pytest.mark.parametrize(
    ("uri", "se_guarda"),
    [
        ("http://example.com/pliego.pdf", True),
        ("https://example.com/pliego.pdf", True),
        ("http://[::1/pliego.pdf", False),
        ("javascript:alert(1)", False),
    ],
)
def test_solo_se_guardan_urls_http_que_se_pueden_analizar(uri: str, se_guarda: bool) -> None:
    entry = _entry(
        "<cac:LegalDocumentReference><cbc:ID>pliego.pdf</cbc:ID><cac:Attachment>"
        f"<cac:ExternalReference><cbc:URI>{uri}</cbc:URI></cac:ExternalReference>"
        "</cac:Attachment></cac:LegalDocumentReference>"
    )

    assert bool(parse_document_references(entry)) is se_guarda


def test_cpvs_del_proyecto_lee_por_defecto_el_proyecto_del_expediente() -> None:
    entry = _entry(
        "<cac:ProcurementProject>"
        "<cac:RequiredCommodityClassification><cbc:ItemClassificationCode>72000000"
        "</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>"
        "<cac:RequiredCommodityClassification><cbc:ItemClassificationCode>48000000"
        "</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>"
        "</cac:ProcurementProject>"
    )

    assert cpvs_del_proyecto(entry) == ["72000000", "48000000"]


# ── Modificaciones ───────────────────────────────────────────────────────────


def _modificacion(cuerpo: str) -> str:
    return f"<cac:ContractModification>{cuerpo}</cac:ContractModification>"


def test_una_modificacion_sin_numero_ni_unidad_toma_su_posicion_y_su_moneda() -> None:
    entry = _entry(
        _modificacion(
            "<cbc:ContractModificationDurationMeasure>6</cbc:ContractModificationDurationMeasure>"
            "<cac:ContractModificationLegalMonetaryTotal>"
            '<cbc:TaxExclusiveAmount currencyID="EUR">1000</cbc:TaxExclusiveAmount>'
            "</cac:ContractModificationLegalMonetaryTotal>"
        )
    )

    (modificacion,) = parse_modificaciones(entry, "E-1")

    assert modificacion.numero == "#1"
    assert (modificacion.plazo_modificacion, modificacion.plazo_unidad) == (6.0, None)
    assert modificacion.moneda == "EUR"


def test_las_modificaciones_numeradas_van_antes_que_las_de_numero_no_numerico() -> None:
    entry = _entry(_modificacion("<cbc:ID>B</cbc:ID>") + _modificacion("<cbc:ID>100</cbc:ID>"))

    assert [m.numero for m in parse_modificaciones(entry, "E-1")] == ["100", "B"]


# ── Órgano y clave del expediente ────────────────────────────────────────────


def test_el_dir3_salta_los_identificadores_vacios() -> None:
    entry = _entry(
        _organo(("DIR3", ""), ("DIR3", "E00003801"))
        + "<cbc:ContractFolderID>E-1</cbc:ContractFolderID>"
    )

    lic = parse_entry_unfiltered(entry)

    assert lic is not None and lic.organo_dir3 == "E00003801"


def test_un_esquema_con_el_valor_vacio_no_tapa_el_siguiente() -> None:
    entry = _entry(_organo(("ID_PLATAFORMA", ""), ("NIF", "S2800000A")))

    assert organo_de_entry(entry) == ("S2800000A", "NIF")


@pytest.mark.parametrize(
    ("ids", "esperado"),
    [
        ([("DIR3", "L01280796"), ("ID_OC_PLAT", "123")], ("123", "ID_OC_PLAT")),
        ([("ID_PLATAFORMA", "999"), ("DIR3", "L01280796")], ("L01280796", "DIR3")),
    ],
)
def test_las_plataformas_agregadas_acotan_por_su_propio_esquema(
    ids: list[tuple[str, str]], esperado: tuple[str, str]
) -> None:
    """En la sindicación 1044 el órgano viene en ``ID_OC_PLAT``, con DIR3 de respaldo."""
    entry = _entry(_organo(*ids))

    assert organo_de_entry(entry, esquemas=ESQUEMAS_ORGANO_AGREGADAS) == esperado


@pytest.mark.parametrize(
    ("cfs", "clave"),
    [
        (
            _organo(("ID_PLATAFORMA", "999")) + "<cbc:ContractFolderID>E-1</cbc:ContractFolderID>",
            "placsp:999:E-1",
        ),
        (_organo(("ID_PLATAFORMA", "999")), None),
        ("<cbc:ContractFolderID>E-1</cbc:ContractFolderID>", None),
    ],
)
def test_sin_expediente_o_sin_organo_no_hay_clave(cfs: str, clave: str | None) -> None:
    """Una clave sin órgano es la que pisa expedientes de otros órganos."""
    assert clave_de_entry(_entry(cfs)) == clave


def test_acotar_por_organo_pone_la_clave_placsp_y_sin_organo_no_toca_nada() -> None:
    con = _entry(
        _organo(("ID_PLATAFORMA", "999")) + "<cbc:ContractFolderID>E-1</cbc:ContractFolderID>"
    )
    sin = _entry("<cbc:ContractFolderID>E-2</cbc:ContractFolderID>")
    lic_con = parse_entry_unfiltered(con)
    lic_sin = parse_entry_unfiltered(sin)
    assert lic_con is not None and lic_sin is not None

    assert acotar_por_organo(lic_con, con) == ("999", "ID_PLATAFORMA")
    assert (lic_con.id_externo, lic_con.organo_ref_fuente) == ("placsp:999:E-1", "999")
    assert acotar_por_organo(lic_sin, sin) is None
    assert lic_sin.id_externo == "E-2"


# ── Criterios: peso del precio ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("criterios", "peso"),
    [
        pytest.param([(55.0, True), (40.0, False)], 55.0, id="suma-95"),
        pytest.param([(60.0, True), (45.0, False)], 60.0, id="suma-105"),
        pytest.param([(60.0, True), (45.5, False)], None, id="suma-105-y-medio"),
        # 0,5 + 0,45 suma 0,95 exacto en coma flotante; 0,55 + 0,40 se pasa.
        pytest.param([(0.5, True), (0.45, False)], 50.0, id="fraccion-0-95"),
        pytest.param([(0.60, True), (0.45, False)], 60.0, id="fraccion-1-05"),
        pytest.param([(0.60, True), (0.90, False)], None, id="fraccion-1-5"),
        pytest.param([(None, False), (60.0, True), (40.0, False)], 60.0, id="sin-peso-primero"),
    ],
)
def test_el_peso_del_precio_solo_sale_con_la_escala_clara(
    criterios: list[tuple[float | None, bool]], peso: float | None
) -> None:
    assert peso_precio_de_criterios(criterios) == peso


def test_el_coste_de_ubl_es_el_precio() -> None:
    assert criterio_es_precio("COST", None, "Criterio 1") is True


# ── Criterios, garantías y solvencia mal formados ────────────────────────────


def _condiciones(terminos: str) -> CondicionesCodice:
    return parse_condiciones(_entry(f"<cac:TenderingTerms>{terminos}</cac:TenderingTerms>"))


def test_un_comentario_entre_criterios_no_corta_la_lectura() -> None:
    condiciones = _condiciones(
        "<cac:AwardingTerms><!-- nota del órgano -->"
        "<cac:AwardingCriteria><cbc:Description>Precio</cbc:Description>"
        "<cbc:WeightNumeric>100</cbc:WeightNumeric></cac:AwardingCriteria>"
        "</cac:AwardingTerms>"
    )

    assert [c.descripcion for c in condiciones.criterios] == ["Precio"]


def test_criterios_ubl_con_nombre_subtipo_y_subcriterio() -> None:
    """Grafía UBL 2.1: ``Name`` en vez de ``Description`` y los nombres ``...Criterion``."""
    condiciones = _condiciones(
        "<cac:AwardingTerms><cac:AwardingCriterion>"
        "<cbc:Name>Calidad técnica</cbc:Name><cbc:WeightNumeric>100</cbc:WeightNumeric>"
        "<cbc:AwardingCriterionSubTypeCode>02</cbc:AwardingCriterionSubTypeCode>"
        "<cac:SubordinateAwardingCriterion><cbc:Name>Metodología</cbc:Name>"
        "</cac:SubordinateAwardingCriterion>"
        "</cac:AwardingCriterion></cac:AwardingTerms>"
    )

    padre, hijo = condiciones.criterios
    assert (padre.descripcion, padre.subtipo_codigo) == ("Calidad técnica", "02")
    assert (hijo.descripcion, hijo.padre_orden) == ("Metodología", 1)


def test_el_hijo_de_un_criterio_vacio_sube_a_su_abuelo() -> None:
    condiciones = _condiciones(
        "<cac:AwardingTerms><cac:AwardingCriteria>"
        "<cbc:Description>Calidad</cbc:Description><cbc:WeightNumeric>100</cbc:WeightNumeric>"
        "<cac:SubordinateAwardingCriteria>"
        "<cac:SubordinateAwardingCriteria><cbc:Description>Equipo</cbc:Description>"
        "</cac:SubordinateAwardingCriteria>"
        "</cac:SubordinateAwardingCriteria>"
        "</cac:AwardingCriteria></cac:AwardingTerms>"
    )

    assert [(c.descripcion, c.padre_orden) for c in condiciones.criterios] == [
        ("Calidad", None),
        ("Equipo", 1),
    ]


def _criterios_raiz(*pesos: str | None) -> str:
    return (
        "<cac:AwardingTerms>"
        + "".join(
            f"<cac:AwardingCriteria><cbc:Description>C{i}</cbc:Description>"
            + (f"<cbc:WeightNumeric>{peso}</cbc:WeightNumeric>" if peso is not None else "")
            + "</cac:AwardingCriteria>"
            for i, peso in enumerate(pesos)
        )
        + "</cac:AwardingTerms>"
    )


@pytest.mark.parametrize(
    ("pesos", "pct"),
    [
        pytest.param(("100", "0"), [100.0, 0.0], id="un-cero-es-un-porcentaje"),
        pytest.param(("60", "40", None), [60.0, 40.0, None], id="uno-sin-peso"),
        pytest.param(("55", "40"), [55.0, 40.0], id="suma-95"),
        pytest.param(("60", "45"), [60.0, 45.0], id="suma-105"),
        pytest.param(("0.5", "0.45"), [50.0, 45.0], id="fraccion-0-95"),
        pytest.param(("0.60", "0.45"), [60.0, 45.0], id="fraccion-1-05"),
    ],
)
def test_el_porcentaje_de_cada_criterio_raiz(
    pesos: tuple[str | None, ...], pct: list[float | None]
) -> None:
    condiciones = _condiciones(_criterios_raiz(*pesos))

    assert [c.peso_pct for c in condiciones.criterios] == pct


def test_una_garantia_vacia_no_se_lleva_las_siguientes() -> None:
    condiciones = _condiciones(
        "<cac:RequiredFinancialGuarantee/>"
        "<cac:RequiredFinancialGuarantee><cbc:GuaranteeTypeCode>2</cbc:GuaranteeTypeCode>"
        "</cac:RequiredFinancialGuarantee>"
    )

    assert [g.tipo_codigo for g in condiciones.garantias] == ["2"]


def test_la_solvencia_mal_formada_no_se_lleva_los_requisitos_buenos() -> None:
    """Un comentario, un requisito vacío, uno sin código pero con texto, la grafía
    UBL de la técnica y categorías de clasificación con solo nombre."""
    condiciones = _condiciones(
        "<cac:TendererQualificationRequest><!-- sin datos -->"
        "<cac:FinancialEvaluationCriteria/>"
        "<cac:FinancialEvaluationCriteria><cbc:Description>Seguro de responsabilidad"
        "</cbc:Description></cac:FinancialEvaluationCriteria>"
        "<cac:TechnicalEvaluationCriterion><cbc:Description>Tres trabajos similares"
        "</cbc:Description></cac:TechnicalEvaluationCriterion>"
        "<cac:RequiredBusinessClassificationScheme>"
        "<cac:ClassificationCategory/>"
        "<cac:ClassificationCategory><cbc:Description>Grupo V, subgrupo 2</cbc:Description>"
        "</cac:ClassificationCategory>"
        "</cac:RequiredBusinessClassificationScheme>"
        "</cac:TendererQualificationRequest>"
    )

    assert [(r.clase, r.tipo_codigo, r.descripcion) for r in condiciones.solvencia] == [
        ("economica", None, "Seguro de responsabilidad"),
        ("tecnica", None, "Tres trabajos similares"),
        ("clasificacion", None, "Grupo V, subgrupo 2"),
    ]


# ── parse_entry y parse_entry_unfiltered: CODICE manda, el summary respalda ──

_CODICE_COMPLETO = (
    "<cbc:ContractFolderID>E-1</cbc:ContractFolderID>"
    "<cbcext:ContractFolderStatusCode>ADJ</cbcext:ContractFolderStatusCode>"
    + _organo(("ID_PLATAFORMA", "999"), ("DIR3", "E00003801"))
    + "<cac:ProcurementProject><cbc:Name>Soporte SAP S/4HANA</cbc:Name>"
    "<cbc:TypeCode>2</cbc:TypeCode>"
    "<cac:RequiredCommodityClassification><cbc:ItemClassificationCode>72267100"
    "</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>"
    '<cac:BudgetAmount><cbc:TaxExclusiveAmount currencyID="USD">1000</cbc:TaxExclusiveAmount>'
    "</cac:BudgetAmount>"
    '<cac:PlannedPeriod><cbc:DurationMeasure unitCode="MON">12</cbc:DurationMeasure>'
    "<cbc:StartDate>2027-01-01</cbc:StartDate><cbc:EndDate>2027-12-31</cbc:EndDate>"
    "</cac:PlannedPeriod>"
    "<cac:ContractExtension><cac:OptionValidityPeriod><cbc:Description>Un año más"
    "</cbc:Description></cac:OptionValidityPeriod></cac:ContractExtension>"
    "</cac:ProcurementProject>"
)

_Parser = Callable[[etree._Element], Licitacion | None]
_PARSERS = pytest.mark.parametrize("parse", [parse_entry, parse_entry_unfiltered])


@_PARSERS
def test_lo_que_publica_codice_manda_sobre_el_summary(parse: _Parser) -> None:
    lic = parse(_entry(_CODICE_COMPLETO, summary=_SUMMARY))

    assert lic is not None
    assert (lic.id_externo, lic.titulo, lic.estado) == ("E-1", "Soporte SAP S/4HANA", "ADJ")
    assert (lic.organo_contratacion, lic.organo_dir3, lic.organo_ref_fuente) == (
        "Órgano CODICE",
        "E00003801",
        "999",
    )
    assert (lic.importe, lic.moneda, lic.tipo_contrato, lic.cpv) == (1000.0, "USD", "2", "72267100")
    assert (lic.duracion_valor, lic.duracion_unidad) == (12.0, "MON")
    assert (lic.fecha_inicio, lic.fecha_fin) == ("2027-01-01", "2027-12-31")
    assert (lic.prorroga_descripcion, lic.url) == ("Un año más", "https://example.com/e1")


@_PARSERS
def test_sin_codice_vale_el_summary(parse: _Parser) -> None:
    lic = parse(_entry(None, summary=_SUMMARY))

    assert lic is not None
    assert (lic.id_externo, lic.titulo, lic.descripcion) == ("S-1", _TITULO, _SUMMARY)
    assert (lic.organo_contratacion, lic.estado) == ("Órgano del summary", "PUB")
    assert (lic.importe, lic.moneda) == (9.99, "GBP")


@_PARSERS
def test_sin_codice_ni_summary_el_id_es_el_del_atom_y_la_moneda_euros(parse: _Parser) -> None:
    lic = parse(_entry(None))

    assert lic is not None
    assert (lic.id_externo, lic.moneda, lic.organo_contratacion) == (
        "https://example.com/atom-1",
        "EUR",
        None,
    )


def test_sin_titulo_en_ningun_sitio_el_negativo_lo_dice() -> None:
    lic = parse_entry_unfiltered(_entry(None, titulo=None))

    assert lic is not None and lic.titulo == "(sin título)"


def test_cada_campo_critico_que_falta_se_cuenta() -> None:
    """``parser_field_null_total`` es la alarma de pérdida silenciosa de datos."""
    from prometheus_client import REGISTRY

    campos = (
        "organo_contratacion",
        "importe",
        "cpv",
        "estado",
        "fecha_publicacion",
        "fecha_limite",
        "procedimiento",
        "tramitacion",
        "peso_precio_pct",
        "criterios_adjudicacion",
        "garantias",
        "solvencia",
    )

    def cuentas() -> dict[str, float]:
        return {
            campo: REGISTRY.get_sample_value("parser_field_null_total", {"field": campo}) or 0.0
            for campo in campos
        }

    antes = cuentas()
    parse_entry(_entry("<cbc:ContractFolderID>E-1</cbc:ContractFolderID>", actualizado=None))
    vacia = cuentas()
    parse_entry(
        _entry(
            "<cbc:ContractFolderID>E-2</cbc:ContractFolderID><cac:TenderingTerms>"
            + _criterios_raiz("100")
            + "<cac:RequiredFinancialGuarantee><cbc:GuaranteeTypeCode>2</cbc:GuaranteeTypeCode>"
            "</cac:RequiredFinancialGuarantee><cac:TendererQualificationRequest>"
            "<cac:FinancialEvaluationCriteria><cbc:Description>Seguro</cbc:Description>"
            "</cac:FinancialEvaluationCriteria></cac:TendererQualificationRequest>"
            "</cac:TenderingTerms>"
        )
    )
    con_condiciones = cuentas()

    assert {c: vacia[c] - antes[c] for c in campos} == dict.fromkeys(campos, 1.0)
    for campo in ("criterios_adjudicacion", "garantias", "solvencia"):
        assert con_condiciones[campo] == vacia[campo], campo


# ── El fichero entero ────────────────────────────────────────────────────────


def test_un_ampersand_sin_escapar_no_tira_el_fichero() -> None:
    feed = f'<feed xmlns="{_ATOM}">{_entry_xml(summary="Lote A & B")}</feed>'

    assert [lic.titulo for lic, _ in parse_feed(feed.encode())] == [_TITULO]


def test_una_entidad_externa_no_se_resuelve(tmp_path: Path) -> None:
    """XXE: el feed lo escribe un tercero y no puede leer ficheros de la máquina."""
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("CONTENIDO-PRIVADO", encoding="utf-8")
    feed = textwrap.dedent(f"""\
        <?xml version="1.0"?>
        <!DOCTYPE feed [<!ENTITY xxe SYSTEM "file://{secreto}">]>
        <feed xmlns="{_ATOM}">{_entry_xml(titulo=f"{_TITULO} &xxe;")}</feed>
    """)

    titulos = [lic.titulo for lic, _ in parse_feed(feed.encode())]

    # La entrada sale: sin esto, un feed descartado entero pasaría el test.
    assert len(titulos) == 1
    assert "CONTENIDO-PRIVADO" not in titulos[0]
