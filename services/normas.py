"""ENS e ISO con una sola clave, las nombre como las nombre cada pliego.

«ISO/IEC 27001:2022», «UNE-EN ISO 27001» e «ISO 27001» son el mismo certificado, y
«ENS categoría ALTA», «Esquema Nacional de Seguridad, nivel alto» también. La
comparación por contención del go/no-go no los une, y acababa diciendo «no cumple»
a quien lo tiene declarado con otra redacción.

shortcut: además, solo EMAS, UNE y PECAL; de «ISO 9001 y CMMI» se mira la ISO. Subirlo
si las fichas empiezan a traer otras unidas a una de estas.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from functools import lru_cache, wraps
from itertools import pairwise
from typing import NamedTuple

from shared.normalization import fold_text

#: Caben los de un pliego y los de todo lo declarado, y un texto largo no se guarda:
#: el tope acota también la memoria.
_TEXTOS = 1024
_LARGO = 500


def _recordar[T](leer: Callable[[str], T]) -> Callable[[str], T]:
    """El alcance compara 400 pliegos con lo declarado: el mismo texto vuelve miles de veces."""
    recordado = lru_cache(maxsize=_TEXTOS)(leer)
    return wraps(leer)(lambda texto: (recordado if len(texto) <= _LARGO else leer)(texto))


plegar = _recordar(fold_text)

ENS = "ENS"
NIVELES_ENS: dict[int, str] = {1: "básica", 2: "media", 3: "alta"}

_ANIO = r"(?:19|20)\d\d\b"
#: Sin las que cumple quien certifica: el pliego las nombra, pero no las pide a la empresa.
_NUMERO = rf"(?!{_ANIO}|170(?:21|24|65)\b)\d{{4,5}}\b"
_ENS_RE = re.compile(r"\bens\b|\besquema nacional de segur(?:idade?|etat)\b")
#: Con las que cuelgan del mismo «ISO»: «ISO 9001:2015, 14001 y 27001».
_ISO_RE = re.compile(
    rf"\biso(?:\s*[/-]\s*iec|\s+iec)?[\s-]*{_NUMERO}"
    rf"(?:(?:\s*[:/-]\s*{_ANIO})?\s*(?:[,;/+-]|\b[yeou]\b)\s*(?:las?\s+)?{_NUMERO})*"
)
_OTRA_RE = re.compile(
    rf"\bemas\b|\b(?:une(?:[\s-]*en)?|pecal(?:/aqap)?)[\s-]*(?!{_ANIO}|4501[1-3]\b)\d{{4,6}}\b"
)
#: En catalán, «bàsic», «mitjà» y «alt»; en euskera, «oinarrizko», «erdi», «ertain» y «goi».
_CATEGORIA = (
    r"(?:(?:basic|medi|median|alt)[ao]s?|basic|alt|mitja(?:na)?|oinarrizko\w*|erdi\w*|ertain\w*"
    r"|goi\w*)\b"
)
#: La categoría solo donde se nombra: «ENS por medio de una entidad» no dice ninguna.
_NIVEL_RE = re.compile(
    r"\b(?:categoria|nivell?|grado|ens|segur(?:idade?|etat)|maila)\b"
    r"(?:[\W\d]|\b(?:rd|real decreto|de|del|en|su|la|el|al?|minim[ao]?|como?|menos|sistema"
    r"|igual|o|superior|no|inferior|exigid[ao]|requerid[ao]|categoria|nivell?|maila)\b){0,30}?"
    rf"\b({_CATEGORIA}(?:\s*(?:[,/]|\b[ouy]\b)\s*(?:(?:de\s+)?(?:nivell?|categoria)\s+)?{_CATEGORIA})*)"
)
_NIVEL: dict[str, int] = {
    "basic": 1,
    "oinarrizko": 1,
    "medi": 2,
    "mitja": 2,
    "erdi": 2,
    "ertain": 2,
    "alt": 3,
    "goi": 3,
}
#: Lo que acompaña a una norma sin decir nada de las demás.
_RELLENO = (
    r"(?:iso|iec|une|en|sgsi|certificad[oa]s?|certificacion(?:es)?|normas?|conformidad|sistemas?"
    r"|gestion|calidad|medio ambiente|ambiental|reglamento|registro|inscripcion|vigor|vigentes?"
    r"|segun|con|de|del|el|la|las|los|bien)\b"
)
_CATEGORIA_O_MAS = (
    rf"(?:(?:(?:de|con|nivell?|categoria|grado)\s+)*(?:(?!medio amb){_CATEGORIA}|superior\b))"
)
#: Lo que sobra para saber si las normas se suman o se eligen, además del relleno: el
#: «/» de «ISO/IEC», los años, «o equivalente» y las categorías del ENS.
_SOBRA_RE = re.compile(
    rf"\biso\s*/\s*iec\b|(?:[:-]\s*|\b\d+/){_ANIO}|-\d\b"
    r"|\b[ou]\s+(?:(?:normas?|certificad[oa]s?)\s+)?(?:equivalentes?|similar(?:es)?)\b"
    rf"|,?\s*\b{_CATEGORIA_O_MAS}(?:\s*(?:[,/]|\b[ouy]\b)\s*{_CATEGORIA_O_MAS})*"
    rf"|\b{_RELLENO}|[()«»\"'-]"
)
#: «N» es cada norma: «N o N», «N, o N», «una de las siguientes: N, N y N».
_A_ELEGIR_RE = re.compile(
    r"(?:N(?:[ou]N)+|N,[ou]N"
    r"|(?:almenos)?(?:una|alguna|cualquiera)(?:estas|siguientes)*:?N(?:[,;]N)*(?:,?[ou]N|[ye]N)?)\.?"
)
_UNA_DE_RE = re.compile(r"(?<!cada )\b(?:una|alguna|cualquiera)(?: de\b|:)")
_SUMA_RE = re.compile(r"\b(?:y|e|ademas|asi como|junto con)\b")
#: Lo que pide una norma solo a veces, o solo la puntúa.
_SEGUN_EL_CASO_RE = re.compile(r"\b(?:lotes?|valora\w*|su caso|opcional\w*|preferi\w*)\b")
#: La que se da en lugar de la anterior: «… o EMAS», «ISO 14001 (EMAS)».
_O_BIEN_RE = re.compile(rf"\b[ou]\b(?:[\s(-]|\b{_RELLENO})*$")
_EMAS_EN_VEZ_RE = re.compile(
    rf"\b14001(?::{_ANIO})?(?: o equivalente)?\s*"
    r"(?:[(/]\s*(?P<una>emas)\b|,\s*(?P<otra>emas)\s+o\b)"
)


class Norma(NamedTuple):
    clave: str
    #: Categoría del ENS (1 básica, 3 alta), o ``None`` si no se dice.
    nivel: int | None = None

    def __str__(self) -> str:
        return f"{self.clave} de categoría {NIVELES_ENS[self.nivel]}" if self.nivel else self.clave


def niveles_ens(texto: str) -> list[int]:
    """Las categorías que nombra un texto ya plegado, en su orden."""
    nombradas = " ".join(_NIVEL_RE.findall(texto))
    return [_NIVEL[raiz] for raiz in re.findall("|".join(_NIVEL), nombradas)]


def _categoria_que_basta(texto: str) -> int | None:
    """De «medio o alto», la menor. Si no se elige («alta (disponibilidad media)»), la mayor."""
    citas = list(_NIVEL_RE.finditer(texto))
    if not citas:
        return None
    eligen = all(re.match(r"\W*[ou]\b", texto[a.end() : b.end()]) for a, b in pairwise(citas))
    return (min if eligen else max)(niveles_ens(texto))


@_recordar
def _citas(texto: str) -> list[tuple[int, int, str]]:
    """Dónde empieza y acaba cada norma de un texto ya plegado, y su clave."""
    return sorted(
        [
            *(
                (cita.start() + numero.start(), cita.start() + numero.end(), f"ISO {numero[0]}")
                for cita in _ISO_RE.finditer(texto)
                for numero in re.finditer(_NUMERO, cita[0])
            ),
            *((cita.start(), cita.end(), ENS) for cita in _ENS_RE.finditer(texto)),
            *(
                (cita.start(), cita.end(), " ".join(re.findall(r"[a-z]{3,}|\d+", cita[0])).upper())
                for cita in _OTRA_RE.finditer(texto)
            ),
        ]
    )


@_recordar
def _en_vez_de(texto: str) -> Mapping[str, set[str]]:
    """Cada norma que pide un texto ya plegado, con las que valen en su lugar.

    Solo aparta EMAS, UNE y PECAL («ISO 14001 o EMAS»): entre dos ISO decide ``basta_una``.
    """
    emas = {cita.start(cita.lastgroup or 0) for cita in _EMAS_EN_VEZ_RE.finditer(texto)}
    pide: dict[str, set[str]] = {}
    anterior = ""
    for inicio, _, clave in _citas(texto):
        otra = clave != ENS and not clave.startswith("ISO ")
        if otra and anterior and (inicio in emas or _O_BIEN_RE.search(texto, 0, inicio)):
            pide[anterior].add(clave)
        else:
            anterior = clave
            pide.setdefault(clave, set())
    return pide


@_recordar
def normas_de(nombre: str) -> tuple[Norma, ...]:
    """Las normas que pide ``nombre``, sin repetir y en su orden."""
    texto = plegar(nombre)
    return tuple(
        Norma(clave, _categoria_que_basta(texto) if clave == ENS else None)
        for clave in _en_vez_de(texto)
    )


def norma_de(nombre: str) -> Norma | None:
    """La norma que nombra ``nombre``; ``None`` si no nombra ninguna o nombra varias."""
    normas = normas_de(nombre)
    return normas[0] if len(normas) == 1 else None


@_recordar
def basta_una(exigida: str) -> bool | None:
    """¿Deja elegir entre las varias normas que pide? ``None``: no queda claro.

    «ISO 9001 o 14001», sí; «ISO 9001 y 14001», no. «ENS / ISO 27001», una lista con
    comas («ISO 9001, 14001 o EMAS») o «ISO 9001 y 14001 o ENS» se leen de dos maneras.
    El sí hace cumplir con una sola: solo se da si se entiende el requisito entero.
    """
    texto = plegar(exigida).replace("y/o", "o").replace("seguridad (ens)", "seguridad")
    una_de = _UNA_DE_RE.search(texto)
    for inicio, fin, _ in reversed(_citas(texto)):
        texto = f"{texto[:inicio]} N {texto[fin:]}"
    texto = _SOBRA_RE.sub(" ", texto)
    if _A_ELEGIR_RE.fullmatch("".join(texto.split())):
        return True
    entre, detras = texto[texto.index("N") : texto.rindex("N")], texto[texto.rindex("N") + 1 :]
    if (
        una_de
        or _SEGUN_EL_CASO_RE.search(texto)
        or re.search(r"\b[ou]\b|/", entre)
        or re.match(r"\s*[ou]\b", detras)
    ):
        return None
    return False if _SUMA_RE.search(entre) else None


@_recordar
def _acredita(declarada: str) -> Mapping[str, int]:
    """Cada norma que nombra ``declarada``, con su categoría del ENS (0 si no la dice)."""
    niveles = {norma.clave: norma.nivel or 0 for norma in normas_de(declarada)}
    return {clave: niveles.get(clave, 0) for *_, clave in _citas(plegar(declarada))}


def sin_acreditar(exigida: str, declaradas: Iterable[str]) -> list[Norma]:
    """Las normas que pide ``exigida`` y no acredita ninguna de ``declaradas``.

    Una categoría del ENS sin decir no acredita la que se pide. Si el pliego deja
    elegir, con una no falta ninguna.
    """
    pide = normas_de(exigida)
    if not pide:
        return []
    en_vez = _en_vez_de(plegar(exigida))
    tiene = [_acredita(declarada) for declarada in declaradas]
    faltan = [
        norma
        for norma in pide
        if all(
            suyas.get(norma.clave, -1) < (norma.nivel or 0)
            and en_vez[norma.clave].isdisjoint(suyas)
            for suyas in tiene
        )
    ]
    if faltan and len(faltan) < len(pide) and basta_una(exigida):
        return []
    return faltan


def categoria_en_duda(exigida: str, declaradas: list[str]) -> bool:
    """¿Hay un ENS declarado del que no se sabe si llega a la categoría que se pide?

    El que no dice la suya, o el que llega solo a una de las que nombra el pliego («ENS
    nivel medio en el lote 1 y nivel alto en el lote 2»). Si además falta otra norma
    obligatoria no hay duda: no se cumple.
    """
    faltan = {norma.clave for norma in sin_acreditar(exigida, declaradas)}
    if ENS not in faltan or (faltan != {ENS} and basta_una(exigida) is False):
        return False
    menor = min(niveles_ens(plegar(exigida)), default=0)
    return any(
        suya.clave == ENS and (suya.nivel is None or suya.nivel >= menor)
        for declarada in declaradas
        for suya in normas_de(declarada)
    )


def misma_norma(declarada: str, exigida: str) -> bool:
    """¿Acredita ``declarada`` ella sola lo que pide ``exigida``, con su categoría?"""
    return bool(normas_de(exigida)) and not sin_acreditar(exigida, [declarada])
