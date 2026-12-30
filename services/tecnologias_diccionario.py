"""El diccionario de tecnologías vigente (C5.6, D28).

`config/keywords.py` era **código**: añadir «SAP BTP» exigía commit, revisión,
merge y despliegue, para una lista de palabras que decide qué ve el producto
entero. Ahora la fuente es `tecnologias_keywords` (v126) y la semilla es el
respaldo.

Las tres reglas del módulo
--------------------------
1. **La tabla manda; la semilla es el suelo.** Si la tabla está vacía o no se
   puede leer, se usa `config/keywords.py`. Un entorno nuevo, un test o una BD
   caída siguen teniendo diccionario: quedarse sin él no degradaría el filtro,
   lo apagaría — y un filtro apagado no descarta nada, mete el censo entero.
   Los términos que añade `services.tecnologias_auto` (`origen='auto'`) no
   cuentan como «la tabla tiene filas»: se suman a lo que mande.
2. **La versión es el hash del contenido**, no un contador. Dos filas ingeridas
   con el mismo `filter_version` se filtraron con el mismo diccionario, viniera
   de donde viniera.
3. **Lo derivado se memoiza por versión**, no por tiempo. Los patrones
   compilados son caros y el diccionario cambia poco; atarlos a la versión hace
   que un cambio los invalide exactamente cuando toca, sin TTL que adivinar.

Sobre la caché y su ventana
---------------------------
El diccionario se releé como mucho cada `TTL_SEGUNDOS`. Es el precio de no ir a
la base de datos en cada texto que se filtra —el scraper llama a esto cientos de
miles de veces por pasada—, y significa que una edición desde `/ops` tarda hasta
un minuto en verse en todos los procesos. Un minuto de desfase en una lista de
palabras es aceptable; una consulta por documento no lo es.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import unicodedata
from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING, Any

from config import CPV_PREFIXES_UNIVERSO
from observability.logging import get_logger

if TYPE_CHECKING:
    from db.repositories.tecnologias_keywords import Apagado

log = get_logger(__name__)

#: Cuánto se conserva el diccionario leído antes de volver a preguntar.
TTL_SEGUNDOS = 60.0

_lock = threading.Lock()
_cache: dict[str, Any] = {
    "diccionario": None,
    "version": None,
    "leido_en": 0.0,
    #: `(tecnologia, keyword)` de `origen='auto'`, para :func:`sin_automaticos`.
    "automaticos": frozenset(),
    #: Lo puesto a mano, sin restar las palabras apagadas, y cuáles son estas.
    "completo": {},
    "apagados": {},
}
_patrones_cache: dict[str, dict[str, re.Pattern[str]]] = {}


def semilla() -> dict[str, list[str]]:
    """El diccionario de `config/keywords.py`, que sigue siendo el respaldo."""
    from config.keywords import TECHNOLOGY_KEYWORDS

    return {tec: list(kws) for tec, kws in TECHNOLOGY_KEYWORDS.items()}


def _hash_de(diccionario: dict[str, list[str]]) -> str:
    """Hash canónico del contenido. Misma forma que `scraper/lineage.py`.

    Entra también la versión del matcher (`config.keywords.VERSION_MATCHER`):
    el mismo diccionario casado sin tildes ni plurales y casado con ellos no
    filtra lo mismo, y `filter_version` existe para poder distinguirlo. Se lee
    del módulo en cada llamada, no al importar, para que un cambio se note.
    """
    import config.keywords as keywords_mod

    canonical: dict[str, object] = {
        tecnologia: sorted({kw.casefold() for kw in keywords})
        for tecnologia, keywords in sorted(diccionario.items())
    }
    # El universo CPV de ingesta (48/72; la 32 desde 2026-10-30): con otro
    # universo, las mismas keywords no dejan entrar lo mismo.
    canonical["__universo__"] = {"cpv_ti": sorted(CPV_PREFIXES_UNIVERSO), "version": 1}
    canonical["__matcher__"] = keywords_mod.VERSION_MATCHER
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "keywords-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _leer() -> tuple[dict[str, list[str]], str]:
    from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository

    repo = TecnologiasKeywordsRepository()
    automaticos: dict[str, list[str]] = {}
    apagados: dict[tuple[str, str], Apagado] = {}
    retiradas: set[tuple[str, str]] = set()
    try:
        de_bd = repo.diccionario_activo()
        automaticos = repo.terminos_automaticos()
        apagados = repo.apagados()
        retiradas = repo.retiradas()
    except Exception:
        # Caer a la semilla es la degradación correcta: que una BD caída deje el
        # filtro sin diccionario sería peor que servir uno de hace un minuto.
        #
        # Pero se registra AQUÍ y no solo en el repositorio, porque la
        # consecuencia se decide aquí: con la semilla, `filter_version` vuelve a
        # ser el hash del código y las filas que se ingieran mientras tanto
        # quedan marcadas con un linaje que no es el vigente. Sin esta traza,
        # una BD caída y un diccionario que no se ha tocado se ven igual.
        log.warning("tecnologias_diccionario_desde_semilla", exc_info=True)
        de_bd = {}
    # La tabla ya viene sin lo retirado a mano; de la semilla hay que quitarlo.
    completo = de_bd or _sin(semilla(), retiradas)
    _cache["completo"], _cache["apagados"] = completo, apagados
    efectivo = _sin(completo, {clave for clave, donde in apagados.items() if donde == "todo"})
    # Los automáticos se suman a lo que mande, tabla o semilla; nunca lo sustituyen.
    # Uno que la semilla ya trae no es automático: lo puso alguien en el código.
    anadidos: set[tuple[str, str]] = set()
    for tecnologia, keywords in automaticos.items():
        actuales = efectivo.setdefault(tecnologia, [])
        ya = {kw.lower() for kw in actuales}
        nuevos = [kw for kw in keywords if kw.lower() not in ya]
        actuales += nuevos
        anadidos |= {(tecnologia, kw.lower()) for kw in nuevos}
    _cache["automaticos"] = anadidos
    return efectivo, _hash_de(efectivo)


def _sin(
    diccionario: dict[str, list[str]], fuera: AbstractSet[tuple[str, str]]
) -> dict[str, list[str]]:
    """Una copia sin las palabras de ``fuera`` ni las tecnologías que se queden sin ninguna."""
    quedan = {
        tec: [kw for kw in kws if (tec, kw.lower()) not in fuera]
        for tec, kws in diccionario.items()
    }
    return {tec: kws for tec, kws in quedan.items() if kws}


def apagados() -> dict[tuple[str, str], Apagado]:
    """Las palabras de serie que ``services.tecnologias_auto`` ha apagado, y dónde."""
    vigente()
    return dict(_cache["apagados"])


def con_apagados() -> dict[str, list[str]]:
    """Las palabras puestas a mano, también las apagadas: con esto se sigue midiendo a todas."""
    vigente()
    completo = {tec: list(kws) for tec, kws in _cache["completo"].items()}
    for tec, kw in _cache["apagados"]:
        if kw not in {k.lower() for k in completo.get(tec, ())}:
            completo.setdefault(tec, []).append(kw)
    return completo


def sin_automaticos(coincidencias: dict[str, list[str]]) -> dict[str, list[str]]:
    """La salida de :func:`matches_technology` sin los términos añadidos solos.

    La puerta la usa cuando el CPV dice que el aviso es de otra cosa: un término
    que nadie ha mirado puede etiquetar un contrato de TI, no meter uno que no lo
    es (su precisión se midió solo sobre lo que ya había entrado).
    """
    return _sin(coincidencias, _cache["automaticos"])


def vigente(*, forzar: bool = False) -> tuple[dict[str, list[str]], str]:
    """`(diccionario, version)` efectivos, con caché de `TTL_SEGUNDOS`."""
    ahora = time.monotonic()
    with _lock:
        fresco = (
            _cache["diccionario"] is not None and (ahora - float(_cache["leido_en"])) < TTL_SEGUNDOS
        )
        if fresco and not forzar:
            diccionario = _cache["diccionario"]
            assert isinstance(diccionario, dict)
            return diccionario, str(_cache["version"])
    diccionario, version = _leer()
    with _lock:
        _cache.update({"diccionario": diccionario, "version": version, "leido_en": ahora})
    return diccionario, version


def version(*, automaticos: bool = True) -> str:
    """Hash del diccionario vigente. Es lo que `filter_version` publica."""
    return (vigente() if automaticos else vigente_sin_automaticos())[1]


def vigente_sin_automaticos() -> tuple[dict[str, list[str]], str]:
    """`(diccionario, version)` sin los términos añadidos solos: el de los pliegos.

    La precisión de esos términos se midió en títulos, así que no puntúan el
    texto de un pliego; y su versión no cambia con cada alta o retirada, que si
    no obligaría a volver a puntuar todos los pliegos cada semana para nada.
    Tampoco lleva las palabras apagadas: apagar una sí vuelve a puntuar aquellos
    donde sale (`tecnologias_auto._heredar_senal`). Sin unos ni otras es lo mismo que `vigente`.
    """
    diccionario, ver = vigente()
    fuera = _cache["automaticos"] | _cache["apagados"].keys()
    if not fuera:
        return diccionario, ver
    base = _sin(diccionario, fuera)
    return base, _hash_de(base)


def patrones(*, automaticos: bool = True) -> dict[str, re.Pattern[str]]:
    """`{tecnologia: regex}` con límites de palabra, memoizado por versión.

    El límite de palabra es el mismo criterio de siempre —sin él, «sap» casa
    dentro de «desaparecer»— pero lo aplica `config.keywords.patron_de_keywords`,
    que además sabe qué hacer con los términos que no empiezan por letra: con el
    `\b(...)\b` de antes, `.net` no podía casar nunca. La memoización va por
    versión y no por tiempo
    porque compilar doscientos patrones en cada texto sería el coste dominante
    del filtro, y porque así un cambio del diccionario los invalida exactamente
    cuando cambia y no un minuto después.

    Con `automaticos=False`, los de :func:`vigente_sin_automaticos`.
    """
    diccionario, ver = vigente() if automaticos else vigente_sin_automaticos()
    cacheado = _patrones_cache.get(ver)
    if cacheado is not None:
        return cacheado
    from config.keywords import patron_de_keywords

    compilados = {
        tec: patron_de_keywords(keywords) for tec, keywords in diccionario.items() if keywords
    }
    with _lock:
        # Solo se guardan las dos últimas (con y sin automáticos): el diccionario
        # cambia poco y guardar el histórico haría crecer el proceso sin que
        # nadie lo mire.
        while len(_patrones_cache) >= 2:
            _patrones_cache.pop(next(iter(_patrones_cache)))
        _patrones_cache[ver] = compilados
    return compilados


def matches_technology(
    *texts: str | None,
) -> tuple[bool, dict[str, list[str]]]:
    """Comprueba si alguno de los textos contiene keywords de cualquier tecnología.

    El patrón de cada tecnología decide **si** casa (una pasada por label); las
    keywords que se devuelven son todas las que aparecen, en la forma del
    diccionario (:func:`config.keywords.keywords_presentes`), y no el trozo de
    texto casado: «FIREWALLS» devuelve `firewall`, y «SAP FI/CO» devuelve
    `sap` y `sap fi/co`.

    Vive aquí y no en `scraper/filters.py` (que lo reexporta) porque solo lee
    este diccionario, y `services/` también lo usa: `services` no importa de
    `scraper`.

    El texto extraído de un PDF llega a menudo en NFD («o» + tilde aparte) y el
    patrón compila cada letra precompuesta: por eso se normaliza a NFC.

    Returns:
        (coincide, {tecnología: [keywords_encontradas]})
    """
    from config.keywords import keywords_presentes

    textos = [unicodedata.normalize("NFC", t) for t in texts if t]
    if not textos:
        return False, {}
    keywords = vigente()[0]
    result: dict[str, list[str]] = {}
    for tech, pattern in patrones().items():
        if not any(pattern.search(t) for t in textos):
            continue
        found = keywords_presentes(textos, keywords.get(tech, ()))
        if found:
            result[tech] = found
    return bool(result), result


def invalidar() -> None:
    """Olvida lo cacheado. La llama quien acaba de escribir en la tabla."""
    with _lock:
        _cache.update({"diccionario": None, "version": None, "leido_en": 0.0})
        _patrones_cache.clear()


def sembrar_desde_semilla() -> int:
    """Vuelca en la tabla las keywords de la semilla que falten. Idempotente.

    No vive en la migración a propósito: meter las ~200 keywords allí congelaría
    en el historial de esquema una copia que envejece sola —la semilla cambia
    con el código y la migración no se vuelve a ejecutar—. Esto se puede repetir
    tras cada cambio de la semilla.
    """
    from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository

    insertadas = TecnologiasKeywordsRepository().sembrar(semilla())
    invalidar()
    return insertadas


def asegurar_copia_editable() -> int:
    """Siembra la tabla si todavía manda la semilla. Antes de escribir a mano.

    La primera fila activa puesta a mano sustituye a la semilla entera, y una
    basta: recuperar un término automático retirado dejaba el diccionario en esa
    sola palabra, y la ingesta siguiente lo descartaba casi todo.
    """
    from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository

    if TecnologiasKeywordsRepository().diccionario_activo():
        return 0
    return sembrar_desde_semilla()
