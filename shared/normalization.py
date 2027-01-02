"""Normalización de nombres de empresas y NIFs.

Lógica de dominio pura y reutilizable desde distintas capas de la aplicación.
Vive en ``shared/`` desde el 2026-11-25 porque ``db/upsert.py`` la necesita
para escribir ``adjudicaciones.nombre_normalizado``/``nif_normalizado``
(``v191``), y ``db/`` no importa de ``services/``. ``services/normalization.py``
la reexporta para sus importadores de siempre.

Las funciones públicas son:
    normalize_company(name)  →  str | None
    normalize_nif(nif)       →  str | None
    clasificar_nif(nif)      →  "dni" | "nie" | "cif" | "extranjero" | "invalido"
    sin_nif(nombre)          →  str
    parse_ute_members(name)  →  list[str]
    fold_text(text)          →  str
"""

from __future__ import annotations

import difflib
import functools
import re
from typing import Literal

from shared.texto import sin_tildes

# Sufijos societarios (España + frecuentes UE) — se eliminan al final
_LEGAL_SUFFIXES = [
    r"S\.?\s?A\.?\s?U\.?",
    r"S\.?\s?L\.?\s?U\.?",
    r"S\.?\s?A\.?\s?S\.?",
    r"S\.?\s?L\.?\s?P\.?",
    r"S\.?\s?L\.?\s?N\.?\s?E\.?",
    r"S\.?\s?C\.?\s?P\.?",
    r"S\.?\s?A\.?",
    r"S\.?\s?L\.?",
    r"S\.?\s?C\.?",
    r"S\.?\s?COOP\.?",
    r"SOCIEDAD\s+AN[OÓ]NIMA(\s+UNIPERSONAL)?",
    r"SOCIEDAD\s+LIMITADA(\s+UNIPERSONAL)?",
    r"SOCIEDAD\s+COOPERATIVA",
    r"COMPA[ÑN][ÍI]A",
    r"\bGMBH\b",
    r"\bLTD\b",
    r"\bLLC\b",
    r"\bINC\b",
    r"\bAG\b",
    r"\bBV\b",
    r"\bN\.?V\.?",
    r"\bU\.?T\.?E\.?",  # UTE: las marcamos aparte
]

