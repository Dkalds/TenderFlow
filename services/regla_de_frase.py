"""De una frase a una regla de seguimiento: «SAP en Cataluña de más de 100K».

Lee la frase el intérprete del Investigador (``services.investigador.consulta``),
el mismo que decide qué trae una búsqueda. Lo que añade una regla es la
tecnología: si la frase nombra una del catálogo se vigila la etiqueta, que casa
con más anuncios que la palabra, y sale del texto.

Función pura, sin modelo y sin red.
"""

from __future__ import annotations

import itertools
import re
from datetime import date

from pydantic import BaseModel

from config.keywords import TECH_CATEGORIAS, TECH_LABEL_TIPO
from db.terminos_busqueda import plegar, terminos_de
from services.investigador.consulta import interpretar
from services.watchlist_rules import WatchlistRule
from shared.geo import PROVINCIAS
from shared.procedimientos import NEGOCIADO_SIN_PUBLICIDAD


class ReglaDeFrase(BaseModel):
    """Lo que se entendió, y lo que la frase decía y una regla no sabe guardar."""

    #: ``None`` si no quedó ningún criterio: una regla así avisaría de todo.
    regla: WatchlistRule | None
    sin_guardar: list[str]


#: Con qué palabras se nombra cada tecnología, plegadas.
_NOMBRES: dict[str, tuple[str, ...]] = {
    codigo: (codigo.lower(),)
    if TECH_LABEL_TIPO[codigo] == "fabricante"
    else tuple(plegar(t) for t in terminos_de(nombre.split("(")[0]).palabras)
    for codigo, nombre in TECH_CATEGORIAS.items()
}


#: Nombres de más de una palabra: «salvo Castilla y León» no descarta solo Castilla.
_COMPUESTOS = sorted(
    {r"\s+(?:de\s+)?".join(n) for n in _NOMBRES.values() if len(n) > 1}
    | {plegar(n) for p, d in PROVINCIAS.items() for n in (p, d.ccaa) if " " in n},
    key=len,
    reverse=True,
)
_UNO = rf"(?:(?:el|la|los|las|de|del|en)\s+)*(?:{'|'.join(_COMPUESTOS)}|[^\s,;.]+)"
#: Lo que la frase descarta: «sin Oracle ni Salesforce», «excepto Madrid».
_EXCLUSION_RE = re.compile(
    r"(?<![a-z0-9])(?:sin(?!\s+(?:adjudicar|publicidad)\b)|excepto|salvo)\s+"
    rf"{_UNO}(?:\s+ni\s+{_UNO})*"
)
#: «Poca competencia» dicho sin cifra: una o dos ofertas esperadas.
POCAS_OFERTAS = 2
_NUMEROS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5}
_OFERTAS = r"(?:ofertas?|ofertantes?|licitador(?:es)?|competidor(?:es)?)"
#: «Con poca competencia», «una sola oferta», «menos de 3 licitadores».
_COMPETENCIA_RE = re.compile(
    r"\b(?:(?:con|de)\s+)?(?:"
    rf"(?P<pocas>(?:muy\s+)?poc[oa]s?\s+(?:competencia|{_OFERTAS}))"
    rf"|(?P<una>sin\s+competencia|una?\s+(?:sol[oa]|[uú]nic[oa])\s+{_OFERTAS})"
    r"|(?:como\s+mucho|m[aá]ximo(?:\s+de)?|hasta|una?\s+o|(?P<menos>menos\s+de))\s+"
    rf"(?P<n>20|1?\d|{'|'.join(_NUMEROS)})\s+{_OFERTAS}"
    r")(?:\s+esperad[oa]s?)?\b",
    re.IGNORECASE,
)
#: Lo que la niega, justo delante: «salvo las de poca competencia», «no quiero ver nada con …».
#: Las mismas palabras que ``NO`` y ``ENTRE_MEDIAS`` de ``en-plazo/frase-fechas.ts``, más los
#: verbos de una oferta. «O menos» y «al menos» ponen un tope, no niegan.
_NIEGA_RE = re.compile(
    r"\b(?:sin|(?<!\bo\s)(?<!\b(?:al|lo)\s)menos|excepto|exceptuando|salvo|fuera"
    r"|quita(?:r|ndo)?|exclu(?:ye|yendo|ir)|tampoco|ni|no|nada)"
    r"(?:\s+(?:de|en|del|al?|l[ao]s?|el|una?s?|unos|con|por|para|ni|tampoco|nada|que|se|me"
    r"|tambi[eé]n|quiero|busco|ver|contar|interesan?|inclu(?:ir|y[ae][ns]?)|sean?|son|est[aáeé]n?"
    r"|han?|hayan?|sido|fue|fueron|licitaci[oó]n(?:es)?|concursos?|contratos?"
    r"|tengan?|tienen?|recib[ae]n?))*\s+$",
    re.IGNORECASE,
)


def _ofertas_esperadas(m: re.Match[str]) -> int:
    if m["pocas"]:
        return POCAS_OFERTAS
    if m["una"]:
        return 1
    n = _NUMEROS.get(m["n"].lower()) or int(m["n"])
    return max(1, n - bool(m["menos"]))


#: Lo que hace de dos tecnologías una alternativa.
_O = r"\s*(?:(?:,|/|\b[yeou]\b)\s*)+(?:de\s+)?"


