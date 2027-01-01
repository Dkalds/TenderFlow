"""Mercado: qué cuenta en cada ámbito, qué se deja fuera y qué se calla por ser poco."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.database import connect
from db.kpi_precompute import compute_and_persist_snapshots
from services.analytics import mercado
from services.analytics.mercado import (
    MERCADO,
    AmbitoMercado,
    ComunidadMercado,
    MercadoResult,
    get_mercado,
    ventana,
)
from services.precalculo import filas_precalculadas
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

HOY = date(2026, 12, 31)


@pytest.fixture(autouse=True)
def _hoy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mercado, "hoy_peninsular", lambda: HOY)


def _lic(id_externo: str, tecnologia: str | None = "SAP", **campos: Any) -> None:
    """Una de Madrid, de marzo de 2026, ya cerrada y con presupuesto sin IVA."""
    base: dict[str, Any] = {
        "tecnologia": tecnologia,
        "fecha_publicacion": "2026-03-10",
        "fecha_limite": "2026-04-01",
        "estado": "ADJ",
        "ccaa": "Madrid",
        "cpv": "72000000",
        "importe_tipo": "sin_iva",
        "importe_base_sin_iva": 100_000.0,
        **campos,
    }
    base.setdefault("importe", base["importe_base_sin_iva"])
    sembrar_licitacion(id_externo, f"Contrato {id_externo}", **base)


def _duplica(copia: str, original: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, "
            "status, detectado_en) VALUES (%s, %s, 1.0, 'confirmed', '2026-03-10')",
            (copia, original),
        )


def _ambito(codigo: str, resultado: MercadoResult | None = None) -> AmbitoMercado:
    (a,) = [a for a in (resultado or get_mercado()).ambitos if a.codigo == codigo]
    return a


def _comunidad(codigo: str, ccaa: str) -> ComunidadMercado:
    (c,) = [c for c in _ambito(codigo).comunidades if c.ccaa == ccaa]
    return c


@pytest.mark.parametrize(
    ("hoy", "desde", "mitad", "hasta"),
    [
        ("2026-12-31", "2025-01-01", "2026-01-01", "2027-01-01"),
        ("2026-12-30", "2024-12-01", "2025-12-01", "2026-12-01"),
        ("2028-02-29", "2026-03-01", "2027-03-01", "2028-03-01"),
        ("2027-01-01", "2025-01-01", "2026-01-01", "2027-01-01"),
    ],
)
def test_se_comparan_doce_meses_enteros_con_los_doce_de_antes(
    hoy: str, desde: str, mitad: str, hasta: str
) -> None:
    esperada = tuple(date.fromisoformat(d) for d in (desde, mitad, hasta))
    assert ventana(date.fromisoformat(hoy)) == esperada


def test_cada_licitacion_cuenta_una_vez_en_cada_ambito_suyo(tmp_db: Any) -> None:
    _lic("ANTES", fecha_publicacion="2025-05-02")
    _lic("DOS", "SAP,CIBERSEGURIDAD", fecha_publicacion="2026-12-31T10:00:00+01:00")
    _lic("OTRA", "CIBERSEGURIDAD")
    _lic("SIN", None)
    _lic("VIEJA", fecha_publicacion="2024-12-31")
    _lic("AGREGADA", estado="AGR")
    _lic("ANUNCIO-PREVIO", estado="PRE")
    _lic("CONSULTA-PRELIMINAR", fuente="pscp", estado="CPM")

    res = get_mercado()

    cuentas = {a.codigo: (a.anterior, a.actual) for a in res.ambitos}
    assert cuentas == {"TODO": (1, 2), "SAP": (1, 1), "CIBERSEGURIDAD": (0, 2), "72000000": (1, 2)}
    assert res.ambitos[0].codigo == "TODO"
    assert res.con_fabricante == 1
    assert (res.desde, res.hasta) == (date(2026, 1, 1), HOY)
    por_mes = dict(zip(res.meses, _ambito("TODO", res).por_mes, strict=True))
    assert {mes: n for mes, n in por_mes.items() if n} == {
        "2025-05": 1,
        "2026-03": 1,
        "2026-12": 1,
    }


def test_solo_se_comparan_fuentes_que_cubren_los_dos_anos(tmp_db: Any) -> None:
    _lic("DE-TED", fuente="ted")
    _lic("DE-EUSKADI", fuente="placsp_agregadas", ccaa="País Vasco")
    _lic("CONSULTA", fuente="placsp_consultas")
    _lic("DEL-ESTADO", ccaa="País Vasco", fecha_publicacion="2025-02-01")
    # Cataluña publica también en las agregadas: su anuncio sigue contando aunque sea la copia.
    _lic("CATALANA", fuente="pscp", ccaa="Cataluña")
    _lic("CATALANA-AGREGADA", fuente="placsp_agregadas", ccaa="Cataluña")
    _duplica("CATALANA", "CATALANA-AGREGADA")
    # Repetida dentro de lo que se cuenta: una vez.
    _lic("REPETIDA", fuente="pscp", ccaa="Cataluña")
    _duplica("REPETIDA", "CATALANA")

    todo = _ambito("TODO")

    assert (todo.anterior, todo.actual) == (1, 1)
    vasco, catalana = _comunidad("TODO", "País Vasco"), _comunidad("TODO", "Cataluña")
    assert (vasco.actual, vasco.otras_plataformas, vasco.incompleta) == (0, 1, True)
    assert (catalana.actual, catalana.otras_plataformas, catalana.incompleta) == (1, 0, False)
    assert _comunidad("SAP", "País Vasco").incompleta
    # Son pocas: se nombran, también las que no cuentan.
    sap = _ambito("SAP")
    assert {r.id_externo: r.fuera_del_total for r in sap.recientes} == {
        "CATALANA": False,
        "DE-TED": True,
        "DE-EUSKADI": True,
    }
    assert sap.recientes_fuera == 2
    assert todo.recientes == []


def test_presupuestos_por_tramo_y_tipico_solo_si_hay_bastantes(tmp_db: Any) -> None:
    for i in range(19):
        _lic(f"P{i}", importe_base_sin_iva=10_000.0 * (i + 1))
    _lic("CON-IVA", importe=121_000.0, importe_tipo="con_iva", importe_base_sin_iva=None)
    # Cataluña, sin presupuesto, deja en el importe el valor estimado, con sus prórrogas.
    _lic("ESTIMADO", fuente="pscp", importe=300_000.0, importe_base_sin_iva=None)
    assert _ambito("SAP").presupuesto_tipico is None

    _lic("GRANDE", importe_base_sin_iva=6_000_000.0)

    sap = _ambito("SAP")
    assert (sap.presupuesto_tipico, sap.sin_importe) == (105_000.0, 2)
    assert [(t.desde, t.licitaciones) for t in sap.tramos] == [
        (None, 1),
        (15_000, 4),
        (60_000, 8),
        (140_000, 6),
        (500_000, 0),
        (1_000_000, 0),
        (5_000_000, 1),
    ]
    assert sap.tramos[-1].importe == 6_000_000.0


def test_ofertas_por_contrato_y_cuanto_baja_el_precio(tmp_db: Any) -> None:
    for i in range(39):
        _lic(f"O{i}", ccaa="Madrid" if i < 19 else "Murcia")
        # Las veinte primeras, con una oferta y sin bajar; las demás, con tres y un 20 %.
        ofertas, adjudicado = (1, 100_000.0) if i < 20 else (3, 80_000.0)
        insertar(
            "adjudicaciones",
            licitacion_id=f"O{i}",
            nombre="Alfa SA",
            importe_adjudicado=adjudicado,
            n_ofertas_recibidas=ofertas,
            fecha_adjudicacion="2026-06-01",
            fecha_extraccion="2026-06-01",
        )

    sap = _ambito("SAP")

    assert (sap.contratos, sap.una_oferta_pct, sap.baja_mediana) == (39, 51.3, 0.0)
    # Diecinueve contratos no dan para decir cuánto se baja, ni cuántos reciben una sola.
    assert [(o.desde, o.contratos, o.baja_mediana) for o in sap.ofertas] == [
        (1, 20, 0.0),
        (2, 0, None),
        (3, 19, None),
        (5, 0, None),
    ]
    assert _comunidad("SAP", "Madrid").una_oferta_pct is None
    assert _comunidad("SAP", "Murcia").una_oferta_pct == 5.0


def test_quien_compra_y_en_que_destaca_cada_comunidad(tmp_db: Any) -> None:
    for i in range(20):
        _lic(f"M{i}", "SAP", organo_contratacion="Canal de Isabel II")
        _lic(f"G{i}", "GIS", ccaa="Galicia", organo_contratacion="Augas de Galicia")
    _lic("M-GIS", "GIS", organo_contratacion="CANAL DE ISABEL II")
    _lic("SIN-CCAA", "GIS", ccaa=None, organo_contratacion="Renfe")

    todo = _ambito("TODO")
    madrid = _comunidad("TODO", "Madrid")

    assert [(o.organo, o.licitaciones) for o in todo.organos_principales] == [
        ("Canal de Isabel II", 21),
        ("Augas de Galicia", 20),
        ("Renfe", 1),
    ]
    assert (todo.organos, todo.sin_comunidad) == (3, 1)
    assert madrid.organo_principal is not None
    assert madrid.organo_principal.licitaciones == 21
    assert madrid.especialidad is not None
    assert (madrid.especialidad.codigo, madrid.especialidad.pct) == ("SAP", 95.2)
    assert madrid.especialidad.pct_media == 47.6


def test_con_menos_de_veinte_no_se_dice_en_que_destaca_una_comunidad(tmp_db: Any) -> None:
    for i in range(19):
        _lic(f"M{i}", "SAP")
        _lic(f"G{i}", "GIS", ccaa="Galicia")

    assert _comunidad("TODO", "Madrid").especialidad is None


def test_la_copia_de_un_anuncio_que_no_cuenta_si_cuenta(tmp_db: Any) -> None:
    _lic("PREVIO", estado="PRE")
    _lic("LICITACION")
    _duplica("LICITACION", "PREVIO")

    assert _ambito("SAP").actual == 1


def test_lo_que_esta_en_plazo_se_cuenta_al_pedirlo(tmp_db: Any) -> None:
    abierta = {"estado": "PUB", "fecha_publicacion": "2026-12-20"}
    _lic("PRONTO", fecha_limite="2099-01-10", **abierta)
    compute_and_persist_snapshots(filas_precalculadas([MERCADO]))
    guardado = MERCADO.leer()
    # Llega después, de una comunidad y una fuente que el año no cuenta.
    _lic("NUEVA", fuente="ted", ccaa="Navarra", fecha_limite="2099-03-01", **abierta)

    res = get_mercado()

    assert guardado is not None
    assert _ambito("SAP", guardado[1]).en_plazo == 0
    for codigo in ("TODO", "SAP", "72000000"):
        assert (_ambito(codigo, res).actual, _ambito(codigo, res).en_plazo) == (1, 2)
    assert _comunidad("SAP", "Navarra").en_plazo == 1
    assert _comunidad("SAP", "Madrid").en_plazo == 1


def test_una_comunidad_incompleta_lo_sigue_siendo_si_solo_tiene_en_plazo(tmp_db: Any) -> None:
    _lic("DE-EUSKADI", "GIS", fuente="placsp_agregadas", ccaa="País Vasco")
    _lic("DE-MADRID")
    abierta = {"estado": "PUB", "fecha_publicacion": "2026-12-20", "fecha_limite": "2099-01-10"}
    _lic("EN-PLAZO", fuente="ted", ccaa="País Vasco", **abierta)

    vasco = _comunidad("SAP", "País Vasco")

    assert (vasco.actual, vasco.en_plazo, vasco.incompleta) == (0, 1, True)


def test_cierran_pronto_las_de_menos_de_quince_dias(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    abierta = {"estado": "PUB", "fecha_publicacion": "2026-12-20"}
    _lic("PRONTO", fecha_limite="2099-01-10T14:00:00+01:00", **abierta)
    _lic("LUEGO", fecha_limite="2099-01-20", **abierta)
    monkeypatch.setattr(mercado, "hoy_peninsular", lambda: date(2099, 1, 5))

    res = get_mercado()

    assert res.cierre_pronto == date(2099, 1, 20)
    assert (_ambito("TODO", res).en_plazo, _ambito("TODO", res).cierran_pronto) == (2, 1)


def test_sin_licitaciones_queda_el_ambito_vacio(tmp_db: Any) -> None:
    (todo,) = get_mercado().ambitos

    assert (todo.codigo, todo.actual, sum(todo.por_mes)) == ("TODO", 0, 0)
