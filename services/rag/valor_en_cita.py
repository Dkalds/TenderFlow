"""El dato de un hecho contra la cita que lo acompaña (ADR-046).

Que la cita esté en el pliego no prueba que diga lo que dice el campo. Dos varas:

* :func:`contradicho`, la de la ficha: la cita trae cifras de lo mismo y ninguna es esa ni
  sale de ellas. Ante la duda, el dato se queda.
* :func:`escrito`, la de quien da un veredicto con la cifra: la cita la escribe. Si el campo
  viene vacío, :func:`trae_cifra` dice si el pliego no lo pide o si no se leyó.

Puro: sin base de datos.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from datetime import date
from itertools import permutations
from typing import NamedTuple

from services.normas import normas_de, sin_acreditar
from services.plazos_pliego import _NUMEROS, _fechas_de, fecha_en_texto
from shared.numeric import sin_apostrofos
from shared.tender_facts import CertificationRequirement, EvidenceRef, FactItem, TenderFactSheet
from shared.texto import sin_tildes

#: El redondeo del pliego («1.499.999,99»), no un dato distinto.
_TOLERANCIA = 0.001
_MAX_CIFRAS = 40

# ── Las cifras de un texto ──────────────────────────────────────────────────

_CIENTOS = {
    f"{raiz}ient{fin}s": n * 100
    for n, raiz in enumerate(
        ("dosc", "tresc", "cuatroc", "quin", "seisc", "setec", "ochoc", "novec"), start=2
    )
    for fin in "oa"
}
#: En catalán: «tres-cents mil», «dues-centes».
_CIENTOS_CATALAN = {
    f"{raiz}-cent{fin}s": n * 100
    for n, raices in enumerate(
        ("dos dues", "tres", "quatre", "cinc", "sis", "set", "vuit", "nou"), start=2
    )
    for raiz in raices.split()
    for fin in ("", "e")
}
_EN_LETRA = (
    {palabra: n for palabra, n in _NUMEROS.items() if " " not in palabra}
    | {"una": 1, "veintiuna": 21, "ciento": 100, "cent": 100}
    | _CIENTOS
    | _CIENTOS_CATALAN
)
_MILLONES = ("millon", "millones", "milio", "milions", "millons", "milioi")
_ESCALAS = {"mil": 1e3, "miles": 1e3, "mila": 1e3, "k": 1e3, "m": 1e6, "mill": 1e6} | dict.fromkeys(
    _MILLONES, 1e6
)
_Y = r"(?:y|i|e|eta)"
_MEDIO = r"(?:medi[oa]|mitja|mig|erdi(?:ko|a|an)?)"
_MEDIO_MILLON = re.compile(rf"{_MEDIO}\s+(?:{'|'.join(_MILLONES)})\b")
#: «Años», «puntos» y «millón» son masculinos: «y medio» es su mitad, salvo en «medio rural» y
#: otras frases hechas. «Y media» solo lo es si ahí acaba la cantidad o sigue lo que se cuenta
#: («de experiencia», «acreditados»): en «y media jornada» empieza otra cosa.
_Y_LA_MITAD = re.compile(
    rf"\s+{_Y}\s+(?:erdi(?:ko|a|an)?\b|(?:medio|mig)\b(?!\s+(?:ambient|rural|natural|fisic|social))"
    r"|(?:media|mitja)\b(?=\s*(?:$|[^\w\s/\-]|(?:del?|d|en|con|amb|como|com|y|e|i|o|[a-z]+s)\b)))"
)
_Y_ALGO_MEDIO = re.compile(rf"\b{_Y}\s+{_MEDIO}\b")
#: «60 por ciento» es un porcentaje; «por ciento cincuenta mil euros», un importe. Tras una
#: cifra es un porcentaje salvo que siga una escala: «en 2025 por cien mil euros».
_POR = re.compile(r"\bp[eo]r\s?$")
_CIFRA_EN_LETRA = rf"(?:{'|'.join(_EN_LETRA)})\b"
_ESCALA = rf"(?:mil(?:es|a)?|{'|'.join(_MILLONES)})\b"
_SIGUE_CIFRA = re.compile(rf"\s+(?:{_CIFRA_EN_LETRA}|{_ESCALA})")
_SIGUE_ESCALA = re.compile(rf"(?:\s+(?:y\s+)?{_CIFRA_EN_LETRA}){{0,4}}\s+{_ESCALA}")
#: Cantidades en catalán, gallego y euskera que :func:`_cifras` no suma: solo dicen que ahí
#: hay otra. «Bi» no está, porque un consultor BI no son dos.
_SIN_LEER = (
    r"(?:[a-z]*cent(?:[aeo]?s)?|dues|quatre|cinc|sis|set|vuit|nou|deu|onze|dotze|tretze|quinze"
    r"|setze|disset|divuit|dinou|vint|trenta|quaranta|cinquanta|seixanta|setanta|vuitanta|noranta"
    r"|dous|duas|catro|sete|oito|nove|dez|deza[a-z]+|vinte|trinta|corenta|oitenta|cen|quinent[oa]s"
    r"|millons|hiru[a-z]*|lau|laurogei[a-z]*|bost|sei|zazpi|zortzi|bederatzi|hamar|hama[bhilsz][a-z]+"
    r"|heme[rz][a-z]+|(?:berr)?hogei[a-z]*|berrogei[a-z]*|[a-z]*ehun|mila|milioi)"
)
#: Al extraer el PDF aparecen blancos dentro de una cifra: «1 500 000», «1.500. 000».
_TOKEN = re.compile(
    r"(?<![\d.,])\d{1,3}(?:(?:\s?[.'\u2019]\s?\d{3}(?!\d))+|(?:,\d{3}(?!\d)){2,}|(?:\s\d{3}(?!\d))+)"
    r"(?:[.,]\d{1,2}(?!\d))?"
    r"|\d+(?:[.,]\d+)?"
    r"|[a-z]+-cente?s\b"
    r"|[a-z]+"
)
_DECIMALES = re.compile(r"[.,]\d{1,2}$")


class _Cifra(NamedTuple):
    valor: float
    inicio: int
    fin: int
    con_medio: bool = False  # si ``valor`` ya suma el «y medio» de detrás


def _numero(crudo: str) -> float:
    if re.fullmatch(r"\d+(?:[.,]\d+)?", crudo) and not re.fullmatch(r"\d{1,3}\.\d{3}", crudo):
        return float(crudo.replace(",", "."))
    decimales = _DECIMALES.search(crudo)
    entero = crudo[: decimales.start()] if decimales else crudo
    return float(re.sub(r"\D", "", entero) + (decimales[0].replace(",", ".") if decimales else ""))


def _plano(texto: str) -> str:
    return sin_tildes(sin_apostrofos(texto)).casefold()


def _cifras(plano: str) -> list[_Cifra]:
    """Las cifras de un texto ya plegado: «1,5 millones», «treinta y seis», «1 500 000»."""
    salida: list[_Cifra] = []
    total = grupo = ultimo = 0.0
    inicio, fin = -1, -1

    def cerrar() -> None:
        nonlocal total, grupo, ultimo, inicio
        if inicio >= 0:
            salida.append(_Cifra(total + grupo, inicio, fin))
        total = grupo = ultimo = 0.0
        inicio = -1

    for token in _TOKEN.finditer(plano):
        palabra = token[0]
        hueco = plano[fin : token.start()].strip() if inicio >= 0 else None
        if palabra in _ESCALAS and (hueco == "" or palabra == "mil"):
            if hueco != "":
                cerrar()
                inicio, grupo = token.start(), 1.0
            elif len(palabra) == 1 and not re.match(r"\s?(?:€|eur)", plano[token.end() :]):
                continue
            ultimo = _ESCALAS[palabra]
            total, grupo = (
                (total + grupo * 1e3, 0.0) if ultimo == 1e3 else ((total + grupo) * 1e6, 0.0)
            )
            fin = token.end()
            continue
        if hueco and ultimo >= 1e3 and _Y_LA_MITAD.match(plano, fin):
            total += ultimo / 2
            fin = token.end()
            continue
        antes = max(0, token.start() - 5)
        if palabra in ("cien", "ciento", "cent") and _POR.search(plano, antes, token.start()):
            tras_cifra = hueco is not None and hueco.lstrip(" ).") in ("por", "per")
            if not (_SIGUE_ESCALA if tras_cifra else _SIGUE_CIFRA).match(plano, token.end()):
                continue  # el porcentaje, que no es otro 100
        valor = _numero(palabra) if palabra[0].isdigit() else _EN_LETRA.get(palabra)
        if _MEDIO_MILLON.match(plano, token.start()):
            valor = 0.5
        if valor is None:
            continue
        sigue = (hueco == "" and valor < ultimo and (ultimo >= 1e3 or ultimo % 100 == 0)) or (
            hueco in ("", "y") and 30 <= ultimo < 100 and ultimo % 10 == 0 and valor < 10
        )
        if not (sigue and inicio >= 0):
            cerrar()
            inicio = token.start()
        grupo += valor
        # Una cifra en número no se sigue con otra: «60 9» son dos.
        ultimo = 0.0 if palabra[0].isdigit() else float(valor)
        fin = token.end()
    cerrar()
    return _con_su_resto(plano, salida)


# ── De qué es cada cifra ────────────────────────────────────────────────────

# Las unidades en castellano, catalán, gallego y euskera, sobre texto plegado. El euskera
# las declina: «5 urteko», «500.000 euroko», «60 puntuko».
_EUROS = r"(?:€|euro(?!p)[a-z]*\b|eur\b)"
_PUNTOS = (
    r"(?:puntos?|punts?|ptos?|pts?|puntu(?!a(?:[bcdl]|nd|r(?!e)))[a-z]*)\b(?!\s*p[eo]rcentual)"
)
_PORCENTAJE = (
    r"(?:%|por\s?cien(?:to)?\b|p[eo]r\s?cento?\b|ehuneko\b"
    r"|(?:puntos|punts|unidades|unitats)\s*p[eo]rcentual[a-z]*)"
)
_ANOS = r"(?:an(?:os?|ys?)|urte[a-z]*)\b"
_MESES = r"(?:mes(?:[eo]s)?|hilabete[a-z]*)\b"
_OTRAS = (
    r"(?:horas?|hores|hs?|dias?|dies|se(?:manas?|tman(?:a|es))|ordu[a-z]*|egun[a-z]*|aste[a-z]*"
    r"|ects|credit[a-z]*)\b"
)
_UNIDADES = (_EUROS, _PUNTOS, _PORCENTAJE, _ANOS, _MESES, _OTRAS)
_PERSONAS = (
    r"(?:tr[ae]balla?dor|trabajador|langile|person[ae]|persoa|pertsona|emplead|empleat|empregad"
    r"|operari|profess?ional)[a-z]*"
)
#: Lo que además se cuenta en un cuadro.
_COSAS = r"(?:tecni[ck][a-z]*|perfil(?:es|s)?|licencias?|llicencies|usuari[oa]?s?)\b"
#: Entre la cifra y su unidad: «sesenta (60) puntos», «1.500.000.-€», «millones de euros»,
#: «milions d'euros», «5 o más años», «3+ años».
_HASTA_LA_UNIDAD = (
    r"(?:\s*\([^)]{0,60}\))?[\s.,)\-+]*(?:ou?\s+(?:mas|mes|mais)\s+)?(?:de\s+|d['\u2019]\s?)?"
)
#: Las que van delante de su cifra: «€ 500», «% 60», «ehuneko 60».
_DELANTE = {
    _EUROS: re.compile(r"(?:€|\beur(?:os)?)\s*$"),
    _PORCENTAJE: re.compile(r"(?:(?<![\d)])(?<![\d)]\s)%|\behuneko)\s*$"),
}

_UNIDAD_Y_MEDIO = re.compile(rf"{_HASTA_LA_UNIDAD}(?:{'|'.join(_UNIDADES)}){_Y_LA_MITAD.pattern}")
#: «Y media» cuando lo que sigue no es claramente otra cosa («docena», «jornada», «anual»…).
_Y_MEDIA_DUDOSA = re.compile(
    rf"(?:{_HASTA_LA_UNIDAD}(?:{'|'.join(_UNIDADES)}))?\s+{_Y}\s+(?:media|mitja)\b"
    r"(?!\s+(?:do[cz]en|dotzen|ducia|[jx]ornad|hor[ae]|ponderad|an+ual|mensual|se(?:t?m)anal"
    r"|diari|aritmetica|tensi|plantill|dedicaci))"
)
_ANOS_Y = re.compile(rf"{_HASTA_LA_UNIDAD}{_ANOS}\s+{_Y}\s+")
_HASTA_MESES = re.compile(_HASTA_LA_UNIDAD + _MESES)
#: Sin cifra delante: «año y medio», «medio año». «Bi urte eta erdi» son dos y medio.
_ANO_Y_MEDIO = re.compile(rf"(?<!\bbi )\b{_ANOS}{_Y_LA_MITAD.pattern}")
_MEDIO_ANO = re.compile(rf"\b{_MEDIO}(?=\s+an[oy]\b)")


def _con_su_resto(plano: str, cifras: Sequence[_Cifra]) -> list[_Cifra]:
    """Las cifras con lo que se dice detrás: «3 años y medio», «3 años y 6 meses»."""
    salida: list[_Cifra] = []
    leido = set[int]()  # dónde acaba cada «y medio» que ya tiene su cifra
    hasta = -1
    for c in cifras:
        if c.inicio < hasta:
            continue  # los meses de «3 años y seis (6) meses»
        if suelto := _Y_LA_MITAD.match(plano, c.fin):
            c = _Cifra(c.valor + 0.5, c.inicio, suelto.end(), con_medio=True)
        elif con_unidad := _UNIDAD_Y_MEDIO.match(plano, c.fin):
            c = c._replace(valor=c.valor + 0.5, con_medio=True)
            leido.add(con_unidad.end())
        elif anos := _ANOS_Y.match(plano, c.fin):
            meses = next((m for m in cifras if m.inicio == anos.end()), None)
            if meses and (final := _HASTA_MESES.match(plano, meses.fin)):
                c = c._replace(valor=c.valor + meses.valor / 12)
                hasta = final.end()
        salida.append(c)
    salida += [
        _Cifra(1.5, m.start(), m.start(), con_medio=True)
        for m in _ANO_Y_MEDIO.finditer(plano)
        if m.end() not in leido
    ]
    return salida + [_Cifra(0.5, m.start(), m.end(), True) for m in _MEDIO_ANO.finditer(plano)]


#: La unidad en que el pliego escribe cada campo.
_UNIDAD_DE = {
    "amount_eur": _EUROS,
    "coste_anual_eur": _EUROS,
    "max_rate_eur_hour": _EUROS + r"\s*(?:/|p[eo]r|la)\s*(?:h\b|hor[ae]|ordu)",
    "weight_pct": rf"(?:{_PUNTOS}|{_PORCENTAJE})",
    "minimum_threshold_points": _PUNTOS,
    "minimum_threshold_pct": _PORCENTAJE,
    "max_points": _PUNTOS,
    "pct": _PORCENTAJE,
    "umbral_temeridad": _PORCENTAJE,
    "minimum_years": rf"(?:{_ANOS}|{_MESES})",
    "num_personas": rf"(?:[a-z]+\s+)?{_PERSONAS}",
}
#: La cita da la cuenta y no el resultado: con eso no se contradice a nadie.
_CUENTA = re.compile(
    r"\bveces\b|\bdobles?\b|\btriple\b|\bmitad\b|\bterci|\bcuart[ao]s?\b|\bcada\b|\bpor lotes?\b"
    r"|\b(?:al|por) mes\b|\bmensual|\btrimestral|\ben (?:miles|millones)\b"
    # catalán, gallego y euskera
    r"|\bvegades\b|\bdobre\b|\bme(?:itat|tade)\b|\bter(?:c(?:os)?|zos?)\b|\bquarta?\b|\bper lots?\b"
    r"|\b(?:ao|per) mes\b|\ben mil(?:ers|ions|lons)\b"
    r"|\b(?:aldiz|bider|bikoitz|hirukoitz|herena?|laurden)[a-z]*\b|\bbakoitz|\bhile(?:an|ko)\b"
)
#: Citas que hablan de otra cifra del mismo hecho.
_HABLA_DE_OTRA = {
    "weight_pct": re.compile(r"\bminim|\bumbral|\bllindar|\blimiar|\bgutxien|\batalase"),
    "amount_eur": re.compile(_PORCENTAJE),
    "coste_anual_eur": re.compile(_PORCENTAJE),
}
#: «En los últimos tres años» es la ventana en la que se mira, no la experiencia.
_VENTANA = re.compile(r"(?:ultim[oae]?s|darrer[oea]?s|\bazken)\s*(?:[a-z]+\s*\(\s*)?$")
_VENTANA_DETRAS = re.compile(r"\s*(?:\([^)]{0,20}\))?\)?\s*(?:ultim|darrer)")
#: «Vint-i-cinc mil»: el número empieza antes de donde se sabe leer.
_A_MEDIAS = re.compile(rf"\b{_SIN_LEER}(?:[\s\-]+(?:i|y|e|ta))?[\s\-]*$")
#: Números que nombran algo y no lo cuentan: «lote 2», «apartado 4», «S/4HANA».
_ROTULO = re.compile(
    r"(?:\b(?:lotes?|nivel|grupo|subgrupo|categoria|perfil|fase|version|clausula|apartado"
    r"|articulo|art|anexo|punto|pagina|pag|tabla|cuadro|numero|num|n|meces|itil"
    r"|lots?|nivell|grup|apartat|annex|sorta|maila|eranskina?)\b[\s.:o]*"
    r"|[a-z0-9]\s?/\s?|[a-z0-9]-?|\d:)$"
)
#: «Bi aholkulari» sí son dos: lo dice la palabra de detrás.
_BI_PERSONAS = (
    r"\bbi\s+(?:[a-z]*(?:lari|kari|tzaile|gile|dun|niari)[a-z]{0,3}\b|kontsultore|pertsona)"
)
#: A partir de aquí no son personas de un equipo: es un año o una norma («ISO 9001»).
_MAX_PERSONAS = 1000


def _de_la_unidad(plano: str, cifras: Iterable[_Cifra], unidad: str) -> list[_Cifra]:
    despues = re.compile(_HASTA_LA_UNIDAD + unidad)
    delante = _DELANTE.get(_PORCENTAJE if _PORCENTAJE in unidad else unidad)
    return [
        c
        for c in cifras
        if (despues.match(plano, c.fin) and not _VENTANA.search(plano, 0, c.inicio))
        or (delante is not None and delante.search(plano, 0, c.inicio))
    ]


def _es(valor: float, otra: float) -> bool:
    return math.isclose(valor, otra, rel_tol=_TOLERANCIA, abs_tol=1e-9)


def _formas(campo: str, valor: float) -> tuple[float, ...]:
    """Cómo puede venir escrito ``valor``: en meses, o en tanto por uno o por ciento."""
    if campo == "minimum_years":
        return (valor, valor * 12)
    if campo == "umbral_temeridad" or (campo in ("weight_pct", "pct") and valor <= 1):
        return (valor, valor * 100)
    return (valor, valor / 100) if campo in ("weight_pct", "pct") else (valor,)


def _sale_de(valor: float, suyas: Sequence[float], todas: Sequence[float]) -> bool:
    """¿Es una de las cifras, su suma, o el producto o el porcentaje de dos de ellas?"""
    sumas = (sum(suyas), sum(suyas) - max(suyas))
    return any(_es(valor, x) for x in (*todas, *sumas)) or any(
        _es(valor, a * b) or _es(valor, a * b / 100) or (b and _es(valor, 100 * a / b))
        for a, b in permutations(todas, 2)
    )


def _texto(evidencia: Iterable[EvidenceRef]) -> str:
    return _plano(" ; ".join(e.quote for e in evidencia))


def _leida_a_medias(plano: str, cifra: _Cifra) -> bool:
    return _A_MEDIAS.search(plano[max(0, cifra.inicio - 40) : cifra.inicio]) is not None


def _sueltas(plano: str, cifras: Iterable[_Cifra]) -> list[_Cifra]:
    """Las que van sin unidad."""
    cifras = list(cifras)
    con_otra = {c for u in _UNIDADES for c in _de_la_unidad(plano, cifras, u)}
    return [
        c
        for c in cifras
        if c not in con_otra
        and not _VENTANA.search(plano, 0, c.inicio)
        and not _VENTANA_DETRAS.match(plano, c.fin)
    ]


def trae_cifra(campo: str, evidencia: Iterable[EvidenceRef]) -> bool:
    """¿Da la cita alguna cifra de lo que mide ``campo``, la que sea?

    Es lo que separa un campo vacío porque el pliego no lo pide de uno que lo pide y no se
    leyó bien. De ``quantity``, alguna que no sea uno: no decir cuántos es decir uno.
    """
    plano = _texto(evidencia)
    cifras = _cifras(plano)
    if campo != "quantity":
        unidad = _UNIDAD_DE[campo]
        sin_leer = rf"\b(?:{_SIN_LEER}|bi|{_MEDIO}|{'|'.join(_MILLONES)}){_HASTA_LA_UNIDAD}{unidad}"
        return bool(_de_la_unidad(plano, cifras, unidad)) or bool(
            # En euskera el uno y el medio van detrás: «urte bat», «urte erdi».
            re.search(rf"{sin_leer}|{unidad}\s+(?:bat|erdi)", plano)
        )
    contadas = (
        c
        for c in _sueltas(plano, cifras)
        if 1 < c.valor < _MAX_PERSONAS
        and not _ROTULO.search(plano, 0, c.inicio)
        and not re.search(r"\d[.,]\d", plano[c.inicio : c.fin])  # «SAP ERP 6.0»
        and not re.match(r"[a-z]|[/:]\d", plano[c.fin :])
        and not (c.inicio == 0 and re.match(r"\s?[.)\-]", plano[c.fin :]))  # «2. Consultor»
    )
    otras = "|".join(_UNIDADES)
    return any(contadas) or bool(
        re.search(
            rf"(?<!\bper )\b{_SIN_LEER}\b(?!{_HASTA_LA_UNIDAD}(?:{otras}))|{_BI_PERSONAS}", plano
        )
    )


def cantidad_con_unidad(texto: str) -> bool:
    """¿Trae el texto una cantidad con su unidad? «Un año» no basta: está en «algún año»."""
    plano = _plano(texto)
    cifras = [c for c in _cifras(plano) if plano[c.inicio : c.fin] not in ("un", "una")]
    return any(_de_la_unidad(plano, cifras, u) for u in (*_UNIDADES, _PERSONAS, _COSAS))


def escrito(campo: str, valor: float, evidencia: Iterable[EvidenceRef]) -> bool:
    """¿Escribe la cita esa cifra? La que lleva otra unidad no cuenta."""
    evidencia = list(evidencia)
    plano = _texto(evidencia)
    if campo == "quantity" and valor == 1:
        # «Un jefe de proyecto» lo dice sin contar, pero «cuatro con una certificación» no.
        return not trae_cifra(campo, evidencia) or bool(
            re.search(r"(?<![\w.,/\-])1(?![\w.,/\-])", plano)
        )
    # La de «5 años y media acreditada» sigue en su sitio, pero no es igual a ninguna.
    cifras = [
        c._replace(valor=math.nan) if not c.con_medio and _Y_MEDIA_DUDOSA.match(plano, c.fin) else c
        for c in _cifras(plano)
        if not _leida_a_medias(plano, c)
    ]
    sueltas = _sueltas(plano, cifras)
    if campo not in _UNIDAD_DE:
        return any(_es(valor, c.valor) for c in sueltas)
    if campo == "minimum_years":
        anos, meses = (_de_la_unidad(plano, cifras, u) for u in (_ANOS, _MESES))
        if anos or meses:
            return any(_es(valor, c.valor) for c in anos) or any(
                _es(valor * 12, c.valor) for c in meses
            )
    # Un cuadro da la cifra sin su unidad.
    suyas = _de_la_unidad(plano, cifras, _UNIDAD_DE[campo]) or sueltas
    return any(_es(v, c.valor) for v in _formas(campo, valor) for c in suyas)


def contradicho(campo: str, valor: object, evidencia: Iterable[EvidenceRef]) -> bool:
    """¿Dice la cita otra cifra de lo mismo, y de ninguna de las suyas sale ``valor``?"""
    plano = _texto(evidencia)
    if isinstance(valor, date):
        fechas = list(_fechas_de(plano))
        # Un plazo («15 días desde…») da la cuenta: la fecha calculada no lo contradice.
        relativa = re.search(r"\bdias\b|\bmes(?:es)?\b|\bsemanas?\b", plano)
        return bool(fechas) and not relativa and not fecha_en_texto(valor, plano)
    if campo == "target" and isinstance(valor, str):
        objetivo = _plano(valor)
        return any(
            contradicho("pct", c.valor, evidencia)
            for c in _de_la_unidad(objetivo, _cifras(objetivo), _PORCENTAJE)
        )
    if campo not in _UNIDAD_DE or not isinstance(valor, int | float):
        return False
    otra = _HABLA_DE_OTRA.get(campo)
    if _CUENTA.search(plano) or (otra is not None and otra.search(plano)):
        return False
    cifras = _cifras(plano)
    suyas = _de_la_unidad(plano, cifras, _UNIDAD_DE[campo])
    if not suyas or any(_leida_a_medias(plano, c) for c in suyas):
        return False
    # Un blanco puede partir una cifra o separar dos: aquí valen las dos lecturas.
    partidas = [
        _numero(trozo)
        for c in cifras
        for trozo in re.findall(r"\d+(?:[.,]\d+)*", plano[c.inicio : c.fin])
        if " " in plano[c.inicio : c.fin].strip()
    ]
    todas = [*(c.valor for c in cifras), *partidas]
    # Y «y medio» puede sumar o empezar otra cosa: también vale la que no se leyó.
    mitades = (
        [c.valor + (-0.5 if c.con_medio else 0.5) for c in suyas]
        if _Y_ALGO_MEDIO.search(plano)
        else []
    )
    # De un cuadro con tantas cifras sale casi cualquiera: no se contradice, ni se prueba.
    return len(todas) <= _MAX_CIFRAS and not any(
        _sale_de(v, [c.valor for c in suyas], todas) or any(_es(v, m) for m in mitades)
        for v in _formas(campo, valor)
    )


# ── La ficha ────────────────────────────────────────────────────────────────


def _otra_norma(hecho: FactItem) -> bool:
    """¿Nombra la certificación una norma («ISO 27001») y su cita solo otras?"""
    if not isinstance(hecho, CertificationRequirement):
        return False
    cita = " ; ".join(e.quote for e in hecho.evidence)
    suyas = {n.clave for n in normas_de(hecho.name)}
    citadas = normas_de(cita)
    # «ISO 14001 o EMAS» solo cuenta como la primera: ``sin_acreditar`` sabe de la otra.
    ninguna = len(sin_acreditar(cita, [hecho.name])) == len(citadas)
    return bool(suyas and citadas) and ninguna and suyas.isdisjoint(n.clave for n in citadas)


def _corregido(hecho: FactItem) -> FactItem:
    """``hecho`` sin los campos que su cita contradice; él mismo si no hay ninguno."""
    if not hecho.evidence:
        return hecho
    campos = type(hecho).model_fields
    malos = {
        c: getattr(hecho, c)
        for c in campos
        if c != "confidence" and contradicho(c, getattr(hecho, c), hecho.evidence)
    }
    cambios: dict[str, object] = {c: campos[c].default for c in malos}
    cita = hecho.evidence[0].quote
    descripcion = _plano(hecho.description)
    cifras = _cifras(descripcion)
    repetidas = [v for c, x in malos.items() if isinstance(x, int | float) for v in _formas(c, x)]
    if any(_es(v, c.valor) for v in repetidas for c in cifras) or any(
        contradicho("amount_eur", c.valor, hecho.evidence)
        for c in _de_la_unidad(descripcion, cifras, _EUROS)
    ):
        # La descripción dice la cifra contradicha: se enseña lo que dice el pliego.
        cambios["description"] = cita
    if _otra_norma(hecho):
        cambios["name"] = cita[:300]
    return hecho.model_copy(update=cambios) if cambios else hecho


def sin_lo_contradicho(facts: TenderFactSheet) -> TenderFactSheet:
    """La ficha sin los datos que contradice su propia cita; el hecho y la cita siguen."""
    cambios: dict[str, list[FactItem]] = {}
    for familia in TenderFactSheet.model_fields:
        hechos: list[FactItem] = getattr(facts, familia)
        corregidos = [_corregido(h) for h in hechos]
        if any(a is not b for a, b in zip(hechos, corregidos, strict=True)):
            cambios[familia] = corregidos
    return facts.model_copy(update=cambios) if cambios else facts
