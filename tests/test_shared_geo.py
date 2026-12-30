"""``shared/geo.py``: de un código NUTS a su comunidad autónoma."""

from __future__ import annotations

import re

import pytest

from shared.geo import NUTS3_TO_CCAA, es_nuts_de_pais, es_nuts_supraprovincial, nuts_to_ccaa

# En España cada NUTS2 es una comunidad o ciudad autónoma (NUTS-2021). Escrito
# aparte de la tabla del módulo para que el test no la compare consigo misma.
_CCAA_POR_NUTS2 = {
    "ES11": "Galicia",
    "ES12": "Asturias",
    "ES13": "Cantabria",
    "ES21": "País Vasco",
    "ES22": "Navarra",
    "ES23": "La Rioja",
    "ES24": "Aragón",
    "ES30": "Madrid",
    "ES41": "Castilla y León",
    "ES42": "Castilla-La Mancha",
    "ES43": "Extremadura",
    "ES51": "Cataluña",
    "ES52": "Comunidad Valenciana",
    "ES53": "Baleares",
    "ES61": "Andalucía",
    "ES62": "Murcia",
    "ES63": "Ceuta",
    "ES64": "Melilla",
    "ES70": "Canarias",
}


def test_la_tabla_trae_los_59_nuts3_de_espana_cada_uno_en_su_ccaa():
    """Son las provincias, salvo Baleares y Canarias, que van por islas.

    Uno que falte deja sus licitaciones sin CCAA en los filtros que leen la tabla.
    """
    assert len(NUTS3_TO_CCAA) == 59
    for code, ccaa in NUTS3_TO_CCAA.items():
        assert re.fullmatch(r"ES\d{3}", code), code
        assert ccaa == nuts_to_ccaa(code) == _CCAA_POR_NUTS2[code[:4]], code


@pytest.mark.parametrize(("nuts2", "ccaa"), _CCAA_POR_NUTS2.items())
def test_nuts2_prefix_fallback(nuts2: str, ccaa: str):
    assert nuts_to_ccaa(nuts2) == ccaa


@pytest.mark.parametrize(
    ("nuts", "expected"),
    [
        ("es300", "Madrid"),
        ("  ES300  ", "Madrid"),
        ("ES701", "Canarias"),  # Las Palmas en NUTS-2010: resuelve por su NUTS2
        ("ES1", None),  # el Noroeste son tres comunidades: elegir una sería inventar
        ("ES999", None),  # NUTS2 inexistente
        ("XX999", None),
        ("", None),
        (None, None),
    ],
)
def test_parametrized_nuts_to_ccaa(nuts: str | None, expected: str | None):
    assert nuts_to_ccaa(nuts) == expected


@pytest.mark.parametrize(
    ("nuts", "esperado"),
    [
        # NUTS1: siempre agrupa varias provincias.
        ("ES7", True),
        ("ES3", True),
        (" es6 ", True),
        # NUTS2 con varias provincias.
        ("ES70", True),
        ("ES61", True),
        ("ES41", True),
        ("ES43", True),
        ("ES11", True),
        # NUTS2 uniprovinciales: el nombre que publica PLACSP es la provincia.
        ("ES30", False),
        ("ES12", False),
        ("ES62", False),
        ("ES63", False),
        ("ES53", False),  # tres NUTS3, pero son islas de una sola provincia
        # Ni NUTS3, ni país, ni otro país, ni código desconocido.
        ("ES300", False),
        ("ES", False),
        ("PT1", False),
        ("ES99", False),
        ("", False),
        (None, False),
    ],
)
def test_es_nuts_supraprovincial(nuts: str | None, esperado: bool) -> None:
    assert es_nuts_supraprovincial(nuts) is esperado


@pytest.mark.parametrize(
    ("nuts", "esperado"),
    [
        ("ES", True),
        (" pt ", True),
        ("ES3", False),
        ("ES300", False),
        ("12", False),
        ("", False),
        (None, False),
    ],
)
def test_es_nuts_de_pais_son_dos_letras(nuts: str | None, esperado: bool) -> None:
    assert es_nuts_de_pais(nuts) is esperado
