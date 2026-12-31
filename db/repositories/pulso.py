"""Los movimientos de cada oportunidad, para el pulso de Equipo.

Un movimiento es algo que alguien hizo: una línea del ledger, un comentario o
una tarea creada o terminada. No es ``pursuits.updated_at``, que también cambia
al recalcular la próxima acción.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows

#: Techo de movimientos de una ventana. Sobra para el máximo de abiertas que se
#: leen; solo evita que un alta masiva por API devuelva miles de filas.
MAX_MOVIMIENTOS = 5000


class MovimientoRow(TypedDict):
    pursuit_id: int
    #: ``event_type`` del ledger, o ``comentario``, ``tarea_creada`` y ``tarea_hecha``.
    tipo: str
    #: ``None`` en las tareas: la fila no guarda quién las tocó.
    actor_user_id: int | None
    actor: str | None
    payload_json: str | None
    #: Título de la tarea.
    detalle: str | None
    created_at: str


# Texto ISO en UTC en las tres tablas (v151, v152): se comparan como texto.
# `checklist_evaluated` lo escribe abrir la pestaña Decisión: mirar no es mover.
_MOVIMIENTOS = (
    "SELECT e.pursuit_id, e.event_type AS tipo, e.actor_user_id, e.payload_json, "
    "       NULL::text AS detalle, e.created_at "
    "FROM pursuit_events e WHERE e.organization_id = %(org)s AND e.pursuit_id = ANY(%(ids)s) "
    "AND e.event_type <> 'checklist_evaluated' "
    "UNION ALL "
    "SELECT c.pursuit_id, 'comentario', c.author_user_id, NULL, NULL, c.created_at "
    "FROM pursuit_comments c WHERE c.organization_id = %(org)s AND c.pursuit_id = ANY(%(ids)s) "
    "AND c.deleted_at IS NULL "
    "UNION ALL "
    "SELECT t.pursuit_id, 'tarea_creada', NULL, NULL, t.titulo, t.created_at "
    "FROM pursuit_tasks t WHERE t.organization_id = %(org)s AND t.pursuit_id = ANY(%(ids)s) "
    "AND t.deleted_at IS NULL "
    "UNION ALL "
    "SELECT t.pursuit_id, 'tarea_hecha', NULL, NULL, t.titulo, t.updated_at "
    "FROM pursuit_tasks t WHERE t.organization_id = %(org)s AND t.pursuit_id = ANY(%(ids)s) "
    "AND t.deleted_at IS NULL AND t.estado = 'hecha'"
)


def movimientos(
    organization_id: int, pursuit_ids: Sequence[int], *, desde_iso: str
) -> tuple[list[MovimientoRow], dict[int, str]]:
    """Los movimientos desde ``desde_iso`` y, por oportunidad, el instante del último de todos."""
    if not pursuit_ids:
        return [], {}
    params = {"org": organization_id, "ids": list(pursuit_ids), "desde": desde_iso}
    with connect_read() as conn:
        ultimos = conn.execute(
            f"SELECT m.pursuit_id, MAX(m.created_at) FROM ({_MOVIMIENTOS}) m GROUP BY m.pursuit_id",
            params,
        ).fetchall()
        cur = conn.execute(
            "SELECT m.*, u.display_name AS actor "
            f"FROM ({_MOVIMIENTOS}) m LEFT JOIN users u ON u.id = m.actor_user_id "
            "WHERE m.created_at >= %(desde)s ORDER BY m.created_at DESC "
            f"LIMIT {MAX_MOVIMIENTOS}",
            params,
        )
        filas = typed_rows(MovimientoRow, rows_to_dicts(cur))
    return filas, {int(pursuit_id): str(ultimo) for pursuit_id, ultimo in ultimos}
