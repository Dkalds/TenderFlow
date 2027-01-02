"""Rankings y cifras de la ficha del Investigador, contra Postgres (spec 2026-12-30, §4)."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.investigador_ficha import cifras, contar, ranking
from shared.dto import AvisoInvestigador, Ficha
from tests.semilla_ficha import FIRMES, HOY, contrato, duplicado, empresa, organismo, sap

pytestmark = pytest.mark.usefixtures("tmp_db")

SIN_IVA = {"importe": 100_000.0, "importe_base_sin_iva": 100_000.0, "importe_tipo": "sin_iva"}


def _avisos(avisos: list[AvisoInvestigador]) -> dict[str, int]:
    return {a.tipo: a.n for a in avisos}


def _ranking(**campos: Any) -> list[tuple[str, int, float | None]]:
    filas, _, _ = ranking(Ficha.model_validate(campos), FIRMES, hoy=HOY)
    return [(f.nombre, f.contratos, f.importe) for f in filas]


def _cifras(**campos: Any) -> list[tuple[int | None, float | None, int]]:
    filas, _ = cifras(Ficha.model_validate(campos), FIRMES, hoy=HOY)
    return [(c.anio, c.valor, c.contratos) for c in filas]


def _avisos_de(**campos: Any) -> dict[str, int]:
    return _avisos(cifras(Ficha.model_validate(campos), FIRMES, hoy=HOY)[1])


def _ganado(nombre: str, importe: float | None, **resto: Any) -> dict[str, Any]:
    return {"nombre": nombre, "nif": f"N{nombre[0]}", "importe_adjudicado": importe, **resto}


def _base(importe: float) -> dict[str, Any]:
    return {"importe": importe, "importe_base_sin_iva": importe, "importe_tipo": "sin_iva"}


def test_el_presupuesto_solo_suma_la_base_declarada() -> None:
    contrato("base", **_base(100.0))
    contrato("no-lo-dice", importe=121.0)
    contrato("con-iva", importe=121.0, importe_tipo="con_iva")
    contrato("estimado", importe=300.0, valor_estimado=300.0, importe_tipo="sin_iva")
    contrato("sin-importe")
    assert _cifras(salida="suma_presupuesto") == [(None, 100.0, 1)]
    assert _avisos_de(salida="suma_presupuesto") == {"presupuesto_no_declarado": 3}
    assert _avisos_de(salida="recuento") == {}


def test_ranking_por_contratos_y_por_importe() -> None:
    contrato("a1", organo_contratacion="INTA", adjudicaciones=[_ganado("ACME", 10_000.0)])
    contrato("a2", organo_contratacion="INTA", adjudicaciones=[_ganado("ACME", 20_000.0)])
    contrato("b1", organo_contratacion="Renfe", adjudicaciones=[_ganado("BETA", 500_000.0)])
    contrato("abierto", organo_contratacion="INTA")
    assert _ranking(salida="ranking_empresas") == [("ACME", 2, 30_000.0), ("BETA", 1, 500_000.0)]
    assert [f[0] for f in _ranking(salida="ranking_empresas", medida="importe")] == ["BETA", "ACME"]
    assert _ranking(salida="ranking_organos") == [("INTA", 3, 30_000.0), ("Renfe", 1, 500_000.0)]
    assert _ranking(salida="ranking_empresas", empresas=["Beta"]) == [("BETA", 1, 500_000.0)]


def test_resumen_del_ranking() -> None:
    contrato("a1", adjudicaciones=[_ganado("ACME", 10_000.0)])
    contrato("ute", adjudicaciones=[_ganado("ACME", 20_000.0), _ganado("BETA", 500_000.0)])
    contrato("abierto")
    _, por_contratos, _ = ranking(Ficha(salida="ranking_empresas"), FIRMES, hoy=HOY)
    assert (por_contratos.contratos, por_contratos.con_nombre) == (3, 2)
    assert (por_contratos.nombres, por_contratos.participaciones) == (2, 3)
    assert por_contratos.primero_por_la_otra and por_contratos.primero_por_la_otra.nombre == "BETA"
    ficha = Ficha(salida="ranking_empresas", medida="importe")
    otra = ranking(ficha, FIRMES, hoy=HOY)[1].primero_por_la_otra
    assert otra and otra.nombre == "ACME"
    nadie = ranking(Ficha(salida="ranking_empresas", empresas=["Nadie"]), FIRMES, hoy=HOY)[1]
    assert (nadie.contratos, nadie.nombres, nadie.primero_por_la_otra) == (0, 0, None)


def test_sin_importes_publicados_ninguna_es_la_primera_por_importe() -> None:
    contrato("a1", adjudicaciones=[_ganado("ACME", None)])
    assert _ranking(salida="ranking_empresas") == [("ACME", 1, None)]
    assert ranking(Ficha(salida="ranking_empresas"), FIRMES, hoy=HOY)[1].primero_por_la_otra is None


def test_ranking_junta_los_nombres_de_una_empresa() -> None:
    contrato("e1", adjudicaciones=[_ganado("EVERIS SPAIN", 1.0)])
    contrato("e2", adjudicaciones=[_ganado("NTT DATA SPAIN SLU", 2.0)])
    empresa("NTT DATA SPAIN", "e1", "e2")
    assert _ranking(salida="ranking_empresas") == [("NTT DATA SPAIN", 2, 3.0)]


def test_ute_en_ranking_y_en_suma() -> None:
    contrato("ute", adjudicaciones=[_ganado("SOCIO", 80_000.0), _ganado("OTRO", 80_000.0)])
    contrato("solo", adjudicaciones=[_ganado("OTRO", 5_000.0)])
    assert _ranking(salida="ranking_empresas") == [("OTRO", 2, 85_000.0), ("SOCIO", 1, 80_000.0)]
    assert _ranking(salida="ranking_empresas", empresas=["Socio"]) == [("SOCIO", 1, 80_000.0)]
    assert _cifras(salida="suma_adjudicado") == [(None, 85_000.0, 2)]


def test_agr_y_confirmados_fuera_pendientes_dentro() -> None:
    for id_ in ("uno", "pendiente", "confirmado"):
        contrato(id_, adjudicaciones=[_ganado("ACME", 100.0)])
    contrato("agregado", estado="AGR", adjudicaciones=[_ganado("ACME", 100.0)])
    duplicado("pendiente", "uno", "pending")
    duplicado("confirmado", "uno", "confirmed")
    assert _cifras(salida="recuento") == [(None, 2.0, 2)]
    assert _ranking(salida="ranking_empresas") == [("ACME", 2, 200.0)]
    esperados = {"posibles_repetidos": 1, "avisos_agregados": 1}
    assert _avisos_de(salida="recuento") == esperados
    _, _, avisos = ranking(Ficha(salida="ranking_organos"), FIRMES, hoy=HOY)
    assert _avisos(avisos) == esperados


def test_posibles_no_suman() -> None:
    sap("seguro", **_base(1_000.0))
    sap("film", raw_keywords="sap", **_base(9_000.0))
    pregunta: dict[str, Any] = {"tecnologias": ["SAP"], "salida": "suma_presupuesto"}
    assert _cifras(**pregunta) == [(None, 1_000.0, 1)]
    assert _avisos_de(**pregunta) == {"tecnologia_posible": 1}


def test_baja_media_solo_confirmadas() -> None:
    contrato("b10", adjudicaciones=[_ganado("A", 90_000.0)], **SIN_IVA)
    contrato("b30", adjudicaciones=[_ganado("B", 70_000.0)], **SIN_IVA)
    contrato("dudosa", importe=100_000.0, adjudicaciones=[_ganado("C", 10_000.0)])
    contrato("sin", importe=1.0, importe_tipo="con_iva", adjudicaciones=[_ganado("D", 1.0)])
    contrato("abierto", **SIN_IVA)
    assert _cifras(salida="baja_media") == [(None, 20.0, 2)]
    assert _avisos_de(salida="baja_media") == {"baja_dudosa": 1, "baja_no_calculable": 1}
    assert _cifras(salida="baja_media", empresas=["B"]) == [(None, 30.0, 1)]


def _con_lotes(id_: str, *adjudicaciones: dict[str, Any]) -> None:
    contrato(
        id_,
        lotes=[{"numero": n} for n in sorted({a["lote"] for a in adjudicaciones})],
        adjudicaciones=list(adjudicaciones),
    )


def test_el_importe_medio_es_por_contrato_con_todos_sus_lotes() -> None:
    _con_lotes("dos", _ganado("A", 100.0, lote="1"), _ganado("B", 200.0, lote="2"))
    contrato("uno", adjudicaciones=[_ganado("A", 100.0)])
    contrato("ute", adjudicaciones=[_ganado("A", 500.0), _ganado("B", 500.0)])
    contrato("sin-importe", adjudicaciones=[_ganado("A", None)])
    assert _cifras(salida="media_adjudicado") == [(None, 300.0, 3)]
    assert _cifras(salida="media_adjudicado", empresas=["Nadie"]) == [(None, None, 0)]
    assert contar(Ficha(salida="media_adjudicado"), FIRMES, hoy=HOY, plazo_ms=5_000) == 3


def test_el_importe_medio_por_anio_no_parte_un_contrato() -> None:
    """Con lotes de dos años cuenta entero en el primero; su suma sí va por años."""
    _con_lotes(
        "dos",
        _ganado("A", 100.0, lote="1", fecha_adjudicacion="2025-07-01"),
        _ganado("B", 300.0, lote="2", fecha_adjudicacion="2026-07-01"),
    )
    assert _cifras(salida="media_adjudicado", por_anio=True) == [(2025, 400.0, 1)]
    por_anio = [(2025, 100.0, 1), (2026, 300.0, 1)]
    assert _cifras(salida="suma_adjudicado", por_anio=True) == por_anio


def test_las_ofertas_de_media_son_por_lote() -> None:
    _con_lotes(
        "dos",
        _ganado("A", 1.0, lote="1", n_ofertas_recibidas=2),
        _ganado("B", 1.0, lote="2", n_ofertas_recibidas=6),
    )
    # Los socios de una UTE traen cada uno las ofertas de su lote.
    contrato("ute", adjudicaciones=[_ganado(n, 1.0, n_ofertas_recibidas=1) for n in "AB"])
    contrato("cero", adjudicaciones=[_ganado("A", 1.0, n_ofertas_recibidas=0)])
    contrato("no-lo-dice", adjudicaciones=[_ganado("A", 1.0)])
    assert _cifras(salida="media_ofertas") == [(None, 3.0, 2)]


def test_con_baja_solo_cuentan_los_lotes_que_entran() -> None:
    lote = {"importe": 10_000.0, "importe_tipo": "sin_iva"}
    contrato(
        "lotes",
        lotes=[{"numero": str(n), **lote} for n in (1, 2, 3)],
        adjudicaciones=[
            _ganado("ACME", 5_000.0, lote=1),
            _ganado("ACME", 6_000.0, lote=2),
            _ganado("BETA", 9_900.0, lote=3),
        ],
        **SIN_IVA,
    )
    assert _ranking(salida="ranking_empresas", baja_min=30) == [("ACME", 1, 11_000.0)]
    assert _cifras(salida="suma_adjudicado", baja_min=30) == [(None, 11_000.0, 1)]
    assert _cifras(salida="baja_media", baja_min=30) == [(None, 45.0, 1)]


def test_por_anio() -> None:
    contrato(
        "a",
        fecha_publicacion="2024-12-01",
        **_base(10.0),
        adjudicaciones=[_ganado("A", 8.0, fecha_adjudicacion="2025-02-01")],
    )
    contrato("b", fecha_publicacion="2025-03-01", **_base(5.0))
    anual: dict[str, Any] = {"por_anio": True}
    assert _cifras(salida="recuento", **anual) == [(2024, 1.0, 1), (2025, 1.0, 1)]
    assert _cifras(salida="suma_presupuesto", **anual) == [(2024, 10.0, 1), (2025, 5.0, 1)]
    assert _cifras(salida="suma_adjudicado", **anual) == [(2025, 8.0, 1)]
    en_2025 = {"adjudicada_desde": "2025-01-01"}
    assert _cifras(salida="recuento", **anual, **en_2025) == [(2025, 1.0, 1)]


def test_por_anio_avisa_de_lo_que_no_tiene_fecha() -> None:
    contrato("con", adjudicaciones=[_ganado("A", 8.0)])
    contrato("sin", adjudicaciones=[_ganado("A", 3.0, fecha_adjudicacion=None)])
    assert _cifras(salida="suma_adjudicado", por_anio=True) == [(2026, 8.0, 1)]
    assert _avisos_de(salida="suma_adjudicado", por_anio=True) == {"sin_fecha": 1}
    assert _cifras(salida="suma_adjudicado") == [(None, 11.0, 2)]
    assert _avisos_de(salida="suma_adjudicado") == {}


def test_sin_clasificar_no_suman() -> None:
    organismo("INTA", "Defensa", sector="defensa")
    contrato("inta", organo_ref_fuente="INTA")
    contrato("suelto", organo_ref_fuente="NADIE")
    assert _cifras(salida="recuento", sector="defensa") == [(None, 1.0, 1)]
    esperados = {"organismos_sin_clasificar": 1}
    assert _avisos_de(salida="recuento", sector="defensa") == esperados
    contrato("gana", organo_ref_fuente="NADIE", adjudicaciones=[_ganado("A", 1.0)])
    assert _avisos_de(salida="baja_media", sector="defensa") == esperados


def test_sin_filas() -> None:
    contrato("uno")
    nada = {"empresas": ["Nadie"]}
    assert _cifras(salida="recuento", **nada) == [(None, 0.0, 0)]
    assert _cifras(salida="baja_media", **nada) == [(None, None, 0)]
    assert _cifras(salida="suma_adjudicado", **nada) == [(None, None, 0)]
    assert _cifras(salida="recuento", por_anio=True, **nada) == []
    assert _ranking(salida="ranking_empresas", **nada) == []
