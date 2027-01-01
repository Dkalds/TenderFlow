"""Lo que se dibuja de una respuesta del Investigador, contra Postgres."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.repositories import investigador_ficha as repo
from db.repositories.investigador_ficha import cifras, contar, listado, ranking
from shared.dto import Ficha
from tests.semilla_ficha import FIRMES, HOY, duplicado, organismo, sap

pytestmark = pytest.mark.usefixtures("tmp_db")

SIN_IVA = {"importe_base_sin_iva": 100_000.0, "importe_tipo": "sin_iva"}


def _baja(pct: float) -> dict[str, Any]:
    return {"adjudicaciones": [{"importe_adjudicado": 100_000.0 - pct * 1_000}], **SIN_IVA}


def _reparto(**campos: Any) -> repo.Criba:
    return repo.reparto(Ficha.model_validate(campos), FIRMES, hoy=HOY)


def _corpus() -> None:
    organismo("DEF", sector="defensa")
    organismo("HOSP", sector="sanidad")
    sap("d10", organo_ref_fuente="DEF", **_baja(10))
    sap("d30", organo_ref_fuente="DEF", **_baja(30))
    sap("d-sin", organo_ref_fuente="DEF")
    sap("d-film", organo_ref_fuente="DEF", **_baja(40) | {"raw_keywords": "sap"})
    sap("s25", organo_ref_fuente="HOSP", **_baja(25))
    sap("suelto", organo_ref_fuente="NADIE", **_baja(50))


def test_cada_sector_con_los_que_cumplen() -> None:
    _corpus()
    criba = _reparto(tecnologias=["SAP"], sector="defensa", baja_min=20)
    assert {s.sector: (s.contratos, s.cumplen) for s in criba.sectores} == {
        "defensa": (3, 1),
        "sanidad": (1, 1),
        None: (1, 1),
    }


def test_un_punto_por_contrato_cumpla_o_no_la_baja() -> None:
    _corpus()
    criba = _reparto(tecnologias=["SAP"], sector="defensa", baja_min=20)
    assert [(p.id_externo, p.baja_pct, p.duda) for p in criba.puntos] == [
        ("d-sin", None, None),
        ("d10", 10.0, None),
        ("d30", 30.0, None),
        ("d-film", 40.0, "tecnologia_posible"),
    ]
    assert (criba.total_puntos, criba.cada) == (4, 1)
    assert criba.puntos[1].titulo == "Contrato d10"


def test_sin_baja_pedida_no_hay_puntos() -> None:
    _corpus()
    criba = _reparto(tecnologias=["SAP"], sector="defensa")
    assert (criba.puntos, criba.total_puntos, criba.cada) == ([], 0, 1)
    assert {s.sector: (s.contratos, s.cumplen) for s in criba.sectores} == {
        "defensa": (3, 3),
        "sanidad": (1, 1),
        None: (1, 1),
    }


def test_con_demasiados_cada_punto_vale_varios(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repo, "_MAX_PUNTOS", 2)
    monkeypatch.setattr(repo, "_MAX_CON_TITULO", 5)
    for n in range(8):
        sap(f"c{n}", **_baja(n + 1))
    sap("duda", **_baja(3) | {"raw_keywords": "sap"})
    criba = _reparto(tecnologias=["SAP"], baja_min=5)
    assert (criba.total_puntos, criba.cada) == (9, 5)
    assert [p.id_externo for p in criba.puntos] == ["c0", "duda", "c5"]
    assert all(p.titulo is None for p in criba.puntos)


@pytest.mark.parametrize(
    "campos",
    [
        {},
        {"tecnologias": ["SAP"]},
        {"tecnologias": ["SAP"], "sector": "defensa"},
        {"tecnologias": ["SAP"], "sector": "defensa", "baja_min": 20},
        {"baja_min": 20, "orden": "baja"},
        {"tecnologias": ["SAP"], "orden": "baja"},
    ],
)
def test_contar_da_el_total_de_la_respuesta(campos: dict[str, Any]) -> None:
    _corpus()
    _baja_dudosa()
    sap("repetido", **_baja(30))
    duplicado("repetido", "s25", "pending")
    ficha = Ficha.model_validate(campos)
    assert (
        contar(ficha, FIRMES, hoy=HOY)
        == listado(ficha, FIRMES, hoy=HOY, limite=50, desde=0).total
        > 0
    )
    for salida in ("recuento", "suma_presupuesto", "suma_adjudicado", "baja_media"):
        cifra = ficha.model_copy(update={"salida": salida})
        detras = cifras(cifra, FIRMES, hoy=HOY)[0][0].contratos
        assert (salida, contar(cifra, FIRMES, hoy=HOY)) == (salida, detras)
    primeros = ficha.model_copy(update={"salida": "ranking_empresas"})
    assert contar(primeros, FIRMES, hoy=HOY) == ranking(primeros, FIRMES, hoy=HOY)[1].contratos


def _baja_dudosa() -> None:
    """Dos ganadores del mismo lote: se compara su suma, y eso va entre los dudosos."""
    ganan = [{"nombre": n, "importe_adjudicado": 30_000.0 + i} for i, n in enumerate("AB")]
    sap("dos-ganan", organo_ref_fuente="DEF", adjudicaciones=ganan, **SIN_IVA)


def test_ordenar_por_baja_aparta_las_dudosas_tambien_en_el_dibujo() -> None:
    _corpus()
    _baja_dudosa()
    ficha = Ficha.model_validate({"tecnologias": ["SAP"], "sector": "defensa", "orden": "baja"})
    respuesta = listado(ficha, FIRMES, hoy=HOY, limite=50, desde=0)
    assert (respuesta.total, respuesta.total_dudosos) == (3, 2)
    [defensa] = [s for s in repo.reparto(ficha, FIRMES, hoy=HOY).sectores if s.sector == "defensa"]
    assert (defensa.contratos, defensa.cumplen) == (4, 3)


def test_contar_se_rinde_cuando_no_le_da_tiempo(monkeypatch: pytest.MonkeyPatch) -> None:
    sap("uno")
    recuento = Ficha(salida="recuento")
    monkeypatch.setattr(repo, "_CUENTA_SQL", "pg_sleep(0.4) IS NOT NULL")
    assert contar(recuento, FIRMES, hoy=HOY, plazo_ms=100) is None
    assert contar(recuento, FIRMES, hoy=HOY) == 1


def _vence(id_externo: str, dia: str, importe: float, **campos: Any) -> None:
    sap(id_externo, fecha_fin=dia, adjudicaciones=[{"importe_adjudicado": importe}], **campos)


def test_vencimientos_y_lo_que_hay_alrededor() -> None:
    _vence("muy-pronto", "2026-08-15", 1.0)
    _vence("pasado", "2026-11-15", 10.0)
    _vence("enero", "2027-01-10", 20.0)
    _vence("enero-2", "2027-01-20", 30.0)
    _vence("film", "2027-01-25", 99.0, raw_keywords="sap")
    _vence("otono", "2027-10-01", 40.0)
    _vence("lejos", "2028-06-01", 50.0)
    ficha = Ficha(tecnologias=["SAP"], vence_desde=HOY, vence_hasta=date(2027, 6, 30))
    criba = repo.vencimientos(ficha, FIRMES, hoy=HOY)
    assert [(m.mes, m.contratos, m.importe) for m in criba.meses] == [
        ("2026-11", 1, 10.0),
        ("2027-01", 2, 50.0),
        ("2027-10", 1, 40.0),
    ]
    assert [(p.id_externo, p.vence, p.importe, p.duda) for p in criba.puntos] == [
        ("film", "2027-01-25", 99.0, "tecnologia_posible"),
        ("otono", "2027-10-01", 40.0, None),
        ("enero-2", "2027-01-20", 30.0, None),
        ("enero", "2027-01-10", 20.0, None),
        ("pasado", "2026-11-15", 10.0, None),
    ]
    assert (criba.total_puntos, criba.importe_pedido) == (5, 50.0)


@pytest.mark.parametrize(
    "fechas",
    [
        {"vence_desde": HOY, "vence_hasta": date(2031, 1, 1)},
        {"vence_desde": HOY},
        {"vence_hasta": date(2027, 6, 30)},
    ],
)
def test_no_se_dice_cuanto_suma_lo_que_no_cabe_en_el_dibujo(fechas: dict[str, date]) -> None:
    _vence("hace-anios", "2024-03-01", 4.0)
    _vence("cerca", "2027-03-01", 1.0)
    _vence("a-tres", "2029-12-01", 2.0)
    criba = repo.vencimientos(Ficha(tecnologias=["SAP"], **fechas), FIRMES, hoy=HOY)
    assert [p.id_externo for p in criba.puntos] == ["cerca"]
    assert (criba.total_puntos, criba.importe_pedido) == (1, None)


def test_de_un_contrato_con_lotes_se_dibuja_el_que_vence_en_lo_que_se_pide() -> None:
    sap(
        "lotes",
        duracion_valor=12,
        duracion_unidad="MON",
        lotes=[{"numero": "1"}, {"numero": "2"}],
        adjudicaciones=[
            {"lote": "1", "fecha_adjudicacion": "2026-02-10", "importe_adjudicado": 5.0},
            {"lote": "2", "fecha_adjudicacion": "2026-09-10", "importe_adjudicado": 70.0},
        ],
    )
    ficha = Ficha(tecnologias=["SAP"], vence_desde=HOY, vence_hasta=date(2027, 6, 30))
    criba = repo.vencimientos(ficha, FIRMES, hoy=HOY)
    assert [(p.vence, p.importe) for p in criba.puntos] == [("2027-02-10", 5.0)]
    assert criba.importe_pedido == 5.0
    antes = ficha.model_copy(update={"vence_hasta": date(2027, 1, 31)})
    criba = repo.vencimientos(antes, FIRMES, hoy=HOY)
    assert [(p.vence, p.importe) for p in criba.puntos] == [("2027-09-10", 75.0)]
    assert criba.importe_pedido is None


def _dos_lotes(febrero: list[float], septiembre: list[float]) -> None:
    """Lo que ganan en un lote que vence en febrero de 2027 y en otro que vence en septiembre."""
    ganan = [("1", "2026-02-10", febrero), ("2", "2026-09-10", septiembre)]
    sap(
        "lotes",
        duracion_valor=12,
        duracion_unidad="MON",
        lotes=[{"numero": n, "importe": 100_000.0, "importe_tipo": "sin_iva"} for n in "12"],
        adjudicaciones=[
            {"lote": n, "fecha_adjudicacion": dia, "nombre": f"E{i}", "importe_adjudicado": x}
            for n, dia, importes in ganan
            for i, x in enumerate(importes)
        ],
        importe_base_sin_iva=200_000.0,
        importe_tipo="sin_iva",
    )


@pytest.mark.parametrize(
    ("febrero", "septiembre", "campos"),
    [
        # Baja un 5 % el que vence en lo que se pide, y un 30 % el otro.
        ([95_000.0], [70_000.0], {"baja_min": 20}),
        # La baja del que vence en lo que se pide no se puede comprobar; la del otro, sí.
        ([30_000.0, 30_001.0], [70_000.0], {"baja_min": 20}),
        ([30_000.0, 30_001.0], [70_000.0], {"orden": "baja"}),
        ([70_000.0], [95_000.0], {"baja_min": 20}),
    ],
)
def test_la_baja_se_mide_en_lo_que_vence_entre_las_fechas(
    febrero: list[float], septiembre: list[float], campos: dict[str, Any]
) -> None:
    _dos_lotes(febrero, septiembre)
    fechas = {"vence_desde": HOY, "vence_hasta": date(2027, 6, 30)}
    ficha = Ficha.model_validate({"tecnologias": ["SAP"], **fechas, **campos})
    lista = listado(ficha, FIRMES, hoy=HOY, limite=50, desde=0)
    criba = repo.vencimientos(ficha, FIRMES, hoy=HOY)
    seguros = [p.importe for p in criba.puntos if p.duda is None]
    assert (len(seguros), len(criba.puntos)) == (lista.total, lista.total + lista.total_dudosos)
    assert criba.importe_pedido == (seguros[0] if seguros else None)
    assert sum(m.contratos for m in criba.meses) == lista.total


def test_lo_que_suma_cada_contrato_y_la_suma_es_la_misma(monkeypatch: pytest.MonkeyPatch) -> None:
    # Entre los dos años: dos cada uno.
    monkeypatch.setattr(repo, "_MAX_BURBUJAS", 4)
    for n, dia in enumerate(("2025-02-01", "2025-03-01", "2025-04-01", "2026-02-01")):
        base = {"importe_base_sin_iva": 100.0 * (n + 1), "importe_tipo": "sin_iva"}
        sap(f"c{n}", fecha_publicacion=dia, **base)
    sap("sin-base", importe=900.0, fecha_publicacion="2026-02-01")
    ficha = Ficha(tecnologias=["SAP"], salida="suma_presupuesto", por_anio=True)
    criba = repo.sumandos(ficha, FIRMES, hoy=HOY)
    assert [(p.anio, p.id_externo, p.importe) for p in criba.puntos] == [
        (2025, "c2", 300.0),
        (2025, "c1", 200.0),
        (2026, "c3", 400.0),
    ]
    assert criba.total_puntos == 4
    monkeypatch.setattr(repo, "_MAX_BURBUJAS", 300)
    por_anio = {c.anio: c.valor for c in cifras(ficha, FIRMES, hoy=HOY)[0]}
    sumado: dict[int | None, float] = {}
    for p in repo.sumandos(ficha, FIRMES, hoy=HOY).puntos:
        sumado[p.anio] = sumado.get(p.anio, 0.0) + (p.importe or 0.0)
    assert sumado == por_anio == {2025: 600.0, 2026: 400.0}


def test_un_contrato_con_lotes_de_dos_anios_pone_lo_suyo_en_cada_uno() -> None:
    sap(
        "lotes",
        lotes=[{"numero": "1"}, {"numero": "2"}],
        adjudicaciones=[
            {"lote": "1", "fecha_adjudicacion": "2025-02-10", "importe_adjudicado": 5.0},
            {"lote": "2", "fecha_adjudicacion": "2026-09-10", "importe_adjudicado": 70.0},
        ],
    )
    ficha = Ficha(tecnologias=["SAP"], salida="suma_adjudicado", por_anio=True)
    criba = repo.sumandos(ficha, FIRMES, hoy=HOY)
    assert [(p.anio, p.importe) for p in criba.puntos] == [(2025, 5.0), (2026, 70.0)]
    anios = cifras(ficha, FIRMES, hoy=HOY)[0]
    assert criba.total_puntos == sum(c.contratos for c in anios) == 2


def test_sin_contratos_no_hay_dibujo() -> None:
    ficha = Ficha(tecnologias=["SAP"], baja_min=20)
    assert repo.reparto(ficha, FIRMES, hoy=HOY) == repo.Criba()
    assert repo.vencimientos(ficha, FIRMES, hoy=HOY) == repo.Criba()
    assert repo.sumandos(Ficha(salida="suma_adjudicado"), FIRMES, hoy=HOY) == repo.Criba()
