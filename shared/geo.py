"""Utilidades geográficas compartidas: NUTS3 → Comunidad Autónoma.

Usado por ``scraper.codice_parser`` y ``dashboard.data_loader`` para
mapear códigos NUTS de licitaciones a su CCAA correspondiente.
"""

from __future__ import annotations

from typing import NamedTuple

from shared.texto import sin_tildes

# ── NUTS3 (provincia) → Comunidad Autónoma ─────────────────────────────
# Códigos NUTS-2021 a 5 caracteres (ES + 3) para España.
NUTS3_TO_CCAA: dict[str, str] = {}
_CCAA_BLOCKS = {
    "Galicia": ["ES111", "ES112", "ES113", "ES114"],
    "Asturias": ["ES120"],
    "Cantabria": ["ES130"],
    "País Vasco": ["ES211", "ES212", "ES213"],
    "Navarra": ["ES220"],
    "La Rioja": ["ES230"],
    "Aragón": ["ES241", "ES242", "ES243"],
    "Madrid": ["ES300"],
    "Castilla y León": [
        "ES411",
        "ES412",
        "ES413",
        "ES414",
        "ES415",
        "ES416",
        "ES417",
        "ES418",
        "ES419",
    ],
    "Castilla-La Mancha": ["ES421", "ES422", "ES423", "ES424", "ES425"],
    "Extremadura": ["ES431", "ES432"],
    "Cataluña": ["ES511", "ES512", "ES513", "ES514"],
    "Comunidad Valenciana": ["ES521", "ES522", "ES523"],
    "Baleares": ["ES531", "ES532", "ES533"],
    "Andalucía": ["ES611", "ES612", "ES613", "ES614", "ES615", "ES616", "ES617", "ES618"],
    "Murcia": ["ES620"],
    "Ceuta": ["ES630"],
    "Melilla": ["ES640"],
    "Canarias": ["ES703", "ES704", "ES705", "ES706", "ES707", "ES708", "ES709"],
}
for _ccaa, _codes in _CCAA_BLOCKS.items():
    for _c in _codes:
        NUTS3_TO_CCAA[_c] = _ccaa


class Provincia(NamedTuple):
    """Una provincia (o isla) y las formas en que se escribe."""

    ccaa: str
    #: Formas con que se nombra en una frase, plegadas (sin tildes, minúsculas).
    alias: tuple[str, ...]
    #: Valores plegados de ``licitaciones.provincia`` que la nombran, además de
    #: los alias: cada fuente escribe el nombre a su manera.
    columna: tuple[str, ...] = ()
    #: El nombre es también una palabra corriente («la cuenca del Ebro») o
    #: parte del de su comunidad («Castilla y León»): encontrarlo en el texto
    #: de un anuncio no dice que sea de allí.
    ambigua: bool = False


