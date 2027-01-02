"""Cómo puntúa el examen del Investigador, y que sus 38 preguntas estén completas."""

from __future__ import annotations

import re
from datetime import date

import pytest

from scripts import evaluar_investigador as examen
from scripts.evaluar_investigador import puntuar_cifra, puntuar_listado, puntuar_ranking
from shared.dto import Ficha, RespuestaInvestigador


def _ids(desde: int, hasta: int) -> set[str]:
    return {str(i) for i in range(desde, hasta)}


@pytest.mark.parametrize(
    ("obtenidos", "debe", "admisible", "acierta"),
    [
        (_ids(0, 9), _ids(0, 10), _ids(0, 10), True),  # falta uno de diez
        (_ids(0, 8), _ids(0, 10), _ids(0, 10), False),
        (_ids(0, 10), _ids(0, 5), _ids(0, 9), True),  # sobra uno de diez
        (_ids(0, 10), _ids(0, 5), _ids(0, 8), False),
        (set(), _ids(0, 1), _ids(0, 1), False),
        (set(), set(), set(), True),
        (_ids(0, 1), set(), _ids(0, 1), True),
        (_ids(0, 20), set(), _ids(0, 19), False),  # sin nada que traer, no se perdona ninguno
    ],
)
def test_puntuar_listado(
    obtenidos: set[str], debe: set[str], admisible: set[str], acierta: bool
) -> None:
    assert puntuar_listado(obtenidos, debe, admisible) is acierta


def test_puntuar_cifra() -> None:
    assert puntuar_cifra(101, 100)
    assert puntuar_cifra(99, 100)
    assert not puntuar_cifra(101.1, 100)
    assert puntuar_cifra(0, 0)
    assert not puntuar_cifra(0.1, 0)


def test_puntuar_ranking() -> None:
    assert puntuar_ranking(list("abcdeXY"), list("abcdeZ"))
    assert not puntuar_ranking(list("bacde"), list("abcde"))
    assert not puntuar_ranking(list("abcd"), list("abcde"))
    assert puntuar_ranking(list("ab"), list("ab"))
    assert not puntuar_ranking([], [])


def test_las_38_preguntas_tienen_lo_de_su_tipo() -> None:
    preguntas, fragmentos = examen.cargar()
    assert [p["n"] for p in preguntas] == list(range(1, 39))
    campos = {
        "listado": {"debe", "admisible"},
        "ranking": {"referencia"},
        "cifra": {"referencia"},
        "sin_dato": set(),
    }
    for p in preguntas:
        assert set(p) == {"n", "pregunta", "anteriores", "tipo"} | campos[p["tipo"]], p["n"]
        for campo in campos[p["tipo"]]:
            sql = examen.expandir(p[campo], fragmentos, date(2026, 12, 30))
            assert not re.search(r"\{\w", sql), (p["n"], campo)
    assert [p["n"] for p in preguntas if p["tipo"] == "sin_dato"] == [23, 24]


def test_expandir() -> None:
    fragmentos = {"a": "x>='{hoy}'"}
    sql = examen.expandir("{a} AND y<'{hoy+3}' AND z>'{hoy-1}'", fragmentos, date(2026, 12, 30))
    assert sql == "x>='2026-12-30' AND y<'2027-01-02' AND z>'2026-12-29'"


def test_un_listado_no_contesta_a_lo_que_no_se_publica() -> None:
    sin_dato = {"n": 23, "tipo": "sin_dato"}
    listado = RespuestaInvestigador(salida="resultado", ficha=Ficha())
    assert examen.corregir(sin_dato, listado, set(), examen.Referencia()) is not None
    no_se_publica = RespuestaInvestigador(salida="sin_datos", motivo="No se publica")
    assert examen.corregir(sin_dato, no_se_publica, set(), examen.Referencia()) is None


def test_el_liston() -> None:
    assert examen.MIN_ACIERTOS / len(examen.cargar()[0]) >= 26 / 31
    bien = examen.Pasada(aciertos=32, sin_dato_fallados=0, segundos=[8.0])
    assert examen.aprueba([bien, bien, bien])
    for mal in (
        examen.Pasada(aciertos=31, sin_dato_fallados=0, segundos=[1.0]),
        examen.Pasada(aciertos=37, sin_dato_fallados=1, segundos=[1.0]),
        examen.Pasada(aciertos=38, sin_dato_fallados=0, segundos=[1.0, 9.0, 9.0]),
    ):
        assert not examen.aprueba([bien, mal, bien])
    assert not examen.aprueba([])
