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

_SQL_BORRAR_ORGANOS = (
    "DELETE FROM organos o WHERE strpos(o.nombre_canonico, 'Sistema de contratación:') > 0 "
    "AND NOT EXISTS (SELECT 1 FROM licitaciones l WHERE l.organo_id = o.organo_id) "
    "AND NOT EXISTS (SELECT 1 FROM cuenta_organos c WHERE c.organo_id = o.organo_id) "
    "AND NOT EXISTS (SELECT 1 FROM cuentas_objetivo c WHERE c.organo_id = o.organo_id)"
)


def corregir() -> tuple[int, int]:
    """Deja solo el órgano y el estado. Devuelve (licitaciones, órganos retirados)."""
    with connect() as c:
        licitaciones = c.execute(_SQL_CORREGIR).rowcount
        organos = c.execute(_SQL_BORRAR_ORGANOS).rowcount
        return int(licitaciones), int(organos)
