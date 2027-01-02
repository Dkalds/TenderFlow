"""``shared/geo.py``: de un código NUTS a su comunidad autónoma."""

from __future__ import annotations

import re

import pytest

from shared.geo import (
    NUTS3_TO_CCAA,
    NUTS_POR_PROVINCIA,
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

# Las provincias de cada NUTS2 que tiene varias, en el orden del último dígito de su
# NUTS3; en Baleares y Canarias, las islas. También aparte de la tabla del módulo.
_PROVINCIAS_POR_NUTS2 = {
    "ES11": "A Coruña, Lugo, Ourense, Pontevedra",
    "ES21": "Álava, Gipuzkoa, Bizkaia",
    "ES24": "Huesca, Teruel, Zaragoza",
    "ES41": "Ávila, Burgos, León, Palencia, Salamanca, Segovia, Soria, Valladolid, Zamora",
    "ES42": "Albacete, Ciudad Real, Cuenca, Guadalajara, Toledo",
    "ES43": "Badajoz, Cáceres",
    "ES51": "Barcelona, Girona, Lleida, Tarragona",
    "ES52": "Alicante, Castellón, Valencia",
    "ES53": "Ibiza y Formentera, Mallorca, Menorca",
    "ES61": "Almería, Cádiz, Córdoba, Granada, Huelva, Jaén, Málaga, Sevilla",
    "ES70": "El Hierro, Fuerteventura, Gran Canaria, La Gomera, La Palma, Lanzarote, Tenerife",
}
_PROVINCIA_POR_NUTS3 = {
    f"{nuts2}{digito}": nombre
    for nuts2, nombres in _PROVINCIAS_POR_NUTS2.items()
    # Canarias empieza en el 3: el 1 y el 2 fueron sus dos provincias, antes de ir por islas.
    for digito, nombre in enumerate(nombres.split(", "), start=3 if nuts2 == "ES70" else 1)
} | {
    f"{nuts2}0": ccaa
    for nuts2, ccaa in _CCAA_POR_NUTS2.items()
    if nuts2 not in _PROVINCIAS_POR_NUTS2
}

# Cómo se escriben las que llegan de varias maneras; las demás, solo con su nombre.
_GRAFIAS = {
    "A Coruña": ("A Coruña", "Coruña, A", "La Coruña", "Coruña"),
    "Ourense": ("Ourense", "Orense", "Ourense (Orense)"),
    "Álava": ("Álava", "Araba", "Araba/Álava", "Araba / Álava"),
    "Bizkaia": ("Bizkaia", "Vizcaya"),
    "Gipuzkoa": ("Gipuzkoa", "Guipúzcoa"),
    "Ciudad Real": ("Ciudad Real", "CiudadReal"),
    "Girona": ("Girona", "Gerona"),
    "Lleida": ("Lleida", "Lérida"),
    "Alicante": (
        "Alicante",
        "Alacant",
        "Alicante/Alacant",
        "Alicante / Alacant",
        "Alacant/Alicante",
        "Alicante (Alacant)",
    ),
    "Castellón": (
        "Castellón",
        "Castelló",
        "Castellón/Castelló",
        "Castelló/Castellón",
        "Castellón / Castellò",
    ),
    "Valencia": ("Valencia", "Valencia/València", "Valencia / València", "Valencia (València)"),
    "Mallorca": ("Mallorca", "Palma de Mallorca", "Palma"),
    "Ibiza y Formentera": ("Eivissa y Formentera", "Ibiza", "Eivissa", "Formentera"),
    "Tenerife": ("Tenerife", "Santa Cruz de Tenerife"),
    "Las Palmas": ("Las Palmas", "Las Palmas de Gran Canaria"),
    "Gran Canaria": ("Gran Canaria", "Telde- Gran Canaria"),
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


def test_cada_nuts3_es_su_provincia_y_no_otra_de_la_misma_comunidad() -> None:
    assert {code: provincia_de(code, None) for code in NUTS3_TO_CCAA} == _PROVINCIA_POR_NUTS3


def test_el_catalogo_trae_cada_provincia_en_su_comunidad() -> None:
    esperado = {
        nombre: _CCAA_POR_NUTS2[code[:4]]
        for code, nombre in _PROVINCIA_POR_NUTS3.items()
        # Las uniprovinciales no están, y «Valencia» se lee como la comunidad.
        if code[:4] in _PROVINCIAS_POR_NUTS2 and nombre != "Valencia"
    }
    # «Las Palmas» no tiene código propio: es la provincia de tres de las islas.
    esperado["Las Palmas"] = "Canarias"
    assert {nombre: p.ccaa for nombre, p in PROVINCIAS.items()} == esperado


def test_solo_cuenca_y_leon_son_tambien_otra_cosa() -> None:
    """«La cuenca del Ebro» y «Castilla y León»: en un anuncio no dicen que sea de allí."""
    assert {nombre for nombre, p in PROVINCIAS.items() if p.ambigua} == {"Cuenca", "León"}


@pytest.mark.parametrize("nombre", sorted(PROVINCIAS.keys() | _GRAFIAS.keys()))
def test_cada_grafia_publicada_lleva_a_su_provincia(nombre: str) -> None:
    for grafia in _GRAFIAS.get(nombre, (nombre,)):
        assert provincia_de(None, grafia.upper()) == nombre, grafia


def test_quien_filtra_por_las_palmas_recibe_sus_islas() -> None:
    """Las fuentes escriben la isla, y la provincia las contiene."""
    islas = {"gran canaria", "telde- gran canaria", "lanzarote", "fuerteventura"}
    assert set(PROVINCIAS["Las Palmas"].columna) == islas
    assert NUTS_POR_PROVINCIA["Las Palmas"] == ("ES704", "ES705", "ES708")


def test_los_codigos_de_una_provincia_son_los_que_llevan_a_ella() -> None:
    assert set(NUTS_POR_PROVINCIA) == {*_PROVINCIA_POR_NUTS3.values(), "Las Palmas"}
    assert NUTS_POR_PROVINCIA["Sevilla"] == ("ES618",)
    # Una comunidad de una sola provincia se publica también con los códigos más cortos.
    assert NUTS_POR_PROVINCIA["Madrid"] == ("ES3", "ES30", "ES300")
    assert NUTS_POR_PROVINCIA["Asturias"] == ("ES12", "ES120")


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
