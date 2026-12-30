"""Baja y tarifa de la ficha del Investigador, contra Postgres (spec 2026-12-30, §5.3 y §5.4)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from db.database import connect
from db.repositories.investigador_ficha import Listado, cercanos, listado
from shared.dto import ContratoEncontrado, Ficha
from tests.semilla_ficha import FIRMES, HOY, contrato, sap

pytestmark = pytest.mark.usefixtures("tmp_db")

SIN_IVA = {"importe": 100_000.0, "importe_base_sin_iva": 100_000.0, "importe_tipo": "sin_iva"}


def _listar(**campos: Any) -> Listado:
    ficha = Ficha.model_validate(campos)
    return listado(ficha, FIRMES, hoy=HOY, limite=50, desde=0)


def _bajas(contratos: list[ContratoEncontrado]) -> list[tuple[str, float | None, list[str]]]:
    return [
        (c.id_externo, None if c.baja_pct is None else round(c.baja_pct, 1), list(c.dudas))
        for c in contratos
    ]


def _avisos(r: Listado) -> dict[str, tuple[int, int | None]]:
    return {a.tipo: (a.n, a.de) for a in r.avisos}


def _pliego(licitacion_id: str, data_json: str | None, status: str = "extracted") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO tender_fact_sheets (licitacion_id, status, extraction_version, data_json, "
            "field_count, evidence_count, extracted_at, updated_at) "
            "VALUES (%s, %s, 'v1', %s, 1, 1, '2026-01-01', '2026-01-01')",
            (licitacion_id, status, data_json),
        )


def _tarifas(*pares: tuple[str, float | None], documento: int = 7, pagina: int = 9) -> str:
    return json.dumps(
        {
            "rate_cards": [
                {
                    "role": perfil,
                    "max_rate_eur_hour": eur,
                    "evidence": [{"documento_id": documento, "page_number": pagina, "quote": "x"}],
                }
                for perfil, eur in pares
            ]
        }
    )


def test_baja_confirmada() -> None:
    contrato("a", adjudicaciones=[{"importe_adjudicado": 70_000.0}], **SIN_IVA)
    contrato("poca", adjudicaciones=[{"importe_adjudicado": 95_000.0}], **SIN_IVA)
    r = _listar(baja_min=30)
    assert _bajas(r.contratos) == [("a", 30.0, [])]
    assert (r.contratos[0].baja_base, r.contratos[0].baja_adjudicado) == (100_000.0, 70_000.0)
    assert (r.total, r.total_dudosos, r.avisos) == (1, 0, [])
    assert _bajas(_listar(baja_max=10).contratos) == [("poca", 5.0, [])]


def test_baja_por_lote() -> None:
    lote = {"importe_tipo": "sin_iva"}
    contrato(
        "lotes",
        lotes=[
            {"numero": "1", "importe": 10_000.0, **lote},
            {"numero": "2", "importe": 90_000.0, **lote},
        ],
        adjudicaciones=[
            {"lote": 1, "nombre": "UNO SL", "importe_adjudicado": 5_000.0},
            {"lote": 2, "nombre": "DOS SL", "importe_adjudicado": 89_000.0},
        ],
        **SIN_IVA,
    )
    assert _bajas(_listar(baja_min=20).contratos) == [("lotes", 50.0, [])]
    # La baja que casa es la del lote que ganó esa empresa, no la del contrato.
    assert _listar(baja_min=20, empresas=["Dos"]).total == 0
    assert _listar(baja_min=20, empresas=["Uno"]).total == 1


def test_varias_empresas_con_el_mismo_importe_es_dudosa() -> None:
    """Puede ser una UTE, que cuenta una vez, o un acuerdo marco con varios ganadores."""
    contrato(
        "ute",
        adjudicaciones=[
            {"nombre": n, "nif": nif, "importe_adjudicado": 80_000.0}
            for n, nif in (("SOCIO A SL", "B1"), ("SOCIO B SL", "B2"))
        ],
        **SIN_IVA,
    )
    r = _listar(baja_min=-100)
    assert (r.total, _bajas(r.dudosos)) == (0, [("ute", 20.0, ["varias_adjudicaciones"])])
    assert r.dudosos[0].adjudicado == 80_000.0


def test_el_valor_estimado_no_es_un_presupuesto() -> None:
    contrato(
        "pscp",
        fuente="pscp",
        importe=300_000.0,
        valor_estimado=300_000.0,
        importe_tipo="sin_iva",
        adjudicaciones=[{"importe_adjudicado": 100_000.0}],
    )
    r = _listar(baja_min=20)
    assert (r.total, r.total_dudosos, _avisos(r)) == (0, 0, {"baja_no_calculable": (1, None)})


def test_varias_sin_lote_se_suman() -> None:
    contrato(
        "varias",
        adjudicaciones=[
            {"nombre": "A SL", "importe_adjudicado": 6_000.0},
            {"nombre": "B SL", "importe_adjudicado": 92_000.0},
        ],
        **SIN_IVA,
    )
    assert _listar(baja_min=20).dudosos == []
    r = _listar(baja_min=0)
    assert (r.total, _bajas(r.dudosos)) == (0, [("varias", 2.0, ["varias_adjudicaciones"])])


def test_iva_desconocido_es_dudosa() -> None:
    contrato("viejo", importe=100_000.0, adjudicaciones=[{"importe_adjudicado": 60_000.0}])
    r = _listar(baja_min=20)
    assert (r.total, r.total_dudosos) == (0, 1)
    assert _bajas(r.dudosos) == [("viejo", 40.0, ["iva_desconocido"])]
    # Si no se pregunta por la baja, el contrato no es dudoso y su baja no se enseña.
    assert _bajas(_listar().contratos) == [("viejo", None, [])]


def test_dos_dudas_a_la_vez() -> None:
    sap(
        "film",
        raw_keywords="sap",
        importe=100_000.0,
        adjudicaciones=[{"importe_adjudicado": 60_000.0}],
    )
    [dudoso] = _listar(tecnologias=["SAP"], baja_min=20).dudosos
    assert dudoso.dudas == ["tecnologia_posible", "iva_desconocido"]


def test_con_iva_ted_y_precio_unitario_no_tienen_baja() -> None:
    adjudicado = [{"importe_adjudicado": 60_000.0}]
    contrato("con-iva", importe=121_000.0, importe_tipo="con_iva", adjudicaciones=adjudicado)
    contrato("ted", fuente="ted", adjudicaciones=adjudicado, **SIN_IVA)
    contrato("tarifa", adjudicaciones=[{"importe_adjudicado": 45.0}], **SIN_IVA)
    contrato("sin-adjudicar", **SIN_IVA)
    contrato("agregado", estado="AGR", adjudicaciones=adjudicado, **SIN_IVA)
    r = _listar(baja_min=20)
    assert (r.total, r.total_dudosos, _avisos(r)) == (0, 0, {"baja_no_calculable": (3, None)})


def test_orden_por_baja() -> None:
    contrato("b10", adjudicaciones=[{"importe_adjudicado": 90_000.0}], **SIN_IVA)
    contrato("b50", adjudicaciones=[{"importe_adjudicado": 50_000.0}], **SIN_IVA)
    contrato("sin")
    r = _listar(orden="baja")
    assert _bajas(r.contratos) == [("b50", 50.0, []), ("b10", 10.0, []), ("sin", None, [])]


def test_tarifa_con_perfil_y_cita() -> None:
    contrato("t")
    _pliego("t", _tarifas(("Jefe/a de Proyecto", 62.5), ("Programador", 40.0), ("Becario", None)))
    contrato("barata")
    _pliego("barata", _tarifas(("Jefe de proyecto", 30.0)))
    contrato("sin-tarifa")
    _pliego("sin-tarifa", "{}")
    r = _listar(tarifa_min=50, perfiles=["jefe de proyecto"])
    assert [c.id_externo for c in r.contratos] == ["t"]
    tarifa = r.contratos[0].tarifa
    assert tarifa is not None
    assert tarifa.model_dump() == {
        "perfil": "Jefe/a de Proyecto",
        "eur_hora": 62.5,
        "documento_id": 7,
        "pagina": 9,
    }
    assert _avisos(r) == {"pliegos_leidos": (2, 3)}
    assert {c.id_externo for c in _listar(perfiles=["programador"]).contratos} == {"t"}


def test_un_perfil_no_pierde_sus_simbolos() -> None:
    contrato("mas")
    _pliego("mas", _tarifas(("Programador C++", 50.0)))
    contrato("sostenido")
    _pliego("sostenido", _tarifas(("Programador C#", 60.0)))
    assert [c.id_externo for c in _listar(perfiles=["programador C++"]).contratos] == ["mas"]


def test_un_perfil_en_plural() -> None:
    contrato("plural")
    _pliego("plural", _tarifas(("Jefa o jefe de proyectos", 55.0)))
    contrato("otro")
    _pliego("otro", _tarifas(("Jefatura de proyecto", 55.0)))
    assert [c.id_externo for c in _listar(perfiles=["jefe de proyecto"]).contratos] == ["plural"]


def test_data_json_no_json_no_rompe() -> None:
    contrato("roto")
    _pliego("roto", "{no es json")
    contrato("vacio")
    _pliego("vacio", None, status="failed")
    contrato("raro")
    _pliego("raro", '{"rate_cards": {"role": "x"}}')
    r = _listar(tarifa_min=1)
    assert (r.total, _avisos(r)) == (0, {"pliegos_leidos": (0, 2)})


def test_cercanos_ordena_por_distancia() -> None:
    for id_, adjudicado in (("b5", 95_000.0), ("b14", 86_000.0), ("bm3", 103_000.0)):
        contrato(id_, adjudicaciones=[{"importe_adjudicado": adjudicado}], **SIN_IVA)
    contrato("sin-baja")
    ficha = Ficha(baja_min=20, tarifa_min=None)
    assert _bajas(cercanos(ficha, FIRMES, hoy=HOY)) == [
        ("b14", 14.0, []),
        ("b5", 5.0, []),
        ("bm3", -3.0, []),
    ]


def test_cercanos_de_lo_demas() -> None:
    contrato("cien", adjudicaciones=[{"importe_adjudicado": 70_000.0}], **SIN_IVA)
    contrato("mil", importe=1_000.0)
    _pliego("mil", _tarifas(("Analista", 40.0), ("Consultor", 55.0)))

    def ids(**campos: Any) -> list[str]:
        cerca = cercanos(Ficha.model_validate(campos), FIRMES, hoy=HOY)
        return [c.id_externo for c in cerca]

    assert ids(presupuesto_min=200_000) == ["cien", "mil"]
    assert ids(adjudicado_min=80_000) == ["cien"]
    assert ids(tarifa_min=60) == ["mil"]
    assert ids(tecnologias=["SAP"], tarifa_min=60) == []
    assert ids() == []
    [cerca] = cercanos(Ficha(tarifa_min=60), FIRMES, hoy=HOY)
    assert cerca.tarifa is not None
    assert cerca.tarifa.eur_hora == 55.0