def _tecnologias(frase: str, terminos: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """``(códigos, términos que quedan)``.

    Varias tecnologías de una regla son una alternativa («SAP y Salesforce»), así
    que un fabricante y una categoría juntos no se suman: «desarrollo Salesforce»
    es Salesforce con la palabra «desarrollo», no lo uno o lo otro. Y dos que la
    frase no une con «y», «o» o una coma («SAP con Salesforce») se quedan como
    palabras, que se piden todas: como alternativa avisarían de más.
    """
    plegados = tuple(plegar(t) for t in terminos)
    sitios = {
        codigo: i
        for codigo, nombre in _NOMBRES.items()
        for i in range(len(terminos))
        if plegados[i : i + len(nombre)] == nombre
    }
    fabricantes = [c for c in sitios if TECH_LABEL_TIPO[c] == "fabricante"]
    codigos = sorted(fabricantes or sitios, key=sitios.__getitem__)
    enlazadas = all(
        re.search(rf"{re.escape(_NOMBRES[a][-1])}{_O}{re.escape(_NOMBRES[b][0])}", plegar(frase))
        for a, b in itertools.pairwise(codigos)
    )
    if not enlazadas:
        return [], list(terminos)
    usados = {i for c in codigos for i in range(sitios[c], sitios[c] + len(_NOMBRES[c]))}
    return codigos, [t for i, t in enumerate(terminos) if i not in usados]


def regla_de_frase(frase: str, *, hoy: date | None = None) -> ReglaDeFrase:
    """La regla que vigila lo que dice ``frase``.

    Las fechas de publicación y «sin adjudicar» se entienden y no se guardan ni se
    avisan: una regla ya mira solo lo que se publica desde que existe y no se ha
    adjudicado.
    """
    q = interpretar(frase, hoy=hoy)
    codigos: list[str] = []
    terminos: list[str] = []
    sin_guardar: list[str] = []
    max_ofertas: int | None = None
    if not q.con_operadores:
        # Antes que las exclusiones: «sin competencia» no descarta la palabra.
        if m := _COMPETENCIA_RE.search(frase):
            antes = frase[: m.start()]
            # «Sin competencia ni Oracle»: Oracle se sigue descartando.
            despues = re.sub(r"^\s+ni\b", " sin", frase[m.end() :], flags=re.IGNORECASE)
            if niega := _NIEGA_RE.search(antes):
                # Pide lo contrario, y una regla no sabe guardar un mínimo.
                sin_guardar.append(plegar(frase[niega.start() : m.end()]))
                antes = antes[: niega.start()]
            else:
                max_ofertas = _ofertas_esperadas(m)
            frase = f"{antes} {despues}"
        # Antes de leerla: «salvo en Sevilla» sería una regla de Sevilla.
        sin_guardar += _EXCLUSION_RE.findall(plegar(frase))
        pedida = _EXCLUSION_RE.sub(" ", plegar(frase)) if sin_guardar else frase
        q = interpretar(pedida, hoy=hoy)
        codigos, quedan = _tecnologias(pedida, q.terminos)
        # Los dos enlaces que el intérprete deja como palabras.
        terminos = [t for t in quedan if t not in {"y/o", "e"}]
    if q.cierre_desde or q.cierre_hasta:
        # «Esta semana» sería una fecha fija: pasada, la regla no avisaría nunca más.
        sin_guardar.append("la fecha de cierre")
    provincias = list(q.provincia)
    # «Sevilla, Andalucía» es Sevilla.
    ccaas = [c for c in q.ccaa if c not in {PROVINCIAS[p].ccaa for p in provincias}]
    if ccaas and provincias:
        # En una regla se exigen las dos a la vez; en la frase son una alternativa.
        sin_guardar.append(" o ".join([*ccaas, *provincias]))
        ccaas, provincias = [], []
    if len(q.organo) > 1:
        sin_guardar.append(" o ".join(q.organo))
    if len(q.procedimiento) > 1:
        sin_guardar.append("varios procedimientos")
    if max_ofertas and q.procedimiento == (NEGOCIADO_SIN_PUBLICIDAD,):
        # De uno sin anuncio no se estima cuántos irán: las dos a la vez no avisarían nunca.
        sin_guardar.append("la poca competencia")
        max_ofertas = None

    def uno(valores: tuple[str, ...]) -> str | None:
        return valores[0] if len(valores) == 1 else None

    criterios: dict[str, object] = {
        "keyword": (q.texto if q.con_operadores else " ".join(terminos)) or None,
        # Uno solo va en su campo, que es el que sabe editar el formulario.
        "tecnologia": codigos[0] if len(codigos) == 1 else None,
        "tecnologias": codigos if len(codigos) > 1 else [],
        "ccaa": ccaas[0] if len(ccaas) == 1 else None,
        "ccaas": ccaas if len(ccaas) > 1 else [],
        "provincia": provincias[0] if len(provincias) == 1 else None,
        "provincias": provincias if len(provincias) > 1 else [],
        "min_importe": q.importe_min,
        "max_importe": q.importe_max,
        "procedimiento": uno(q.procedimiento),
        "organo": uno(q.organo),
        "max_ofertas_esperadas": max_ofertas,
    }
    hay = any(v not in (None, []) for v in criterios.values())
    if q.en_plazo:
        # Después de ``hay``: «licitaciones abiertas» son todas. Sin esto entran
        # también las que no publican fecha límite.
        criterios["plazo_min_dias"] = 0
    return ReglaDeFrase(
        regla=WatchlistRule.model_validate(criterios) if hay else None, sin_guardar=sin_guardar
    )
