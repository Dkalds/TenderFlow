"""Tests para scraper/filters.py — detección de keywords SAP."""

from __future__ import annotations

import pytest

from scraper.filters import matches_sap


@pytest.mark.parametrize(
    ("textos", "partes"),
    [
        # El regex puede capturar la keyword con contexto («mantenimiento sap»):
        # se busca la parte, no la keyword entera.
        (["Contrato de mantenimiento SAP"], ["sap"]),
        (["Migración a S/4HANA en el Ministerio"], []),
        (["Desarrollo ABAP para módulo FI"], ["abap"]),
        (["Implantación Fiori en ayuntamiento"], []),
        (["Soporte SAP ABAP y Fiori"], ["sap", "abap", "fiori"]),
        (["sistema sap hana"], []),
        (["saping is not a SAP product"], []),
        ([None, "Proyecto SAP S/4HANA completo"], []),
    ],
)
def test_detecta_sap(textos, partes):
    found, kws = matches_sap(*textos)
    assert found is True
    assert [p for p in partes if not any(p in k for k in kws)] == []


@pytest.mark.parametrize(
    "textos",
    [
        ["El proyecto desapareció del portal"],
        ["Mantenimiento de instalaciones eléctricas"],
        [""],
        [None],
        [None, None, None],
    ],
)
def test_sin_sap_no_hay_keywords(textos):
    assert matches_sap(*textos) == (False, [])


def test_las_keywords_van_en_minusculas_y_sin_duplicados():
    _, kws = matches_sap("SAP y desarrollo ABAP, sap SAP")
    assert "abap" in kws
    assert kws.count("sap") == 1
    assert all(k == k.lower() for k in kws)
