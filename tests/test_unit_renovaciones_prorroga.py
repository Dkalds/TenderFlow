"""Lectura de la prórroga prevista desde la ficha del pliego (funciones puras)."""

from __future__ import annotations

import json

import pytest

from services.renovaciones_prorroga import (
    meses_de_prorroga,
    meses_de_prorroga_en_texto,
    sumar_meses,
)


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("Prórroga de 12 meses", 12),
        ("prorrogable por 2 años", 24),
        ("Podrá prorrogarse hasta un máximo de 24 meses adicionales", 24),
        ("Dos prórrogas anuales", 24),
        ("prórroga de un año", 12),
        ("Prórroga de 6 (seis) meses", 6),
        ("Prórroga de 12 meses, hasta un máximo de 36", 36),
        # Pedía 36. En los pliegos «en total» es contrato más prórrogas («12 meses
        # con hasta 3 prórrogas […], máximo 48 meses total»), no la prórroga.
        ("Prórroga de 12 meses, hasta un máximo de 36 meses en total", 12),
        ("No se contempla prórroga", None),
        ("", None),
        ("Prórroga de 500 años", None),
    ],
)
def test_lee_la_duracion_declarada(texto: str, meses: int | None) -> None:
    assert meses_de_prorroga_en_texto(texto) == meses


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("Duración de 4 años, con una prórroga de 1 año", 12),
        ("Prórroga de 1 año sobre una duración inicial de 4 años", 12),
        ("Una posible prórroga de 12 meses, duración máxima del contrato 36 meses.", 12),
        ("1 prórroga de 1 año; duración total máxima 4 años", 12),
        ("Para un periodo de tres años, más un año de prórroga", 12),
        ("Prórroga hasta 24 meses (máximo 48 meses total)", 24),
        ("Prorrogable por dos años más, hasta una duración máxima de 4 años", 24),
        ("prorrogable por un plazo máximo de treinta y seis (36) meses", 36),
        ("la duración máxima incluidas las prórrogas será de 5 años", None),
        ("Preaviso de 2 meses; máximo 5 años incluyendo prórrogas", None),
        ("sin posibilidad de prórroga", None),
        ("Contrato de 3 años sin posibilidad de prórroga", None),
        ("Contrato no susceptible de prórroga, duración máxima 8 meses", None),
    ],
)
def test_no_confunde_la_duracion_del_contrato_con_la_de_la_prorroga(
    texto: str, meses: int | None
) -> None:
    assert meses_de_prorroga_en_texto(texto) == meses


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("dos prórrogas de 12 meses", 24),
        ("prórrogas: 2 x 12 meses", 24),
        ("Lote 2: hasta tres (3) prórrogas sucesivas de doce meses cada una.", 36),
        ("hasta un máximo de dos prórrogas anuales", 24),
        ("Prórroga de 1 año, hasta un máximo de dos prórrogas", 24),
        ("prórrogas: sí, número de prórrogas 3, duración 12 meses cada una", 36),
        ("prorrogable por dos períodos sucesivos de un año cada uno", 24),
        ("prorrogable por periodos de 12 meses hasta un máximo de 24", 24),
        ("prorrogable anualmente hasta 2 años", 24),
        ("Dos prórrogas de un año cada una, hasta máximo 5 años (3+1+1)", 24),
        ("Posibilidad de dos prórrogas de 12 meses cada una (máximo 24 meses adicionales)", 24),
        ("dos (2) prórrogas de dos (2) años la primera y un (1) año la segunda", 36),
        ("Prórroga hasta dos años más (dos prórrogas anuales)", 24),
        ("Prórrogas: 2 anualidades", 24),
        ("Dos prórrogas de 1 año (2 años)", 24),
        ("Prórroga de 24 meses en dos periodos de 12 meses", 24),
        ("Prórroga por un total de 2 años", 24),
        ("Prórroga 3 anualidades", 36),
        ("2 prórrogas de 12 meses (24 meses)", 24),
        ("Prórroga por 2 años en 2 periodos de 1 año cada uno", 24),
        ("Se contemplan prórrogas por un total de 24 meses", 24),
    ],
)
def test_multiplica_por_el_numero_de_prorrogas(texto: str, meses: int) -> None:
    assert meses_de_prorroga_en_texto(texto) == meses


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("Prórroga obligatoria para el contratista con preaviso de 2 meses", None),
        ("Obligatoria la prórroga si se notifica con 2 meses de antelación", None),
        ("Una prórroga de 12 meses, preaviso de 2 meses; precio ofertado se mantiene", 12),
        # Art. 29.4 LCSP: solo cabe con la relicitación ya publicada.
        ("Prórroga forzosa hasta 9 meses si no se formaliza nuevo contrato", None),
        ("Prórroga de 24 meses; prórroga excepcional hasta 9 meses por interés público", 24),
        ("Prórroga de 9 meses, obligatoria para el empresario", 9),
    ],
)
def test_ni_el_preaviso_ni_la_continuidad_son_prorroga(texto: str, meses: int | None) -> None:
    assert meses_de_prorroga_en_texto(texto) == meses


@pytest.mark.parametrize(
    "texto",
    [
        # ¿Los 4 años cuentan el inicial?
        "Duración de 1 año, prorrogable hasta un máximo de 4 años",
        # Cuánto dura cada una, pero no cuántas caben.
        "Una o varias prórrogas de 12 meses cada una",
        "prorrogable por periodos de 12 meses",
        "Posibles prórrogas: 1 + 1 años",
        "Dos prórrogas de 12 meses o de 6 meses",
        "Prórroga de treinta y nueve meses",
    ],
)
def test_lo_ambiguo_no_se_inventa(texto: str) -> None:
    assert meses_de_prorroga_en_texto(texto) is None


def test_un_importe_maximo_no_es_un_tope_de_meses() -> None:
    texto = "Eventual prórroga de un año con importe máximo de 20.000 euros"
    assert meses_de_prorroga_en_texto(texto) == 12


def test_meses_de_prorroga_lee_extensions_de_la_ficha() -> None:
    ficha = {
        "extensions": [
            {"description": "Prórroga de 12 meses", "confidence": 0.9},
            {"description": "Segunda prórroga de otros 12 meses", "confidence": 0.7},
        ]
    }
    assert meses_de_prorroga(ficha) == 12
    assert meses_de_prorroga(json.dumps(ficha)) == 12


def test_meses_de_prorroga_tolera_fichas_sin_clausula_o_corruptas() -> None:
    assert meses_de_prorroga(None) is None
    assert meses_de_prorroga({}) is None
    assert meses_de_prorroga({"extensions": []}) is None
    assert meses_de_prorroga("{no es json") is None
    assert meses_de_prorroga("[]") is None
    assert meses_de_prorroga({"extensions": [{"description": None}, "texto suelto"]}) is None


def test_sumar_meses_recorta_al_ultimo_dia_del_mes() -> None:
    assert sumar_meses("2026-01-31", 1) == "2026-02-28"
    assert sumar_meses("2026-11-30", 3) == "2027-02-28"
    assert sumar_meses("2026-06-15T00:00:00", 12) == "2027-06-15"
    assert sumar_meses(None, 12) is None
    assert sumar_meses("2026-06-15", None) is None
    assert sumar_meses("no-fecha", 1) is None
