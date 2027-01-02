"""Hasta cuándo pueden avisarte de una prórroga, con cláusulas de pliegos reales (CU-58)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services.preaviso_prorroga import (
    ClausulaProrroga,
    PreavisoProrroga,
    clausula_de_prorroga,
    hito_de_preaviso,
    preaviso_de,
)
from shared.tender_facts import EvidenceRef, FactItem

_HOY = date(2027, 1, 2)


def _hecho(texto: str, *, documento: int = 7) -> FactItem:
    cita = EvidenceRef(documento_id=documento, page_number=4, quote=texto)
    return FactItem(description=texto, confidence=0.9, evidence=[cita])


def _clausula(texto: str, descripcion: str | None = None) -> ClausulaProrroga | None:
    return clausula_de_prorroga([_hecho(texto)], descripcion, "EXP-1")


def _preaviso(clausula: ClausulaProrroga | None, **cambios: Any) -> PreavisoProrroga | None:
    datos: dict[str, Any] = {
        "fecha_inicio": "2025-07-01",
        "fecha_fin": "2027-06-30",
        "fecha_fin_origen": "manual",
        "prorrogas_aplicadas": 0,
        "ccaa": "Galicia",
        "hoy": _HOY,
        **cambios,
    }
    return preaviso_de(clausula, **datos)


@pytest.mark.parametrize(
    ("texto", "limite", "origen"),
    [
        ("Prórroga de 12 meses con un preaviso de 2 meses", date(2027, 4, 30), "ley"),
        ("Se prevén dos prórrogas de un año cada una", date(2027, 4, 30), "ley"),
        ("Prórroga de 12 meses, con un preaviso mínimo de 3 meses", date(2027, 3, 30), "pliego"),
        (
            "El contrato podrá prorrogarse un año. El preaviso se producirá al menos con 4 meses "
            "de antelación",
            date(2027, 2, 28),
            "pliego",
        ),
        # Lo que tiene que avisar la empresa para irse no es su preaviso.
        (
            "Prórroga de 12 meses. El contratista podrá renunciar con un preaviso de 4 meses",
            date(2027, 4, 30),
            "ley",
        ),
        (
            "Prórroga de 12 meses. El adjudicatario comunicará con 4 meses de antelación si no "
            "quiere continuar",
            date(2027, 4, 30),
            "ley",
        ),
        # Con cuánto tiempo se empieza a tramitar no es con cuánto se avisa.
        (
            "Prórroga de 12 meses, que se empezará a tramitar con 6 meses de antelación",
            date(2027, 4, 30),
            "ley",
        ),
        (
            "La prórroga se comunicará al contratista con una antelación mínima de tres meses",
            date(2027, 3, 30),
            "pliego",
        ),
        (
            "Prorrogable por 12 meses, avisando al contratista con al menos cuatro meses de "
            "antelación",
            date(2027, 2, 28),
            "pliego",
        ),
        (
            "Se notificará la prórroga con una anticipación no inferior a 3 meses",
            date(2027, 3, 30),
            "pliego",
        ),
        ("Plazo de preaviso de la prórroga: 3 meses", date(2027, 3, 30), "pliego"),
        ("Plazo de preaviso de la prórroga: 2 meses", date(2027, 4, 30), "ley"),
        (
            "El preaviso de la prórroga de 12 meses será de 3 meses",
            date(2027, 3, 30),
            "pliego",
        ),
        (
            "Prórroga de 12 meses. El preaviso a la empresa adjudicataria deberá ser de 4 meses",
            date(2027, 2, 28),
            "pliego",
        ),
        (
            "Preaviso de prórroga: cuatro meses. Prórroga de 12 meses",
            date(2027, 2, 28),
            "pliego",
        ),
        # Los 12 son lo que dura la prórroga.
        ("Preaviso de la prórroga de 12 meses: el de la ley", date(2027, 4, 30), "ley"),
    ],
)
def test_la_fecha_es_la_de_la_ley_o_la_del_pliego_si_pide_mas(
    texto: str, limite: date, origen: str
) -> None:
    preaviso = _preaviso(_clausula(texto))
    assert preaviso is not None
    assert (preaviso.fecha_limite, preaviso.origen) == (limite, origen)


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("Plazo de preaviso de la prórroga: 3 meses", None),
        ("Preaviso de prórroga: cuatro meses. Prórroga de 12 meses", 12),
        ("Preaviso de prórroga: 4 meses, prórroga: 12 meses", 12),
    ],
)
def test_el_preaviso_no_se_lee_como_lo_que_dura_la_prorroga(texto: str, meses: int | None) -> None:
    clausula = _clausula(texto)
    assert clausula is not None
    assert clausula.meses_prorroga == meses


def test_el_preaviso_vale_aunque_el_pliego_lo_diga_aparte_de_la_prorroga() -> None:
    hechos = [_hecho("Prórroga de 12 meses"), _hecho("Se avisará con 4 meses de antelación")]
    clausula = clausula_de_prorroga(hechos, None, "EXP-1")
    assert clausula is not None
    assert (clausula.texto, clausula.meses_preaviso) == ("Prórroga de 12 meses", 4)


@pytest.mark.parametrize(
    "texto",
    [
        "Sin posibilidad de prórroga",
        "El contrato podrá prorrogarse si así se indica en el apartado 7 del cuadro de "
        "características",
        "Prórroga de 12 meses previo acuerdo por ambas partes",
        "Duración de 24 meses",
    ],
    ids=["no-hay", "manda-a-otro-sitio", "de-mutuo-acuerdo", "sin-prorroga"],
)
def test_sin_prorroga_prevista_no_se_ensena_nada(texto: str) -> None:
    assert _clausula(texto) is None


def test_el_anuncio_sirve_si_el_pliego_no_dice_nada_y_desmiente_si_lo_niega() -> None:
    del_anuncio = clausula_de_prorroga([], "Una (1) prórroga de 12 meses de duración", "EXP-1")
    assert del_anuncio is not None
    assert (del_anuncio.meses_prorroga, del_anuncio.cita) == (12, None)
    assert _clausula("Prórroga de 12 meses", "Sin posibilidad de prórroga") is None


def test_lo_que_solo_esta_en_un_documento_retirado_no_cuenta() -> None:
    hechos = [_hecho("Prórroga de 12 meses", documento=7)]
    assert clausula_de_prorroga(hechos, None, "EXP-1", documentos_retirados=frozenset({7})) is None


def test_antes_y_despues_de_la_fecha_dice_cosas_distintas() -> None:
    clausula = _clausula("Prórroga de 12 meses")
    antes = _preaviso(clausula, hoy=date(2027, 4, 30))
    despues = _preaviso(clausula, hoy=date(2027, 5, 1))
    assert antes is not None and despues is not None
    # El último día todavía pueden avisar.
    assert (antes.pasado, despues.pasado) == (False, True)
    assert "Si para entonces no te han avisado, no te obliga" in antes.explicacion
    assert "acabó el 30/04/2027" in despues.explicacion
    # En la agenda solo mientras queda algo que esperar.
    hito = hito_de_preaviso(antes, "2027-06-30")
    assert hito is not None
    assert (hito.fecha, hito.tipo) == (date(2027, 4, 30), "preaviso_prorroga")
    assert hito_de_preaviso(despues, "2027-06-30") is None


@pytest.mark.parametrize(
    "cambios",
    [
        {"fecha_fin": None},
        {"fecha_fin": "2026-12-31"},
        {"fecha_inicio": "2027-05-15"},
        {"ccaa": "Navarra"},
    ],
    ids=["sin-fecha-de-fin", "ya-acabado", "de-menos-de-dos-meses", "ley-foral"],
)
def test_sin_lo_que_hace_falta_no_hay_fecha(cambios: dict[str, Any]) -> None:
    assert _preaviso(_clausula("Prórroga de 12 meses"), **cambios) is None


def test_avisa_de_lo_que_puede_cambiar_la_fecha() -> None:
    clausula = _clausula("Prórroga de 12 meses")
    calculado = _preaviso(clausula, fecha_fin_origen="duracion", prorrogas_aplicadas=1)
    firme = _preaviso(clausula)
    assert calculado is not None and firme is not None
    assert [s.split(":")[0] for s in calculado.salvedades[:2]] == [
        "Ya se ha prorrogado una vez",
        "El fin del contrato está calculado con su duración",
    ]
    # Los dos meses son el mínimo de la ley: si el pliego pide más, la fecha es anterior.
    assert len(firme.salvedades) == 3
    assert firme.salvedades[0] == calculado.salvedades[2]
    assert "salvo que el pliego pida más antelación" in firme.salvedades[0]
    del_pliego = _preaviso(_clausula("Prórroga de 12 meses, con un preaviso de 3 meses"))
    assert del_pliego is not None and len(del_pliego.salvedades) == 2


def test_la_agenda_dice_lo_que_puede_cambiar_esa_fecha_y_no_lo_demas() -> None:
    def explicacion(**cambios: Any) -> str:
        preaviso = _preaviso(_clausula("Prórroga de 12 meses"), **cambios)
        assert preaviso is not None
        hito = hito_de_preaviso(preaviso, "2027-06-30")
        assert hito is not None and hito.explicacion is not None
        return hito.explicacion

    firme, prorrogado = explicacion(), explicacion(prorrogas_aplicadas=1)
    assert "salvo que el pliego pida más antelación" in firme
    assert "queda otra" not in firme and "queda otra" in prorrogado
    # Lo general (pagos atrasados, continuidad) se lee en el contrato.
    assert "198.6" not in firme