#: Provincias e islas de las comunidades que tienen más de una, por el nombre
#: que se enseña. Las uniprovinciales (Madrid, Murcia, Asturias…) no están: su
#: comunidad es su provincia. «Valencia» tampoco: nombra también la comunidad,
#: que es como se lee, y contiene la provincia. Una clave no se renombra ni se
#: quita sin migrar ``watchlist_rules.provincia``, que las guarda.
PROVINCIAS: dict[str, Provincia] = {
    "A Coruña": Provincia("Galicia", ("a coruna", "la coruna", "coruna"), ("coruna, a",)),
    "Lugo": Provincia("Galicia", ("lugo",)),
    "Ourense": Provincia("Galicia", ("ourense", "orense"), ("ourense (orense)",)),
    "Pontevedra": Provincia("Galicia", ("pontevedra",)),
    "Álava": Provincia("País Vasco", ("alava", "araba"), ("araba/alava", "araba / alava")),
    "Bizkaia": Provincia("País Vasco", ("bizkaia", "vizcaya")),
    "Gipuzkoa": Provincia("País Vasco", ("gipuzkoa", "guipuzcoa")),
    "Huesca": Provincia("Aragón", ("huesca",)),
    "Teruel": Provincia("Aragón", ("teruel",)),
    "Zaragoza": Provincia("Aragón", ("zaragoza",)),
    "Ávila": Provincia("Castilla y León", ("avila",)),
    "Burgos": Provincia("Castilla y León", ("burgos",)),
    "León": Provincia("Castilla y León", ("leon",), ambigua=True),
    "Palencia": Provincia("Castilla y León", ("palencia",)),
    "Salamanca": Provincia("Castilla y León", ("salamanca",)),
    "Segovia": Provincia("Castilla y León", ("segovia",)),
    "Soria": Provincia("Castilla y León", ("soria",)),
    "Valladolid": Provincia("Castilla y León", ("valladolid",)),
    "Zamora": Provincia("Castilla y León", ("zamora",)),
    "Albacete": Provincia("Castilla-La Mancha", ("albacete",)),
    "Ciudad Real": Provincia("Castilla-La Mancha", ("ciudad real",), ("ciudadreal",)),
    "Cuenca": Provincia("Castilla-La Mancha", ("cuenca",), ambigua=True),
    "Guadalajara": Provincia("Castilla-La Mancha", ("guadalajara",)),
    "Toledo": Provincia("Castilla-La Mancha", ("toledo",)),
    "Badajoz": Provincia("Extremadura", ("badajoz",)),
    "Cáceres": Provincia("Extremadura", ("caceres",)),
    "Barcelona": Provincia("Cataluña", ("barcelona",)),
    "Girona": Provincia("Cataluña", ("girona", "gerona")),
    "Lleida": Provincia("Cataluña", ("lleida", "lerida")),
    "Tarragona": Provincia("Cataluña", ("tarragona",)),
    "Alicante": Provincia(
        "Comunidad Valenciana",
        ("alicante", "alacant"),
        ("alicante/alacant", "alicante / alacant", "alacant/alicante", "alicante (alacant)"),
    ),
    "Castellón": Provincia(
        "Comunidad Valenciana",
        ("castellon", "castello"),
        ("castellon/castello", "castello/castellon", "castellon / castello"),
    ),
    "Mallorca": Provincia("Baleares", ("mallorca", "palma de mallorca", "palma")),
    "Menorca": Provincia("Baleares", ("menorca",)),
    "Ibiza y Formentera": Provincia(
        "Baleares", ("ibiza", "eivissa", "formentera"), ("eivissa y formentera",)
    ),
    "Almería": Provincia("Andalucía", ("almeria",)),
    "Cádiz": Provincia("Andalucía", ("cadiz",)),
    "Córdoba": Provincia("Andalucía", ("cordoba",)),
    "Granada": Provincia("Andalucía", ("granada",)),
    "Huelva": Provincia("Andalucía", ("huelva",)),
    "Jaén": Provincia("Andalucía", ("jaen",)),
    "Málaga": Provincia("Andalucía", ("malaga",)),
    "Sevilla": Provincia("Andalucía", ("sevilla",)),
    "Tenerife": Provincia("Canarias", ("tenerife", "santa cruz de tenerife")),
    # Las fuentes escriben la isla, no la provincia.
    "Las Palmas": Provincia(
        "Canarias",
        ("las palmas", "las palmas de gran canaria"),
        ("gran canaria", "telde- gran canaria", "lanzarote", "fuerteventura"),
    ),
    "Gran Canaria": Provincia("Canarias", ("gran canaria",), ("telde- gran canaria",)),
    "Lanzarote": Provincia("Canarias", ("lanzarote",)),
    "Fuerteventura": Provincia("Canarias", ("fuerteventura",)),
    "La Palma": Provincia("Canarias", ("la palma",)),
    "La Gomera": Provincia("Canarias", ("la gomera",)),
    "El Hierro": Provincia("Canarias", ("el hierro",)),
}


def es_nuts_de_pais(nuts: str | None) -> bool:
    """¿Es un código NUTS de nivel país (NUTS0: ``"ES"``, ``"PT"``…)?

    NUTS0 son las dos letras del país, sin dígitos. Un contrato localizado así
    no dice en qué provincia ni en qué CCAA se ejecuta: PLACSP lo publica con
    ``CountrySubentity`` «España», que no es una provincia.
    """
    if not nuts:
        return False
    n = nuts.strip()
    return len(n) == 2 and n.isalpha()


#: NUTS2 de una sola provincia cuyos NUTS3 son islas, no provincias.
_NUTS2_UNIPROVINCIAL_POR_ISLAS = frozenset({"ES53"})  # Illes Balears


def es_nuts_supraprovincial(nuts: str | None) -> bool:
    """¿Es un NUTS de España que abarca más de una provincia?

    NUTS1 (``"ES7"``, ``ES`` + 1 carácter) siempre; NUTS2 (``"ES70"``) cuando
    agrupa más de un NUTS3 de la tabla. Con uno de esos códigos PLACSP publica
    como ``CountrySubentity`` la región o la CCAA (``ES70`` → «Canarias»), que
    no es una provincia. Un NUTS2 uniprovincial (``ES30`` Madrid, ``ES53``
    Illes Balears) da ``False``: su nombre sí es la provincia.
    """
    if not nuts:
        return False
    n = nuts.strip().upper()
    if not n.startswith("ES"):
        return False
    if len(n) == 3:
        return True
    if len(n) != 4 or n in _NUTS2_UNIPROVINCIAL_POR_ISLAS:
        return False
    return sum(code.startswith(n) for code in NUTS3_TO_CCAA) > 1


