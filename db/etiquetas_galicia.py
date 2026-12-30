"""Filas de ``galicia_rss`` guardadas con varias etiquetas del feed en un solo campo.

El lector no reconocía «Órgano de contratación:» ni «Sistema de contratación:»
como etiquetas, y ``estado`` y ``organo_contratacion`` se quedaban con todo lo que
venía detrás. El RSS no vuelve a servir lo ya leído, así que lo guardado se corrige
aquí. Lo corre ``scheduler/reprocesos.py``.
"""

from __future__ import annotations

from db.connection import connect

__all__ = ["corregir"]

# `organo_id` a NULL: el resolutor de órganos asigna el bueno por el nombre ya limpio.
# El `estado` que no empieza por «EN CURSO» se dedujo de una palabra de otra etiqueta.
_SQL_CORREGIR = (
    "UPDATE licitaciones SET "
    "  organo_contratacion = btrim(split_part(organo_contratacion, 'Sistema de contratación:', 1)), "
    "  estado = CASE WHEN starts_with(estado, 'EN CURSO ') THEN 'PUB' END, "
    "  organo_id = NULL "
    "WHERE fuente = 'galicia_rss' "
    "  AND strpos(organo_contratacion, 'Sistema de contratación:') > 0"
)


def corregir() -> int:
    """Deja solo el órgano y el estado. Devuelve las licitaciones corregidas."""
    with connect() as c:
        return int(c.execute(_SQL_CORREGIR).rowcount)