_SUFFIX_RE = re.compile(
    r"(?:^|[\s,\.\-])(" + "|".join(_LEGAL_SUFFIXES) + r")\s*$",
    flags=re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[^\w\s]", flags=re.UNICODE)
_WS_RE = re.compile(r"\s+")


def fold_text(text: str) -> str:
    """Pliega texto para matching accent/case-insensitive (sin tildes + casefold).

    Pensado para búsquedas de usuario: ``fold_text("Informática") == fold_text("INFORMATICA")``.
    """
    return sin_tildes(text).casefold()


def normalize_company(name: str | None) -> str | None:
    """Normaliza un nombre de empresa para agrupar duplicados.

    Pasos: mayúsculas → sin tildes → quita sufijos societarios →
    strip puntuación → quita sufijos descubiertos tras puntuación → colapsa espacios.

    La función es idempotente: normalize(normalize(x)) == normalize(x).

    Memoizada: es pura, cuesta ~18 µs y los mismos nombres vuelven una y otra
    vez —el dedupe la aplica al órgano de cada candidato, la analítica de
    competidores a miles de filas por petición, las etiquetas de retención dos
    veces por adjudicación—.
    """
    if not name or not isinstance(name, str):
        return None
    return _normalize_company(name)


@functools.lru_cache(maxsize=65_536)
def _normalize_company(name: str) -> str | None:
    s = name.strip().upper()
    s = sin_tildes(s).upper()
    # Pass 1: remove terminal legal suffixes before punctuation normalization
    while True:
        new = _SUFFIX_RE.sub("", s).strip(" ,.-")
        if new == s:
            break
        s = new
    # Normalize punctuation (replace with spaces) and collapse whitespace
    s = _PUNCT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip()
    # Pass 2: punctuation removal may expose suffixes that were 'hidden' in pass 1
    while True:
        new = _SUFFIX_RE.sub("", s).strip()
        if new == s:
            break
        s = new
    s = _WS_RE.sub(" ", s).strip()
    return s or None


#: Umbral de similitud (ratio difflib 0-1) a partir del cual dos nombres se
#: consideran variantes uno del otro. Al entrar, por encima se compara y por
#: debajo es una empresa nueva sin más.
FUZZY_THRESHOLD = 0.92


def es_variante(a: str, b: str) -> bool:
    """Dos nombres normalizados son el mismo, con erratas o las palabras en otro orden."""
    if sorted(a.split()) == sorted(b.split()):
        return True
    comparador = difflib.SequenceMatcher(None, a, b)
    return comparador.quick_ratio() >= FUZZY_THRESHOLD and comparador.ratio() >= FUZZY_THRESHOLD


def nombre_propio(alias: str | None, canonico: str | None) -> bool:
    """El nombre normalizado es el de la ficha, entero o abreviado, y no uno que se coló.

    La fuente publica a veces el NIF de otra empresa, y su nombre queda de alias en
    una ficha ajena. El 2026-12-27, 3 de 44 uniones por el nombre salieron así.

    shortcut: basta con que un nombre contenga las palabras del otro; exigir más si
    aparecen uniones falsas por eso.
    """
    if not alias or not canonico:
        return False
    a, b = set(alias.split()), set(canonico.split())
    return a <= b or b <= a or es_variante(alias, canonico)


def tiene_forma_juridica(name: str | None) -> bool:
    """``True`` si el nombre termina en una forma societaria (SL, SA, GMBH…).

    Es la que :func:`normalize_company` quita: lo que distingue a una sociedad de
    una persona física antes de normalizar. Un falso negativo (una fundación, una
    SPA italiana) solo deja sin confirmar que lo sea.
    """
    if not name:
        return False
    return _SUFFIX_RE.search(sin_tildes(name.upper()).upper().strip(" ,.-")) is not None


def normalize_nif(nif: str | None) -> str | None:
    """Normaliza un NIF/CIF: quita espacios, guiones, mayúsculas.

    Solo normaliza, no valida: TED trae identificadores de empresas de toda la
    UE (IVA intracomunitario, registros mercantiles extranjeros) que no son
    NIF españoles y que hay que conservar tal cual. Quien necesite saber si el
    valor es un NIF español válido usa :func:`clasificar_nif`.
    """
    if not nif or not isinstance(nif, str):
        return None
    s = re.sub(r"[\s\-\.]", "", nif).upper()
    return s or None


# ── Validación de NIF español (DNI, NIE, CIF) ────────────────────────────
#
# Hasta 2026-09-14 no existía: cualquier cadena pasaba por «NIF canónico» y el
# maestro de empresas, la ingesta por NIF vigilado, los NIF de la organización y
# el cierre de oportunidades por adjudicación descansaban sobre una clave que
# nadie comprobaba. Una letra de control mal tecleada no fallaba: creaba una
# empresa nueva o vigilaba un NIF que ninguna adjudicación va a traer.
#
# Las tres reglas son las del Ministerio del Interior (DNI/NIE) y la Orden
# EHA/451/2008 (CIF). No se inventa ninguna: se implementan y se prueban con
# valores calculados.

#: ``invalido`` es un valor con FORMA española y letra de control incorrecta.
#: ``extranjero`` no encaja en ninguna forma española (IVA intracomunitario,
#: registros mercantiles de otros países que trae TED): no es un NIF válido,
#: pero tampoco es un error de tecleo, y el maestro de empresas lo conserva
#: como identificador opaco para poder casar dos adjudicaciones del mismo
#: licitador extranjero.
TipoNif = Literal["dni", "nie", "cif", "invalido", "extranjero"]

# La tabla oficial de letras de control del DNI, fijada por norma y pública.
# detect-secrets la ve como base64 de alta entropía.
_LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"  # pragma: allowlist secret
_LETRAS_CIF = "JABCDEFGHI"
_DNI_RE = re.compile(r"^(\d{8})([A-Z])$")
_NIE_RE = re.compile(r"^([XYZ])(\d{7})([A-Z])$")
_CIF_RE = re.compile(r"^([ABCDEFGHJNPQRSUVW])(\d{7})([0-9A-J])$")
#: Letra de organización cuyo control es obligatoriamente una LETRA.
_CIF_CONTROL_LETRA = frozenset("KPQSNW")
#: Letra de organización cuyo control es obligatoriamente un DÍGITO.
_CIF_CONTROL_DIGITO = frozenset("ABEH")


def _control_cif(digitos: str) -> int:
    """Dígito de control de un CIF a partir de sus siete dígitos centrales.

    Suma de los dígitos en posición par (2.ª, 4.ª, 6.ª) más la suma de las
    cifras del doble de los dígitos en posición impar; el control es lo que
    falta para la siguiente decena (10 → 0).
    """
    pares = sum(int(d) for d in digitos[1::2])
    impares = 0
    for d in digitos[0::2]:
        doble = int(d) * 2
        impares += doble // 10 + doble % 10
    return (10 - (pares + impares) % 10) % 10


def clasificar_nif(nif: str | None) -> TipoNif:
    """Clasifica un identificador como DNI, NIE, CIF, inválido o extranjero.

    Normaliza antes de mirar (espacios, guiones, minúsculas no cuentan). Un
    valor vacío es ``invalido``: no hay nada que clasificar.
    """
    s = normalize_nif(nif)
    if s is None:
        return "invalido"
    if (m := _DNI_RE.match(s)) is not None:
        numero, letra = m.groups()
        return "dni" if _LETRAS_DNI[int(numero) % 23] == letra else "invalido"
    if (m := _NIE_RE.match(s)) is not None:
        prefijo, numero, letra = m.groups()
        base = int(str("XYZ".index(prefijo)) + numero)
        return "nie" if _LETRAS_DNI[base % 23] == letra else "invalido"
    if (m := _CIF_RE.match(s)) is not None:
        organizacion, digitos, control = m.groups()
        esperado = _control_cif(digitos)
        control_valido: bool
        if organizacion in _CIF_CONTROL_LETRA:
            control_valido = control == _LETRAS_CIF[esperado]
        elif organizacion in _CIF_CONTROL_DIGITO:
            control_valido = control == str(esperado)
        else:
            control_valido = control in {str(esperado), _LETRAS_CIF[esperado]}
        return "cif" if control_valido else "invalido"
    return "extranjero"


def nif_de_ute(nif: str | None) -> bool:
    """``True`` si es un CIF de unión temporal de empresas: los que empiezan por ``U``.

    ``db.sql_fragments.nif_de_ute_sql`` hace la misma pregunta en SQL.
    """
    s = nif_identificador(nif)
    return s is not None and s.startswith("U") and nif_completo(s)


def nif_espanol_malformado(nif: str | None) -> bool:
    """``True`` si tiene forma española y la letra de control no cuadra.

    Es la pregunta que hace la resolución de entidades: un identificador
    extranjero se conserva como clave opaca, pero un CIF con la letra mal no
    puede servir para casar adjudicaciones, porque casaría un error de tecleo
    con otro error de tecleo o crearía una empresa que no existe.
    """
    return clasificar_nif(nif) == "invalido" and normalize_nif(nif) is not None


#: Lo que las fuentes escriben en el NIF cuando no lo dan. Medido el 2026-12-01
#: en adjudicaciones: ``0``, ``-``, ``.``, ``N/A``, ceros y nueves (``-`` y ``.``
#: ya los vacía :func:`normalize_nif`). Los textos son los que la analítica de
#: competidores ya trataba como relleno.
NIF_TEXTOS_DE_RELLENO = frozenset(
    {"N/A", "NA", "NULL", "NONE", "NOCONSTA", "SINCIF", "DESCONOCIDO"}
)
_NIF_REPETIDO_RE = re.compile(r"0+|9+")
#: Con menos cifras no es el identificador de nadie. TED repite ``ORG0002`` (el
#: orden del licitador en el aviso), ``US`` o ``PIAI`` en empresas distintas: el
#: 2026-12-26 un ``US`` juntaba diez nombres en una ficha. Un NIF español lleva
#: siete cifras o más y un IVA europeo, salvo alguno rumano muy antiguo, cinco o más.
_NIF_MIN_CIFRAS = 5


def nif_de_relleno(nif: str | None) -> bool:
    """``True`` si el campo trae algo que no identifica a nadie.

    Relleno, enmascarado o un código con menos de :data:`_NIF_MIN_CIFRAS` cifras.

    El enmascarado (``*****0413**``, el 11 % de las adjudicaciones con NIF el
    2026-12-01) deja cuatro cifras de un DNI que comparten miles de personas.
    Casar por cualquiera de los dos junta licitadores distintos en una empresa:
    el ``0`` reunía 106 adjudicaciones con 36 nombres, y un solo enmascarado 476
    con 11. Un valor vacío es ``False``: no trae nada que descartar.
    """
    s = normalize_nif(nif)
    if s is None:
        return False
    return (
        "*" in s
        or s in NIF_TEXTOS_DE_RELLENO
        or _NIF_REPETIDO_RE.fullmatch(s) is not None
        or sum(c.isdigit() for c in s) < _NIF_MIN_CIFRAS
    )


def nif_identificador(nif: str | None) -> str | None:
    """El NIF normalizado si identifica a alguien; ``None`` si no.

    ``None`` para lo que la resolución de entidades no usa como clave: vacío, de
    relleno, enmascarado o con forma española y la letra de control mal. Un
    identificador extranjero pasa: es opaco, pero es suyo. El de un NIF español no
    lleva ``ES`` delante (:func:`sin_prefijo_pais`).
    """
    s = normalize_nif(nif)
    if s is None or nif_de_relleno(s) or nif_espanol_malformado(s):
        return None
    return sin_prefijo_pais(s)


#: DNI o NIE dentro de un texto, con o sin puntos. La letra de control no se comprueba:
#: uno mal tecleado sigue siendo de una persona.
_NIF_PERSONAL = (
    r"\d{2}\.?\d{3}\.?\d{3}(?:(?: ?- ?|[. ])?[A-Z]|-?[a-z])"
    r"|\d\.?\d{3}\.?\d{3}-?[A-Za-z]"
    r"|[XYZKLM][-. ]?\d\.?\d{3}\.?\d{3}[-. ]?[A-Z]|[xyzklm]\d{7}[a-z]"
)
NIF_PERSONAL_RE = re.compile(rf"\b(?:{_NIF_PERSONAL})\b")
_NIF_SUELTO = (
    r"(?:\b(?:con )?(?:[NC]\.?I\.?F|D\.?N\.?I|N\.?I\.?E)\b\.?(?: ?n(?:[úu]m)?[.ºo°]{1,2})?[\s:.-]*)?"
    rf"\b(?:ES-?)?(?:{_NIF_PERSONAL}"
    r"|[A-HJNP-SUVWa-hjnp-suvw][-. ]?\d{2}\.?\d{3}\.?\d{2}-?[\dA-Ja-j])\b"
)
#: Lo que separa el NIF del nombre: no el punto («S.L.») ni un paréntesis ajeno.
_SEPARADORES = " ,;:/·|\u2013\u2014-"
_NIF_EN_NOMBRE_RE = re.compile(rf"[{_SEPARADORES}]*(?:\(\s*{_NIF_SUELTO}\s*\)|{_NIF_SUELTO})")


def sin_nif(nombre: str) -> str:
    """El nombre sin el NIF que algunas fuentes le pegan; vacío si no había más.

    El de una persona física es dato personal, y con él dentro el nombre no casa con el
    de su adjudicación.
    """
    limpio, quitados = _NIF_EN_NOMBRE_RE.subn("", nombre)
    return limpio.strip(_SEPARADORES) if quitados else nombre


def nif_completo(nif: str) -> bool:
    """Un NIF español entero y con la letra de control bien."""
    return clasificar_nif(nif) in ("dni", "nie", "cif")


def sin_prefijo_pais(nif: str) -> str:
    """``ESB12345674`` es el IVA intracomunitario de ``B12345674``: el mismo NIF."""
    resto = nif[2:]
    return resto if nif.startswith("ES") and nif_completo(resto) else nif


#: Con menos cifras a la vista, un NIF enmascarado no dice nada.
_MIN_CIFRAS_VISIBLES = 3
_MIN_VISIBLES = 4


def nif_compatible(a: str, b: str) -> bool:
    """``True`` si dos NIF pueden ser el mismo: uno enmascarado que no contradice al otro.

    Con la misma longitud se compara posición a posición. Si no coincide, la
    máscara no dice qué posición enseña, así que contra un NIF completo no vale;
    entre dos máscaras cuenta que enseñen exactamente las mismas cifras.
    """
    if "*" not in a and "*" not in b:
        return a == b
    if len(a) != len(b):
        visibles = a.replace("*", "")
        return "*" in a and "*" in b and visibles == b.replace("*", "") and _bastan(visibles)
    comunes = [(x, y) for x, y in zip(a, b, strict=True) if x != "*" and y != "*"]
    return all(x == y for x, y in comunes) and _bastan("".join(x for x, _ in comunes))


def _bastan(visibles: str) -> bool:
    cifras = sum(c.isdigit() for c in visibles)
    return len(visibles) >= _MIN_VISIBLES and cifras >= _MIN_CIFRAS_VISIBLES


# ── UTE member extraction ────────────────────────────────────────────────
#: Con frontera tras «UTE»: sin ella «UTECO SERVICIOS Y SISTEMAS SL» se leía
#: como una UTE de «CO SERVICIOS» y «SISTEMAS».
_UTE_PREFIX_RE = re.compile(
    r"^\s*U\.?\s*T\.?\s*E(?:\.|(?=[\s:\-]|$))\s*[:\-\s]*",
    flags=re.IGNORECASE,
)
_UTE_TAIL_PAREN_RE = re.compile(r"\s*\([^)]*\)\s*$")
_UTE_SPLIT_RE = re.compile(
    r"\s*(?:\s-\s|\s\u2013\s|\s\u2014\s|\s/\s|/|,\s|;\s|\sY\s|\sAND\s)\s*",
    flags=re.IGNORECASE,
)


def parse_ute_members(name: str | None) -> list[str]:
    """Extrae los miembros de una UTE a partir del campo ``nombre``.

    Acepta formatos como ``"UTE EMPRESA1 - EMPRESA2"``,
    ``"U.T.E. A, B y C"`` o ``"Ute A-B (Lote 3)"``.

    Devuelve una lista de nombres normalizados (vía :func:`normalize_company`),
    sin duplicados y conservando el orden de aparición. Lista vacía si no es
    una UTE o no se pueden extraer miembros.
    """
    if not name or not isinstance(name, str):
        return []
    raw = name.strip()
    if not _UTE_PREFIX_RE.match(raw):
        if not re.search(r"\bU\.?T\.?E\.?\s*$", raw, flags=re.IGNORECASE):
            return []
        body = re.sub(r"\bU\.?T\.?E\.?\s*$", "", raw, flags=re.IGNORECASE).strip(" ,.-")
    else:
        body = _UTE_PREFIX_RE.sub("", raw).strip()

    body = _UTE_TAIL_PAREN_RE.sub("", body).strip(" ,.-")
    if not body:
        return []

    parts = [p.strip(" ,.-") for p in _UTE_SPLIT_RE.split(body) if p and p.strip(" ,.-")]
    members: list[str] = []
    seen: set[str] = set()
    for p in parts:
        norm = normalize_company(p)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        members.append(norm)
    return members
