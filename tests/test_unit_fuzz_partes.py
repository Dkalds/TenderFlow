"""``scripts/fuzz_api_contract.py --parte``: qué operaciones fuzzea cada máquina de CI."""

from __future__ import annotations

import argparse

import pytest

from scripts.fuzz_api_contract import leer_parte, operaciones_de_la_parte

LABELS = [
    "POST /api/v1/watchlist",
    "GET /api/v1/watchlist/{id}",
    "DELETE /api/v1/watchlist/{id}",
    "GET /api/v1/licitaciones",
    "GET /api/v1/licitaciones/{id}",
    "GET /api/v1/me",
    "GET /metrics",
]


@pytest.mark.parametrize("partes", [1, 2, 3, 9])
def test_las_partes_son_disjuntas_y_cubren_todas_las_operaciones(partes: int) -> None:
    grupos = [operaciones_de_la_parte(LABELS, i, partes) for i in range(1, partes + 1)]

    assert sum(len(grupo) for grupo in grupos) == len(LABELS)
    assert set().union(*grupos) == set(LABELS)


def test_un_recurso_va_entero_a_la_misma_parte() -> None:
    parte_1 = operaciones_de_la_parte(LABELS, 1, 2)

    assert set(LABELS[:3]) <= parte_1
    assert parte_1.isdisjoint(LABELS[3:5])


def test_leer_parte_acepta_i_de_n() -> None:
    assert leer_parte("2/2") == (2, 2)


@pytest.mark.parametrize("valor", ["", "2", "0/2", "3/2", "a/b", "1/2/3"])
def test_leer_parte_rechaza_lo_mal_formado(valor: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        leer_parte(valor)
