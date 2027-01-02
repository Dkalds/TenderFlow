"""Prórroga prevista de un contrato, leída de la ficha estructurada del pliego.

El horizonte de renovaciones se calcula con ``fecha_inicio + duración`` en el
94% de las filas, y las prórrogas sólo entraban a posteriori, cuando la fuente
cambiaba ``fecha_fin``. Pero el pliego ya dice cuánto se puede prorrogar —la
ficha estructurada extrae la cláusula en ``extensions``— así que el horizonte
puede declarar «fin previsto» y «fin máximo con prórroga» sin esperar a que
ocurra. Aquí vive la lectura de esa cláusula; es texto libre con evidencia, no
un número, y por eso el parser es conservador: si no reconoce una duración
explícita devuelve ``None`` antes que inventar meses.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from shared.dates import a_fecha
from shared.normalization import fold_text

# Todas las expresiones leen el texto ya pasado por `_normalizar`: sin tildes, en
# minúsculas y con las cantidades en cifra («doce (12) meses» → «12 meses»).
_NUMEROS = {
    "treinta y seis": 36,
    "cuarenta y ocho": 48,
    "veinticuatro": 24,
    "dieciocho": 18,
    "sesenta": 60,
    "un": 1,
    "una": 1,
    "uno": 1,
    "otro": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
}
# «treinta y nueve» no está en la tabla y no puede quedarse en 9.
_NUMERO_RE = re.compile(rf"(?<!nta y )\b(?:{'|'.join(_NUMEROS)})\b")
_ACLARACION_RE = re.compile(r"\b\d+\s*\(\s*(\d+)\s*\)")
# «12 meses hasta un máximo de 24»: el tope va en la unidad que se acaba de decir.
_UNIDAD_ELIDIDA_RE = re.compile(
    r"(\d (meses|mes|anos|ano)\b[^.;]{0,40}\bmaximo de \d+)(?=\s*(?:[;)]|[.,](?!\d)|$))"
)

_FRASE_RE = re.compile(r"[;\n]|(?<!max)\.(?=\s|$)")
# «1+1 años» no se lee: quedarse con el último 1 sería otra cifra.
_DURACION_RE = re.compile(
    r"(?<![\d.,/])(?<!\d\+)(\d{1,3})\s*(ano|anualidad|mes|mensualidad)(?:e?s)?\b"
)
_MENCION_RE = re.compile(r"\bprorrog\w+")
_NEGADA_RE = re.compile(r"\b(?:sin|no (?!obstante))[^,;:()]*$")
# «No se contemplan prórrogas», «no es prorrogable». Lista cerrada: con cualquier palabra en
# medio, «no podrá negarse a la prórroga» o «no más de dos prórrogas» dirían que no la hay.
_NO_ADMITE_RE = re.compile(
    r"\b(?:sin|0|non?)"
    r"(?: (?:se|es|e|esta\w*|sera\w*|ser|hay|tiene|cabe\w*|existe\w*|admite\w*|procede\w*|podra\w*"
    r"|contempla\w*|preve\w*|previst\w+|establece\w*|objeto|sujet\w+|susceptible|posibilidad"
    r"|opcion|posibles?|ningun\w*|la|de|del|a)){0,7} prorrog\w*\b(?! mas de\b)"
    r"|\bprorrogas?:? no(?:$| (?:se|esta|procede|hay|existe))"
    r"|^no(?: (?:procede\w*|aplica|hay|existe\w*|se (?:contempla|preve|admite)\w*))?$"
)
# Lo que dice que sí sin decir cuántos meses, y «un año más», que va en el campo de la prórroga.
_ADMITE_RE = re.compile(
    r"\bprorrogable|\b[1-9]\d* (?:posibles? |eventuales |sucesivas )?prorroga"
    r"|\b(?:podra\w*|pudiendo\w*|posib\w+|susceptible|opcion|preve\w*|previst\w+|contempla\w*|admite\w*)"
    r" (?:\w+ ){0,6}prorrog"
    r"|^(?:si )?(?:se )?preve\w*,? por\b"
    r"|\b(?:ano|mes)(?:e?s)? (?:mas\b|adicional|cada 1\b)"
)
_INCLUIDA_ANTES_RE = re.compile(
    r"\binclu\w+ (?:(?:las?|sus?|todas|posibles?|eventuales|cualquier) )*$"
)

# Cuántas: «2 prórrogas», «3 posibles prórrogas», «4 periodos», «prórrogas: 2 x 12».
_NUMERO_DE_PRORROGAS_RE = re.compile(
    r"\b(\d{1,2})\s+(?:(?:posibles?|eventual(?:es)?|unica|sucesivas|nuevas|adicional(?:es)?)\s+)?"
    r"(?:prorrogas?|periodos|veces)\b"
    r"|\bprorrogas?\s*:?\s*(\d{1,2})(?=\s*(?:,|x\s|anual(?:es)?\b|de\s+\d))"
)
_ANUAL_RE = re.compile(r"\banual(?:es|mente)?\b|\bano a ano\b")

# Lo que va delante o detrás de una duración y dice que no es la prórroga.
_AVISO_ANTES_RE = re.compile(
    r"avis|antelaci|anticipaci|notific|comunic|denuncia|ultimos|minim|garantia|[<>]"
)
# «Preaviso de la prórroga: 3 meses» es con cuánto se avisa; «preaviso de la prórroga de 12
# meses», lo que dura.
_PREAVISO_DE_RE = re.compile(r"\bpre[ -]?avis\w* (?:de|para) (?:(?:la|las|su|una) )?$")
_AVISO_DETRAS_RE = re.compile(r"\s*(?:de )?(?:antelaci|anticipaci|preaviso|aviso|antes|inicial)")
# Salvo «prórroga por un total de 24 meses», que sí lo es.
_TOTAL_ANTES_RE = re.compile(
    r"(?<!^ por 1 )\btotal|excede|exceda|super|infer|completa|completo|alcanz"
)
_PLAZO_ANTES_RE = re.compile(r"(?<!\bde )\bduracion\b|\b(?:plazo|vigencia)\b")
_TOTAL_DETRAS_RE = re.compile(
    r"\s*(?:de |en |como )?(?:maxim\w+ )?(?:duracion )?total"
    r"|[\s,(]*(?:de duracion\W+)?(?:(?:con )?(?:las )?prorrogas? inclu|inclu\w+ (?:\w+ ){0,2}prorrog)"
)
# «prórroga por un plazo máximo de 36 meses»: ese plazo sí es el de la prórroga.
_PLAZO_DE_LA_PRORROGA_RE = re.compile(
    r"(?:[^,]*\b(?:por|con|de) (?:1 )?|:\s*)(?:duracion|plazo)[^,]*$"
)
_DE_PRORROGA_RE = re.compile(r"\s*(?:mas |adicional\w* )?de (?:posible )?prorroga")
_MAS_RE = re.compile(r"\s*(?:mas|adicional\w*)\b")
_CADA_UNA_RE = re.compile(r"[^,;.(]{0,30}\b(?:cada (?:1\b|prorroga)|por prorroga)")
_PERIODICA_RE = re.compile(r"\bperiodos\b.*\bde $|\bcada $")
# «prórrogas de hasta 12 meses» es lo que dura cada una; «hasta 12 meses», el tope.
_TOPE_RE = re.compile(r"(?:(?<!\bde )hasta|max)(?!.*\bde hasta $)[^:]*$")

# La continuidad del art. 29.4 LCSP (hasta nueve meses, con la relicitación ya
# publicada) no es una prórroga prevista: cabe en cualquier contrato.
_CONTINUIDAD_RE = re.compile(
    r"nuevo (?:contrato|acuerdo)|interes publico|imprevis|excepcional|extraordinari|forzosa"
    r"|continuidad|\b29\.4\b"
)
_MESES_CONTINUIDAD = 9

#: Tope de cordura: la LCSP limita la duración total (contrato + prórrogas) a
#: cinco años en servicios ordinarios; una lectura por encima de 10 años es un
#: error de parseo, no una cláusula.
_MAX_MESES = 120


def _normalizar(texto: str) -> str:
    texto = _NUMERO_RE.sub(lambda m: str(_NUMEROS[m.group()]), fold_text(texto))
    texto = _ACLARACION_RE.sub(r"\1", texto)
    texto = re.sub(r"(?<=\d)\s*\+\s*(?=\d)", "+", texto)
    texto = re.sub(r"[^\S\n]+", " ", texto)
    return _UNIDAD_ELIDIDA_RE.sub(r"\1 \2", texto)


def _es_la_prorroga(frase: str, inicio: int, fin: int, anterior: int) -> bool:
    """¿La duración de ``frase[inicio:fin]`` es la de la prórroga?

    ``anterior`` es donde acaba la duración previa: lo que se dijo de aquella no
    califica a esta.
    """
    detras = frase[fin:]
    if _AVISO_DETRAS_RE.match(detras):
        return False
    if _DE_PRORROGA_RE.match(detras):
        return True
    menciones = [m for m in _MENCION_RE.finditer(frase) if m.end() <= inicio]
    if not menciones:
        return False
    mencion = menciones[-1]
    previo = frase[: mencion.start()]
    if _NEGADA_RE.search(previo):
        return False
    antes = frase[max(anterior, mencion.end()) : inicio]
    if _AVISO_ANTES_RE.search(antes) or (_PREAVISO_DE_RE.search(previo) and antes != " de "):
        return False
    if _CADA_UNA_RE.match(detras):
        return True
    if (
        _INCLUIDA_ANTES_RE.search(previo)
        or re.match(r"\W*inclu", frase[mencion.end() :])
        or _TOTAL_ANTES_RE.search(antes)
        or _TOTAL_DETRAS_RE.match(detras)
    ):
        return False
    return _PLAZO_ANTES_RE.search(antes) is None or (
        anterior <= mencion.end() and _PLAZO_DE_LA_PRORROGA_RE.match(antes) is not None
    )


def _meses_en_frase(frase: str) -> int | None:
    primera = _MENCION_RE.search(frase)
    if primera is None:
        return None
    iniciales: list[int] = []
    adicionales: list[int] = []
    topes: list[int] = []
    duran: list[int] = []
    por_periodo: list[int] = []
    anterior = 0
    for match in _DURACION_RE.finditer(frase):
        meses = int(match.group(1)) * (12 if match.group(2).startswith("an") else 1)
        desde = max(anterior, primera.end())
        antes, detras = frase[desde : match.start()], frase[match.end() :]
        es_prorroga = _es_la_prorroga(frase, match.start(), match.end(), anterior)
        anterior = match.end()
        if not es_prorroga:
            if match.start() < primera.start() or detras.startswith(" inicial"):
                iniciales.append(meses)
            continue
        if meses <= _MESES_CONTINUIDAD and _CONTINUIDAD_RE.search(frase):
            continue
        if _CADA_UNA_RE.match(detras):
            por_periodo.append(meses)
        elif _MAS_RE.match(detras):
            adicionales.append(meses)
        elif _TOPE_RE.search(antes):
            topes.append(meses)
        elif _PERIODICA_RE.search(antes):
            por_periodo.append(meses)
        else:
            duran.append(meses)

    # Los paréntesis repiten la cuenta («24 meses (2 prórrogas)»), no la añaden.
    numeros = [
        int(m.group(1) or m.group(2))
        for m in _NUMERO_DE_PRORROGAS_RE.finditer(re.sub(r"\([^)]*\)", "", frase))
    ]
    cada_una = set(por_periodo + duran)
    if "segunda" in frase and len(cada_una) > 1:
        return sum(cada_una)
    if not cada_una:
        cada_una = {12} if _ANUAL_RE.search(frase) else set(adicionales)
    if numeros and cada_una:
        if len(cada_una) > 1 and max(numeros) > 1:
            # «2 prórrogas de 12 meses (24 meses)»: la segunda duración es el total.
            total = max(cada_una)
            if max(numeros) * min(cada_una) != total or re.search(r"\bo (?:de )?\d", frase):
                return None
            return min([total, *topes])
        return min([max(numeros) * max(cada_una), *topes])
    if adicionales:
        return max(adicionales)
    # «1 año, prorrogable hasta 4 años» no dice si los 4 cuentan el inicial.
    if iniciales:
        topes = [tope for tope in topes if tope <= max(iniciales)]
    return max(topes or duran, default=None)


def meses_de_prorroga_en_texto(texto: str) -> int | None:
    """Meses de prórroga que declara un fragmento de cláusula, o ``None``.

    Solo cuentan las duraciones dichas de la prórroga: no la del contrato, ni la
    total, ni el preaviso, ni la continuidad del art. 29.4 LCSP. «Dos prórrogas
    de 12 meses» son 24. Si hay tope («prórroga de 12 meses, hasta un máximo de
    24») vale el tope: el horizonte quiere el fin máximo posible, que es el que
    decide cuándo hay que estar preparado. Donde el texto no permite saber cuántas
    prórrogas caben ni hasta cuándo, ``None``.
    """
    leidos = [_meses_en_frase(frase) for frase in _FRASE_RE.split(_normalizar(texto))]
    return max((m for m in leidos if m is not None and 0 < m <= _MAX_MESES), default=None)


def admite_prorroga(texto: str | None) -> bool | None:
    """¿Se puede prorrogar? ``None`` donde no lo dice claro, o manda a leerlo en el pliego.

    Se lee frase a frase: con que un lote la admita, la admite.
    """
    if not texto:
        return None
    frases = [frase.strip() for frase in _FRASE_RE.split(_normalizar(texto))]
    niegan = [bool(_NO_ADMITE_RE.search(frase)) for frase in frases]
    if meses_de_prorroga_en_texto(texto) is not None or any(
        _ADMITE_RE.search(frase) for frase, niega in zip(frases, niegan, strict=True) if not niega
    ):
        return True
    return False if any(niegan) else None


def meses_de_prorroga(facts: dict[str, Any] | str | None) -> int | None:
    """Meses de prórroga de una ficha (dict o JSON), leyendo ``extensions``."""
    if facts is None:
        return None
    if isinstance(facts, str):
        try:
            parsed = json.loads(facts)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(parsed, dict):
            return None
        facts = parsed
    extensiones = facts.get("extensions")
    if not isinstance(extensiones, list):
        return None
    meses: list[int] = []
    for item in extensiones:
        descripcion = item.get("description") if isinstance(item, dict) else None
        leido = meses_de_prorroga_en_texto(str(descripcion or ""))
        if leido is not None:
            meses.append(leido)
    return max(meses) if meses else None


def sumar_meses(fecha_iso: str | None, meses: int | None) -> str | None:
    """``fecha_iso`` (``YYYY-MM-DD``) más ``meses``, en el mismo formato."""
    base = a_fecha(fecha_iso)
    if base is None or meses is None:
        return None
    total = base.year * 12 + (base.month - 1) + meses
    year, month = divmod(total, 12)
    month += 1
    # El día se recorta al último del mes destino (31 de enero + 1 mes = 28/29
    # de febrero), que es lo que hace Postgres con INTERVAL '1 month'.
    from calendar import monthrange

    day = min(base.day, monthrange(year, month)[1])
    return date(year, month, day).isoformat()
