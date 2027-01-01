"""``shared/geo.py``: de un código NUTS a su comunidad autónoma."""

from __future__ import annotations

import re

import pytest

from shared.geo import (
    NUTS3_TO_CCAA,
    PROVINCIAS,
    es_nuts_de_pais,
    es_nuts_supraprovincial,
    nuts_to_ccaa,
    provincia_de,
)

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


def test_cada_nuts3_tiene_su_provincia_con_el_nombre_del_catalogo() -> None:
    nombres = {code: provincia_de(code, None) for code in NUTS3_TO_CCAA}
    assert len(set(nombres.values())) == len(NUTS3_TO_CCAA)
    for code, nombre in nombres.items():
        ccaa = NUTS3_TO_CCAA[code]
        # Fuera del catálogo solo están las uniprovinciales y «Valencia», que allí nombra la comunidad.
        del_catalogo = PROVINCIAS[nombre].ccaa if nombre in PROVINCIAS else None
        assert del_catalogo == ccaa or nombre in {ccaa, "Valencia"}, code


@pytest.mark.parametrize(
    ("nuts", "publicada", "esperada"),
    [
        ("ES511", None, "Barcelona"),
        ("ES212", "Guipúzcoa", "Gipuzkoa"),
        ("ES213", "Vizcaya", "Bizkaia"),
        ("ES523", "Valencia/València", "Valencia"),
        ("ES30", "Comunidad de Madrid", "Madrid"),
        ("ES3", "COMUNIDAD DE MADRID", "Madrid"),
        (" es300 ", "Madrid", "Madrid"),
        # Abarcan varias provincias, o ninguna.
        ("ES51", None, None),
        ("ES70", "Canarias", None),
        ("ES7", "Canarias", None),
        ("ES", "España", None),
        ("ESZZZ", "Extra-Regio NUTS 3", None),
        ("ES511||ES513", None, None),
        # Los que no están en la tabla no dicen nada en contra de lo publicado.
        ("ES53", "Illes Balears", "Illes Balears"),
        ("ES702", "Santa Cruz de Tenerife", "Tenerife"),
        ("BE100", "Bruxelles", "Bruxelles"),
        (None, " Sevilla ", "Sevilla"),
        (None, "Coruña, A", "A Coruña"),
        (None, "Gran Canaria", "Gran Canaria"),
        ("", "", None),
        (None, None, None),
    ],
)
def test_provincia_de(nuts: str | None, publicada: str | None, esperada: str | None) -> None:
    assert provincia_de(nuts, publicada) == esperada
