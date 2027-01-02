"""Bordes del parser CODICE que el corpus golden no ejercita.

Los respaldos (título del Atom, órgano o estado del ``summary``), la clave del
órgano y los criterios mal formados: los expedientes reales del corpus no los traen.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from lxml import etree
from prometheus_client import REGISTRY

from db.database import CondicionesCodice, Licitacion
from scraper.codice_parser import (
    ESQUEMAS_ORGANO_AGREGADAS,
    acotar_por_organo,
    clave_de_entry,
    cpvs_del_proyecto,
    criterio_es_precio,
    organo_de_entry,
    parse_adjudicaciones,
    parse_condiciones,
    parse_entry,
    parse_entry_unfiltered,
    parse_lotes,
    parse_modificaciones,
    peso_precio_de_criterios,
)
from tests.codice_comun import ATOM, LOS_DOS_PARSERS, TITULO, entry, entry_xml
from tests.feeds import parse_feed

_SUMMARY = (
    "Id licitación: S-1; Órgano de Contratación: Órgano del summary; Importe: 9,99 GBP; Estado: PUB"
)
_FOLDER = "<cbc:ContractFolderID>E-1</cbc:ContractFolderID>"


def _organo(*ids: tuple[str, str]) -> str:
    """``LocatedContractingParty`` con un ``PartyIdentification`` por (esquema, valor)."""
    nodos = "".join(
        f'<cac:PartyIdentification><cbc:ID schemeName="{esquema}">{valor}</cbc:ID>'
        "</cac:PartyIdentification>"
        for esquema, valor in ids
    )
    return (
        "<cacext:LocatedContractingParty><cac:Party>"
        f"{nodos}<cac:PartyName><cbc:Name>Órgano CODICE</cbc:Name></cac:PartyName>"
        "</cac:Party></cacext:LocatedContractingParty>"
    )


_ORGANO_999 = _organo(("ID_PLATAFORMA", "999"))


# ── Adjudicaciones, lotes y CPV ──────────────────────────────────────────────


def test_el_lote_de_una_adjudicacion_en_la_segunda_forma_y_un_ganador_sin_nombre() -> None:
    """Un ``WinningParty`` sin nombre se salta sin perder a los que van detrás."""
    adjudicaciones = parse_adjudicaciones(
        entry(
            "<cac:TenderResult>"
            "<cac:WinningParty><cac:PartyName><cbc:Name/></cac:PartyName></cac:WinningParty>"
            "<cac:WinningParty><cac:PartyName><cbc:Name>Empresa B SL</cbc:Name></cac:PartyName>"
            "</cac:WinningParty>"
            "<cac:AwardedTenderedProject><cac:ProcurementProjectLot><cbc:ID>2</cbc:ID>"
            "</cac:ProcurementProjectLot></cac:AwardedTenderedProject>"
            "</cac:TenderResult>"
        ),
        "E-1",
    )

    assert [(a.nombre, a.lote_numero_raw) for a in adjudicaciones] == [("Empresa B SL", "2")]


def test_un_lote_sin_numero_no_se_lleva_por_delante_a_los_siguientes() -> None:
    lote = (
        "<cac:ProcurementProjectLot>{id}<cac:TenderingTerms><cac:AwardingTerms>"
        "<cac:AwardingCriteria><cbc:Description>Precio</cbc:Description>"
        "<cbc:WeightNumeric>100</cbc:WeightNumeric></cac:AwardingCriteria>"
        "</cac:AwardingTerms></cac:TenderingTerms></cac:ProcurementProjectLot>"
    )
    expediente = entry(lote.format(id="") + lote.format(id="<cbc:ID>2</cbc:ID>"))

    assert [x.numero for x in parse_lotes(expediente, "E-1")] == ["2"]
    assert [c.lote_numero for c in parse_condiciones(expediente).criterios] == ["2"]


def test_cpvs_del_proyecto_lee_por_defecto_el_proyecto_del_expediente() -> None:
    cpv = (
        "<cac:RequiredCommodityClassification><cbc:ItemClassificationCode>{}"
        "</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>"
    )
    proyecto = cpv.format("72000000") + cpv.format("48000000")

    assert cpvs_del_proyecto(
        entry(f"<cac:ProcurementProject>{proyecto}</cac:ProcurementProject>")
    ) == ["72000000", "48000000"]


# ── Modificaciones ───────────────────────────────────────────────────────────


def _modificacion(cuerpo: str) -> str:
    return f"<cac:ContractModification>{cuerpo}</cac:ContractModification>"


def test_una_modificacion_sin_numero_ni_unidad_toma_su_posicion_y_su_moneda() -> None:
    (modificacion,) = parse_modificaciones(
        entry(
            _modificacion(
                "<cbc:ContractModificationDurationMeasure>6"
                "</cbc:ContractModificationDurationMeasure>"
                "<cac:ContractModificationLegalMonetaryTotal>"
                '<cbc:TaxExclusiveAmount currencyID="EUR">1000</cbc:TaxExclusiveAmount>'
                "</cac:ContractModificationLegalMonetaryTotal>"
            )
        ),
        "E-1",
    )

    assert (modificacion.numero, modificacion.moneda) == ("#1", "EUR")
    assert (modificacion.plazo_modificacion, modificacion.plazo_unidad) == (6.0, None)


def test_las_modificaciones_numeradas_van_antes_que_las_de_numero_no_numerico() -> None:
    expediente = entry(_modificacion("<cbc:ID>B</cbc:ID>") + _modificacion("<cbc:ID>100</cbc:ID>"))

    assert [m.numero for m in parse_modificaciones(expediente, "E-1")] == ["100", "B"]


# ── Órgano y clave del expediente ────────────────────────────────────────────


def test_el_dir3_salta_los_identificadores_vacios() -> None:
    lic = parse_entry_unfiltered(entry(_organo(("DIR3", ""), ("DIR3", "E00003801")) + _FOLDER))

    assert lic is not None and lic.organo_dir3 == "E00003801"


def test_un_esquema_con_el_valor_vacio_no_tapa_el_siguiente() -> None:
    expediente = entry(_organo(("ID_PLATAFORMA", ""), ("NIF", "S2800000A")))

    assert organo_de_entry(expediente) == ("S2800000A", "NIF")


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
    assert organo_de_entry(entry(_organo(*ids)), esquemas=ESQUEMAS_ORGANO_AGREGADAS) == esperado


@pytest.mark.parametrize(
    ("cfs", "clave"),
    [(_ORGANO_999 + _FOLDER, "placsp:999:E-1"), (_ORGANO_999, None), (_FOLDER, None)],
)
def test_sin_expediente_o_sin_organo_no_hay_clave(cfs: str, clave: str | None) -> None:
    """Una clave sin órgano es la que pisa expedientes de otros órganos."""
    assert clave_de_entry(entry(cfs)) == clave


@pytest.mark.parametrize(
    ("cfs", "organo", "id_externo", "organo_ref"),
    [
        (_ORGANO_999 + _FOLDER, ("999", "ID_PLATAFORMA"), "placsp:999:E-1", "999"),
        (_FOLDER, None, "E-1", None),
    ],
)
def test_acotar_por_organo_pone_la_clave_placsp_y_sin_organo_no_toca_nada(
    cfs: str, organo: tuple[str, str] | None, id_externo: str, organo_ref: str | None
) -> None:
    expediente = entry(cfs)
    lic = parse_entry_unfiltered(expediente)
    assert lic is not None

    assert acotar_por_organo(lic, expediente) == organo
    assert (lic.id_externo, lic.organo_ref_fuente) == (id_externo, organo_ref)


# ── Criterios, garantías y solvencia mal formados ────────────────────────────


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


def _condiciones(terminos: str) -> CondicionesCodice:
    return parse_condiciones(entry(f"<cac:TenderingTerms>{terminos}</cac:TenderingTerms>"))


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

    assert [(c.descripcion, c.subtipo_codigo, c.padre_orden) for c in condiciones.criterios] == [
        ("Calidad técnica", "02", None),
        ("Metodología", None, 1),
    ]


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
    criterios = "".join(
        "<cac:AwardingCriteria><cbc:Description>Criterio</cbc:Description>"
        + (f"<cbc:WeightNumeric>{peso}</cbc:WeightNumeric>" if peso is not None else "")
        + "</cac:AwardingCriteria>"
        for peso in pesos
    )
    return f"<cac:AwardingTerms>{criterios}</cac:AwardingTerms>"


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
    assert [c.peso_pct for c in _condiciones(_criterios_raiz(*pesos)).criterios] == pct


_GARANTIA = (
    "<cac:RequiredFinancialGuarantee><cbc:GuaranteeTypeCode>2</cbc:GuaranteeTypeCode>"
    "</cac:RequiredFinancialGuarantee>"
)


def test_una_garantia_vacia_no_se_lleva_las_siguientes() -> None:
    condiciones = _condiciones("<cac:RequiredFinancialGuarantee/>" + _GARANTIA)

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


# ── CODICE manda, el summary respalda ────────────────────────────────────────

_CODICE_COMPLETO = (
    f"{_FOLDER}<cbcext:ContractFolderStatusCode>ADJ</cbcext:ContractFolderStatusCode>"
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


@LOS_DOS_PARSERS
def test_lo_que_publica_codice_manda_sobre_el_summary(parse: _Parser) -> None:
    lic = parse(entry(_CODICE_COMPLETO, summary=_SUMMARY))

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


@pytest.mark.parametrize(
    ("porcentaje", "texto", "esperado"),
    [
        ("40", "Ver la cláusula 12\n  del PCAP", "40 %. Ver la cláusula 12 del PCAP"),
        ("12.5", "", "12,5 %"),
        ("", "Se admite", "Se admite"),
        ("", "", None),
    ],
)
def test_lo_que_dice_de_subcontratar(porcentaje: str, texto: str, esperado: str | None) -> None:
    lic = parse_entry_unfiltered(
        entry(
            f"<cac:TenderingTerms><cac:AllowedSubcontractTerms><cbc:Rate>{porcentaje}</cbc:Rate>"
            f"<cbc:Description>{texto}</cbc:Description>"
            "</cac:AllowedSubcontractTerms></cac:TenderingTerms>"
        )
    )

    assert lic is not None and lic.subcontratacion == esperado


@LOS_DOS_PARSERS
def test_sin_codice_vale_el_summary(parse: _Parser) -> None:
    lic = parse(entry(None, summary=_SUMMARY))

    assert lic is not None
    assert (lic.id_externo, lic.titulo, lic.descripcion) == ("S-1", TITULO, _SUMMARY)
    assert (lic.organo_contratacion, lic.estado) == ("Órgano del summary", "PUB")
    assert (lic.importe, lic.moneda) == (9.99, "GBP")


@LOS_DOS_PARSERS
def test_sin_codice_ni_summary_el_id_es_el_del_atom_y_la_moneda_euros(parse: _Parser) -> None:
    lic = parse(entry(None))

    assert lic is not None
    assert (lic.id_externo, lic.moneda, lic.organo_contratacion) == (
        "https://example.com/atom-1",
        "EUR",
        None,
    )


def test_sin_titulo_en_ningun_sitio_el_negativo_lo_dice() -> None:
    lic = parse_entry_unfiltered(entry(None, titulo=None))

    assert lic is not None and lic.titulo == "(sin título)"


def test_cada_campo_critico_que_falta_se_cuenta() -> None:
    """``parser_field_null_total`` es la alarma de pérdida silenciosa de datos."""
    condiciones = ("criterios_adjudicacion", "garantias", "solvencia")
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
        *condiciones,
    )

    def cuentas() -> dict[str, float]:
        return {
            campo: REGISTRY.get_sample_value("parser_field_null_total", {"field": campo}) or 0.0
            for campo in campos
        }

    antes = cuentas()
    parse_entry(entry(_FOLDER, actualizado=None))
    vacia = cuentas()
    parse_entry(
        entry(
            f"{_FOLDER}<cac:TenderingTerms>{_criterios_raiz('100')}{_GARANTIA}"
            "<cac:TendererQualificationRequest><cac:FinancialEvaluationCriteria>"
            "<cbc:Description>Seguro</cbc:Description></cac:FinancialEvaluationCriteria>"
            "</cac:TendererQualificationRequest></cac:TenderingTerms>"
        )
    )
    con_condiciones = cuentas()

    assert {c: vacia[c] - antes[c] for c in campos} == dict.fromkeys(campos, 1.0)
    assert {c: con_condiciones[c] - vacia[c] for c in condiciones} == dict.fromkeys(
        condiciones, 0.0
    )


# ── El fichero entero ────────────────────────────────────────────────────────


def test_un_ampersand_sin_escapar_no_tira_el_fichero() -> None:
    feed = f'<feed xmlns="{ATOM}">{entry_xml(summary="Lote A & B")}</feed>'

    assert [lic.titulo for lic, _ in parse_feed(feed.encode())] == [TITULO]


def test_una_entidad_externa_no_se_resuelve(tmp_path: Path) -> None:
    """XXE: el feed lo escribe un tercero y no puede leer ficheros de la máquina."""
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("CONTENIDO-PRIVADO", encoding="utf-8")
    feed = (
        f'<?xml version="1.0"?>\n<!DOCTYPE feed [<!ENTITY xxe SYSTEM "file://{secreto}">]>\n'
        f'<feed xmlns="{ATOM}">{entry_xml(titulo=f"{TITULO} &xxe;")}</feed>'
    )

    # La entrada sale: sin esto, un feed descartado entero pasaría el test.
    (titulo,) = [lic.titulo for lic, _ in parse_feed(feed.encode())]

    assert "CONTENIDO-PRIVADO" not in titulo
