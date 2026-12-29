"""La aritmética del coste y el margen (CU-44), sin base de datos."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from db.repositories.pursuit_costs import LineaCosteRow, OfertaRow
from services import coste_oferta
from services.coste_oferta import LineaCosteIn, importes_de
from shared.tender_facts import EvidenceRef, RateCardFact, TeamRequirement


def _linea(
    categoria: str,
    cantidad: str | None = None,
    unitario: str | None = None,
    porcentaje: str | None = None,
) -> LineaCosteRow:
    return LineaCosteRow(
        categoria=categoria,
        concepto="x",
        cantidad=Decimal(cantidad) if cantidad else None,
        coste_unitario_eur=Decimal(unitario) if unitario else None,
        porcentaje=Decimal(porcentaje) if porcentaje else None,
    )


def _oferta(**cambios: object) -> OfertaRow:
    fila: dict[str, object] = {
        "version": 1,
        "licitacion_id": "EXP-1",
        "lote_numero": None,
        "lote_id": None,
        "offer_price_eur": None,
        "lote_importe": None,
        "lote_importe_tipo": None,
        "importe": 100_000.0,
        "importe_tipo": "sin_iva",
        "importe_base_sin_iva": 100_000.0,
    }
    fila.update(cambios)
    return OfertaRow(**fila)  # type: ignore[typeddict-item]  # dict de test con las claves de la fila


def test_el_porcentaje_va_sobre_las_directas_y_no_sobre_otros_indirectos():
    importes, directo, indirectos = importes_de(
        [
            _linea("indirectos", porcentaje="13"),
            _linea("personal", "100", "40"),
            _linea("licencias", "2", "500"),
            _linea("indirectos", "1", "300"),
        ]
    )
    assert importes == [Decimal("650.00"), Decimal("4000.00"), Decimal("1000.00"), Decimal("300")]
    assert directo == Decimal("5000.00")
    assert indirectos == Decimal("950.00")


def test_los_importes_son_decimales_exactos_y_redondean_por_linea():
    # En coma flotante 0.1 * 3 no es 0.3; y la suma de lo que se ve es el total.
    importes, directo, _ = importes_de(
        [_linea("personal", "0.1", "3"), _linea("otros", "0.33", "0.5")]
    )
    assert importes == [Decimal("0.30"), Decimal("0.17")]
    assert directo == Decimal("0.47")


def _coste(lineas: list[LineaCosteRow]) -> coste_oferta.CosteOferta:
    repo = SimpleNamespace(
        get_oferta=lambda *_: _oferta(offer_price_eur=Decimal("90000")),
        list_lines=lambda *_: lineas,
    )
    with (
        patch.object(coste_oferta, "_repo", repo),
        patch.object(coste_oferta, "_sugerencias", return_value=[]),
        patch("services.ml.pricing_scenarios.get_price_scenarios", return_value=None),
    ):
        return coste_oferta._coste(1, 1)


@pytest.mark.parametrize(
    "lineas",
    [
        [_linea("indirectos", porcentaje="13")],
        [_linea("personal", "100", "0")],
        # Unos indirectos fijos tampoco dicen lo que cuesta ejecutar el contrato.
        [_linea("indirectos", "1", "300")],
    ],
)
def test_sin_coste_directo_no_hay_resumen_ni_margen(lineas):
    coste = _coste(lineas)
    assert len(coste.lineas) == 1
    assert coste.resumen is None
    assert coste.margenes == []


@pytest.mark.parametrize(
    ("total", "baja"),
    [
        ("87140", 0.1286),
        # Al 12,86 % ya se pierden 4 €: la máxima sin perder es la de abajo.
        ("87144", 0.1285),
        # Un céntimo por encima del presupuesto ya no lo cubre ninguna baja.
        ("100000.01", -0.0001),
    ],
)
def test_la_baja_de_equilibrio_se_redondea_hacia_abajo(total, baja):
    resumen = _coste([_linea("personal", "1", total)]).resumen
    assert resumen is not None
    assert resumen.baja_equilibrio == baja


def test_el_margen_de_la_oferta_y_el_de_cada_baja():
    escenarios = SimpleNamespace(scenarios=[SimpleNamespace(name="central", discount=0.12)])
    with patch("services.ml.pricing_scenarios.get_price_scenarios", return_value=escenarios):
        margenes = coste_oferta._margenes(
            _oferta(offer_price_eur=Decimal("90000")), Decimal("100000"), Decimal("81000")
        )
    prevista, central, *simulador = margenes
    assert (prevista.origen, prevista.baja) == ("oferta_prevista", 0.1)
    assert (prevista.margen_eur, prevista.margen_pct) == (9000.0, 0.1)
    assert (central.origen, central.precio_eur, central.margen_eur) == ("central", 88000.0, 7000.0)
    assert [m.baja for m in simulador] == [0.05, 0.10, 0.15, 0.20, 0.25]
    # A partir del equilibrio se pierde dinero, y se dice con su signo.
    assert [m.margen_eur for m in simulador] == [14000.0, 9000.0, 4000.0, -1000.0, -6000.0]


def test_si_fallan_los_escenarios_del_mercado_quedan_los_del_simulador():
    with patch("services.ml.pricing_scenarios.get_price_scenarios", side_effect=RuntimeError):
        margenes = coste_oferta._margenes(_oferta(), Decimal("100000"), Decimal("1"))
    assert {m.origen for m in margenes} == {"simulador"}


@pytest.mark.parametrize(
    ("cambios", "base", "ambito"),
    [
        ({}, "sin_iva", "expediente"),
        ({"importe_tipo": "con_iva"}, "con_iva", "expediente"),
        (
            {"importe_tipo": "desconocido", "importe_base_sin_iva": None},
            "desconocido",
            "expediente",
        ),
        ({"importe_tipo": None, "importe_base_sin_iva": None}, "desconocido", "expediente"),
        (
            {"importe": None, "importe_tipo": None, "importe_base_sin_iva": None},
            "sin_dato",
            "expediente",
        ),
        (
            {"lote_numero": "2", "lote_importe": 40_000.0, "lote_importe_tipo": "sin_iva"},
            "sin_iva",
            "lote",
        ),
        (
            {"lote_numero": "2", "lote_importe": 48_400.0, "lote_importe_tipo": "con_iva"},
            "con_iva",
            "lote",
        ),
        ({"lote_numero": "2", "lote_importe": 40_000.0}, "desconocido", "lote"),
        # El lote sin importe no hereda el del expediente (ADR-014).
        ({"lote_numero": "2", "lote_id": 9}, "sin_dato", "lote"),
    ],
)
def test_solo_se_compara_un_presupuesto_sin_iva(cambios, base, ambito):
    comparable, visto = coste_oferta._presupuesto(_oferta(**cambios))
    assert (visto.base, visto.ambito) == (base, ambito)
    assert (comparable is not None) == (base == "sin_iva")


def test_sin_presupuesto_comparable_solo_sale_el_margen_de_la_oferta():
    margenes = coste_oferta._margenes(
        _oferta(offer_price_eur=Decimal("90000")), None, Decimal("81000")
    )
    assert [(m.origen, m.baja, m.margen_eur) for m in margenes] == [
        ("oferta_prevista", None, 9000.0)
    ]


def test_las_sugerencias_citan_y_no_convierten_la_tarifa_en_coste():
    cita = EvidenceRef(documento_id=7, page_number=12, quote="Consultor SAP: 65 €/h")
    comun = {"description": "x", "confidence": 0.9, "evidence": [cita]}
    facts = SimpleNamespace(
        rate_cards=[
            RateCardFact(role="Consultor SAP", max_rate_eur_hour=65, estimated_hours=800, **comun)
        ],
        team_requirements=[
            TeamRequirement(role="consultor sap", quantity=2, **comun),
            TeamRequirement(role="Jefe de proyecto", **comun),
            TeamRequirement(role=None, **comun),
        ],
    )
    with patch("services.rag.fact_sheet.get_fact_sheet", return_value=SimpleNamespace(facts=facts)):
        sap, jefe = coste_oferta._sugerencias("EXP-1")
    assert (sap.concepto, sap.horas, sap.personas) == ("Consultor SAP", 800.0, 2)
    assert sap.tarifa_maxima_eur_hora == 65.0
    assert "coste_unitario_eur" not in sap.model_dump()
    assert sap.evidencia[0].page_number == 12
    assert (jefe.concepto, jefe.horas) == ("Jefe de proyecto", None)


def test_sin_ficha_o_con_la_ficha_rota_no_hay_sugerencias():
    ruta = "services.rag.fact_sheet.get_fact_sheet"
    with patch(ruta, return_value=None):
        assert coste_oferta._sugerencias("EXP-1") == []
    with patch(ruta, side_effect=RuntimeError):
        assert coste_oferta._sugerencias("EXP-1") == []


@pytest.mark.parametrize(
    "datos",
    [
        {"categoria": "personal", "concepto": "x"},
        {"categoria": "personal", "concepto": "x", "cantidad": 1},
        {"categoria": "personal", "concepto": "x", "porcentaje": 10},
        {"categoria": "indirectos", "concepto": "x", "porcentaje": 10, "cantidad": 1},
        {"categoria": "otros", "concepto": "x", "cantidad": -1, "coste_unitario_eur": 1},
        {"categoria": "otros", "concepto": "  ", "cantidad": 1, "coste_unitario_eur": 1},
        {"categoria": "otros", "concepto": "x", "cantidad": 1, "coste_unitario_eur": 1.005},
    ],
)
def test_una_linea_ambigua_o_incompleta_no_entra(datos):
    with pytest.raises(ValidationError):
        LineaCosteIn.model_validate(datos)