def nuts_to_ccaa(nuts: str | None) -> str | None:
    """Convierte un código NUTS3 (o NUTS2) a su Comunidad Autónoma.

    Args:
        nuts: Código NUTS (p.ej. ``"ES300"`` → ``"Madrid"``). Admite NUTS2
              (``"ES30"``) resolviendo por prefijo. Insensible a mayúsculas.

    Returns:
        Nombre de la CCAA o ``None`` si no se reconoce el código.
    """
    if not nuts:
        return None
    n = nuts.strip().upper()
    if n in NUTS3_TO_CCAA:
        return NUTS3_TO_CCAA[n]
    if n.startswith("ES") and len(n) >= 4:
        # Fallback por prefijo NUTS2 (ES + 2 dígitos)
        prefix = n[:4]
        for code, ccaa in NUTS3_TO_CCAA.items():
            if code.startswith(prefix):
                return ccaa
    return None


#: La provincia (o isla) de cada NUTS3 de las comunidades que tienen varias, con el
#: nombre de ``PROVINCIAS``. «Valencia» no está allí, pero como provincia se llama así.
_PROVINCIA_POR_NUTS3: dict[str, str] = {
    "ES111": "A Coruña",
    "ES112": "Lugo",
    "ES113": "Ourense",
    "ES114": "Pontevedra",
    "ES211": "Álava",
    "ES212": "Gipuzkoa",
    "ES213": "Bizkaia",
    "ES241": "Huesca",
    "ES242": "Teruel",
    "ES243": "Zaragoza",
    "ES411": "Ávila",
    "ES412": "Burgos",
    "ES413": "León",
    "ES414": "Palencia",
    "ES415": "Salamanca",
    "ES416": "Segovia",
    "ES417": "Soria",
    "ES418": "Valladolid",
    "ES419": "Zamora",
    "ES421": "Albacete",
    "ES422": "Ciudad Real",
    "ES423": "Cuenca",
    "ES424": "Guadalajara",
    "ES425": "Toledo",
    "ES431": "Badajoz",
    "ES432": "Cáceres",
    "ES511": "Barcelona",
    "ES512": "Girona",
    "ES513": "Lleida",
    "ES514": "Tarragona",
    "ES521": "Alicante",
    "ES522": "Castellón",
    "ES523": "Valencia",
    "ES531": "Ibiza y Formentera",
    "ES532": "Mallorca",
    "ES533": "Menorca",
    "ES611": "Almería",
    "ES612": "Cádiz",
    "ES613": "Córdoba",
    "ES614": "Granada",
    "ES615": "Huelva",
    "ES616": "Jaén",
    "ES617": "Málaga",
    "ES618": "Sevilla",
    "ES703": "El Hierro",
    "ES704": "Fuerteventura",
    "ES705": "Gran Canaria",
    "ES706": "La Gomera",
    "ES707": "La Palma",
    "ES708": "Lanzarote",
    "ES709": "Tenerife",
}


def provincia_de(nuts: str | None, publicada: str | None) -> str | None:
    """La provincia de un contrato, con un solo nombre por provincia.

    Manda el código: media Cataluña lo trae sin el nombre, y el nombre llega escrito de
    varias maneras («Valencia/València», «Comunidad de Madrid»). Con uno que abarca
    varias provincias no se sabe cuál, y lo publicado es la región: ``None``. Sin
    código, o con uno que no está en la tabla (``ES701``, otro país), lo publicado.
    """
    codigo = (nuts or "").strip().upper()
    if codigo in _PROVINCIA_POR_NUTS3:
        return _PROVINCIA_POR_NUTS3[codigo]
    suyas = [c for c in NUTS3_TO_CCAA if codigo and c.startswith(codigo)]
    if len(suyas) == 1:
        return NUTS3_TO_CCAA[suyas[0]]
    # La «Z» es «Extra-Regio»: fuera de cualquier territorio.
    if es_nuts_de_pais(codigo) or es_nuts_supraprovincial(codigo) or codigo[2:3] == "Z":
        return None
    nombre = (publicada or "").strip()
    return _PROVINCIA_POR_FORMA.get(sin_tildes(nombre).lower(), nombre) or None


_PROVINCIA_POR_FORMA: dict[str, str] = {
    **{forma: nombre for nombre, p in PROVINCIAS.items() for forma in p.columna},
    # Detrás, porque mandan: «Gran Canaria» es la isla antes que una grafía de «Las Palmas».
    **{forma: nombre for nombre, p in PROVINCIAS.items() for forma in p.alias},
    **dict.fromkeys(
        ("valencia", "valencia/valencia", "valencia / valencia", "valencia (valencia)"), "Valencia"
    ),
}

#: El inverso de ``provincia_de``: los códigos con que se publica cada provincia.
NUTS_POR_PROVINCIA: dict[str, tuple[str, ...]] = {"Las Palmas": ("ES704", "ES705", "ES708")}
for _nuts in sorted({code[:largo] for code in NUTS3_TO_CCAA for largo in (3, 4, 5)}):
    if _nombre := provincia_de(_nuts, None):
        NUTS_POR_PROVINCIA[_nombre] = (*NUTS_POR_PROVINCIA.get(_nombre, ()), _nuts)
