"""Denominador declarado del embudo del Resumen (`construir_embudo`).

Los escalones se dividen entre su propia suma, no entre el corpus: con `AGR` en
el ~93 % de las filas, contra el total los cinco sumaban ~6,7 %.
"""

from __future__ import annotations

import pytest

from services.analytics.overview import ESCALONES_EMBUDO, FUERA_DEL_EMBUDO, construir_embudo

#: La forma del corpus real: un embudo pequeño (100) y un `AGR` enorme.
_CONTEOS = {
    "PUB": 30,
    "EV": 20,
    "RES": 10,
    "ADJ": 35,
    "ANUL": 5,
    "PRE": 2,
    "AGR": 1380,
    "EJEC": 3,
    "CPM": 0,
    "total": 1485,
}


def test_los_escalones_suman_cien_y_el_resto_se_declara_fuera_y_contra_el_total():
    pasos, denominador, fuera = construir_embudo(_CONTEOS)
    en_embudo = [p for p in pasos if p.en_embudo]
    pct = {p.estado: p.pct for p in pasos}

    assert [p.estado for p in en_embudo] == list(ESCALONES_EMBUDO)
    assert sum(p.pct for p in en_embudo) == pytest.approx(100.0)
    assert pct["ADJ"] == pytest.approx(35.0)
    # Sin "OTROS": el corpus está limpio.
    assert [p.estado for p in pasos if not p.en_embudo] == list(FUERA_DEL_EMBUDO)
    assert pct["AGR"] == pytest.approx(1380 / 1485 * 100)
    assert (denominador, fuera) == (100, 1385)


def test_ninguna_fila_desaparece():
    """OTROS recoge lo que no cae en ningún código y los tramos suman el total."""
    pasos, _, fuera = construir_embudo({**_CONTEOS, "total": 1490})
    (otros,) = [p for p in pasos if p.estado == "OTROS"]
    assert (otros.n, otros.en_embudo) == (5, False)
    assert sum(p.n for p in pasos) == 1490
    assert fuera == 1390


def test_ambito_vacio_no_divide_por_cero():
    pasos, denominador, fuera = construir_embudo({"total": 0})
    assert (denominador, fuera) == (0, 0)
    assert all(p.pct == 0.0 and p.n == 0 for p in pasos)


def test_ambito_sin_escalones_no_inventa_porcentajes():
    """Un ámbito todo `AGR` (p.ej. filtrado a Cataluña) deja el embudo a cero."""
    pasos, denominador, fuera = construir_embudo({"AGR": 50, "total": 50})
    assert (denominador, fuera) == (0, 50)
    assert all(p.pct == 0.0 for p in pasos if p.en_embudo)
    assert {p.estado: p.pct for p in pasos}["AGR"] == pytest.approx(100.0)
