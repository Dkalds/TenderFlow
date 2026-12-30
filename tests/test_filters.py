"""Tests para scraper/filters.py — detección de keywords SAP."""

from __future__ import annotations

import pytest

from scraper.filters import matches_sap


@pytest.mark.parametrize(
    ("textos", "keywords"),
    [
        # Puede traer también la keyword con contexto («mantenimiento sap»).
        (["Contrato de mantenimiento SAP"], {"sap"}),
        (["Migración a S/4HANA en el Ministerio"], {"s/4hana"}),
        (["Desarrollo ABAP para módulo FI"], {"abap"}),
        (["Implantación Fiori en ayuntamiento"], {"fiori"}),
        (["Soporte SAP ABAP y Fiori"], {"sap", "abap", "fiori"}),
        (["sistema sap hana"], {"sap"}),
        ([None, "Proyecto SAP S/4HANA completo"], {"sap", "s/4hana"}),
    ],
)
def test_detecta_sap(textos, keywords):
    found, kws = matches_sap(*textos)
    assert found is True
    assert keywords <= set(kws)


@pytest.mark.parametrize(
    "textos",
    [
        ["El proyecto desapareció del portal"],
        ["saping is not a product"],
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
