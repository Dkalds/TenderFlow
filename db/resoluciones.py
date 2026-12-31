"""Listado de ``resoluciones_recurso``, para la ruta deprecada que aún la lee.

El conector del TACRC se retiró el 2026-12-31 y la tabla ya no recibe filas. Este
módulo se borra con ``GET /api/v1/resoluciones``
(``docs/rfc/2026-12-31-rfc-retirada-tacrc.md``).
"""

from __future__ import annotations

from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows


class ResolucionListada(TypedDict):
    """Una resolución, con el título de su licitación."""

    id: int
    tribunal: str
    numero_resolucion: str
    numero_recurso: str | None
    fecha: str | None
    expediente: str | None
    organo: str | None
    sentido: str | None
    url_pdf: str | None
    resumen: str | None
    licitacion_id: str | None
    licitacion_titulo: str | None


def listar_resoluciones(
    *,
    organo: str | None = None,
    sentido: str | None = None,
    desde: str | None = None,
    licitacion_id: str | None = None,
    limit: int = 100,
) -> list[ResolucionListada]:
    """Listado filtrable de resoluciones, de la más reciente a la más antigua."""
    sql = (
        "SELECT r.id, r.tribunal, r.numero_resolucion, r.numero_recurso, r.fecha, "
        "       r.expediente, r.organo, r.sentido, r.url_pdf, r.resumen, "
        "       r.licitacion_id, l.titulo AS licitacion_titulo "
        "FROM resoluciones_recurso r "
        "LEFT JOIN licitaciones l ON l.id_externo = r.licitacion_id "
        "WHERE 1=1"
    )
    params: list[object] = []
    if organo:
        sql += " AND r.organo LIKE %s"
        params.append(f"%{organo}%")
    if sentido:
        sql += " AND r.sentido = %s"
        params.append(sentido)
    if desde:
        sql += " AND r.fecha >= %s"
        params.append(desde)
    if licitacion_id:
        sql += " AND r.licitacion_id = %s"
        params.append(licitacion_id)
    sql += " ORDER BY r.fecha DESC, r.numero_resolucion DESC LIMIT %s"
    params.append(max(1, min(int(limit), 500)))
    with connect_read() as c:
        return typed_rows(ResolucionListada, rows_to_dicts(c.execute(sql, params)))
