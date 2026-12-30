"""Ministerio y sector de un organismo comprador, desde su jerarquía publicada.

PLACSP publica de quién cuelga cada organismo (``ParentLocatedParty``) y a qué se
dedica (``ActivityCode``); PSCP, su departamento y su ámbito. Aquí se decide qué
significa eso. La cadena va **de abajo arriba**: el superior inmediato primero.

La actividad sola no basta: un ayuntamiento declara diez a la vez. Pero si declara
una concreta, sabe más que su jerarquía: el servicio de empleo de Extremadura cuelga
de Educación. Varios códigos sin nombre ni jerarquía que aclaren dejan el sector en
``None``: sin clasificar es distinto de clasificado mal.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from shared.texto import sin_tildes

#: Cambios de nombre del mismo ministerio. Uno nuevo se guarda tal cual.
_ALIAS_MINISTERIO = {"ministerio de hacienda y funcion publica": "Ministerio de Hacienda"}

#: Lista oficial ``ContractingAuthorityActivityCode-2.10``.
_SECTOR_POR_ACTIVIDAD = {
    1: "administracion_general",
    2: "defensa",
    3: "seguridad",
    4: "economia",
    5: "medio_ambiente",
    6: "vivienda",
    7: "sanidad",
    8: "cultura",
    9: "educacion",
    10: "proteccion_social",
    101: "transporte",
    102: "energia",
    103: "energia",
    104: "energia",
    105: "transporte",
    106: "correos",
    107: "energia",
    108: "transporte",
    109: "transporte",
    110: "agua",
}
SECTORES: tuple[str, ...] = tuple(dict.fromkeys(_SECTOR_POR_ACTIVIDAD.values()))

_SANIDAD_RE = re.compile(
    r"\b(?:salud|sanidad|sanitari[oa]?s?|salut|sanitat|hospital(?:es|s|ari[oa]?s?)?"
    r"|osakidetza|osasunbidea)\b"
)
_EDUCACION_RE = re.compile(
    r"\b(?:universidad|universidades|universitat|universitats|unibertsitatea"
    r"|educacion|educacio|ensenanza)\b"
)
#: Departamentos que juntan investigación y universidades: de ellos cuelgan centros
#: que no son educación (el CSIC, los institutos de «Recerca i Universitats»).
_NODO_SIN_SECTOR_RE = re.compile(
    r"ministerio\b(?! de sanidad$)|departament de recerca i universitats$"
)
_NOMBRE_LOCAL_RE = re.compile(r"(?:ayuntamiento|ajuntament|alcaldia)\b")


def _plegado(texto: str) -> str:
    return sin_tildes(texto).lower()


def ministerio_de(cadena: Sequence[str]) -> str | None:
    """El ministerio del que cuelga: el nodo más alto que lo es."""
    for nodo in reversed(cadena):
        plegado = _plegado(nodo)
        if plegado.startswith("ministerio"):
            return _ALIAS_MINISTERIO.get(plegado, nodo)
    return None


def _es_local(nombre: str, cadena: Sequence[str]) -> bool:
    return bool(_NOMBRE_LOCAL_RE.match(_plegado(nombre))) or any(
        _plegado(nodo) == "entidades locales" for nodo in cadena
    )


def _sector_por_palabra(textos: Sequence[str]) -> str | None:
    texto = " | ".join(t for t in map(_plegado, textos) if not _NODO_SIN_SECTOR_RE.match(t))
    texto = texto.replace("seguridad y salud", "")
    if _SANIDAD_RE.search(texto):
        return "sanidad"
    return "educacion" if _EDUCACION_RE.search(texto) else None


def sector_de(nombre: str, cadena: Sequence[str], actividades: Sequence[int]) -> str | None:
    """El sector del organismo, o ``None`` si lo publicado no lo aclara.

    Manda lo más concreto: su nombre, luego la única actividad que declara, luego
    de quién cuelga y, al final, «servicios generales».
    """
    if ministerio_de(cadena) == "Ministerio de Defensa":
        return "defensa"
    unica = _SECTOR_POR_ACTIVIDAD.get(actividades[0]) if len(actividades) == 1 else None
    # Un municipio puede llamarse «Hospital de Órbigo» y además hace de todo.
    if _es_local(nombre, cadena):
        return unica
    # (1, 9) es como se declara la investigación: una universidad ya sale por su nombre.
    concretas = [] if set(actividades) == {1, 9} else [a for a in actividades if a != 1]
    concreta = _SECTOR_POR_ACTIVIDAD.get(concretas[0]) if len(concretas) == 1 else None
    return _sector_por_palabra([nombre]) or concreta or _sector_por_palabra(cadena) or unica
