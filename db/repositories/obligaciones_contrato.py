"""Escritura de las obligaciones de un contrato ganado, en una sola transacción.

Cada cambio escribe en dos sitios: su evento en ``pursuit_events`` y la tarea de
la próxima revisión en ``pursuit_tasks``. Por separado, dos personas que fechan a
la vez la misma obligación crean cada una su tarea, el ledger solo enlaza la
última y la otra se queda en la agenda sin nadie que la pueda cerrar desde el
contrato. Aquí las dos escrituras van juntas y con la oportunidad bloqueada.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from db.connection import _PgConnAdapter
from db.database import connect, now_utc_iso
from db.repositories.pursuit_tasks import (
    MAX_TITULO,
    adoptar_accion_manual,
    derivar_next_action,
)
from db.repositories.pursuits import ObligacionEventRow, PursuitRepository


class CambioObligaciones:
    """Lo que se puede hacer dentro de :func:`cambio_en_exclusiva`."""

    def __init__(
        self, conn: _PgConnAdapter, *, organization_id: int, pursuit_id: int, actor_user_id: int
    ) -> None:
        self._conn = conn
        self._organization_id = organization_id
        self._pursuit_id = pursuit_id
        self._actor_user_id = actor_user_id
        #: Si cambió alguna tarea. Sin eso no hay nada que derivar, y hacerlo
        #: borraría una próxima acción escrita a mano.
        self.toco_tareas = False

    def eventos(self) -> list[ObligacionEventRow]:
        """Los del contrato hasta ahora: nadie puede añadir otro hasta terminar."""
        return PursuitRepository().obligacion_events(
            self._organization_id, self._pursuit_id, conn=self._conn
        )

    def anotar(self, payload: Mapping[str, object], *, tarea_id: int | None = None) -> None:
        """Añade un evento. Sin ``UPDATE``: el ledger es append-only.

        ``tarea_id`` va también en la clave de idempotencia: es lo que deja a la
        agenda reconocer la tarea por el índice único, sin leer el JSON.
        """
        PursuitRepository._append_event(
            self._conn,
            pursuit_id=self._pursuit_id,
            organization_id=self._organization_id,
            event_type=PursuitRepository.OBLIGACION_EVENT_TYPE,
            actor_user_id=self._actor_user_id,
            payload=payload if tarea_id is None else {**payload, "tarea_id": tarea_id},
            idempotency_key=(
                f"{PursuitRepository.OBLIGACION_TAREA_PREFIJO}{tarea_id}"
                if tarea_id is not None
                else None
            ),
            created_at=now_utc_iso(),
        )

    def crear_tarea(self, titulo: str, *, vence: str, responsable_user_id: int | None) -> int:
        # Si ya se cerró una tarea aquí, ``next_action`` es su título y no algo escrito a mano.
        if not self.toco_tareas:
            adoptar_accion_manual(
                self._conn, self._organization_id, self._pursuit_id, titulo_nuevo=titulo
            )
        ahora = now_utc_iso()
        fila = self._conn.execute(
            "INSERT INTO pursuit_tasks "
            "(pursuit_id, organization_id, titulo, responsable_user_id, vence, "
            " estado, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'pendiente', %s, %s) RETURNING id",
            (
                self._pursuit_id,
                self._organization_id,
                titulo[:MAX_TITULO],
                responsable_user_id,
                vence,
                ahora,
                ahora,
            ),
        ).fetchone()
        assert fila is not None  # Un INSERT … RETURNING siempre devuelve su fila.
        self.toco_tareas = True
        return int(fila[0])

    def mover_tarea(self, tarea_id: int, *, vence: str, responsable_user_id: int | None) -> bool:
        """Cambia fecha y persona si la tarea sigue abierta. ``False`` si ya no lo está."""
        cur = self._conn.execute(
            "UPDATE pursuit_tasks SET vence = %s, responsable_user_id = %s, updated_at = %s "
            "WHERE id = %s AND pursuit_id = %s AND organization_id = %s "
            "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL",
            (
                vence,
                responsable_user_id,
                now_utc_iso(),
                tarea_id,
                self._pursuit_id,
                self._organization_id,
            ),
        )
        movida = bool(cur.rowcount)
        self.toco_tareas |= movida
        return movida

    def cerrar_tarea(self, tarea_id: int) -> None:
        """La da por hecha, si seguía abierta."""
        cur = self._conn.execute(
            "UPDATE pursuit_tasks SET estado = 'hecha', updated_at = %s "
            "WHERE id = %s AND pursuit_id = %s AND organization_id = %s "
            "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL",
            (now_utc_iso(), tarea_id, self._pursuit_id, self._organization_id),
        )
        self.toco_tareas |= bool(cur.rowcount)

    def borrar_tarea(self, tarea_id: int) -> None:
        """Borrado lógico, si seguía abierta: una hecha es historial del equipo."""
        cur = self._conn.execute(
            "UPDATE pursuit_tasks SET deleted_at = now() "
            "WHERE id = %s AND pursuit_id = %s AND organization_id = %s "
            "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL",
            (tarea_id, self._pursuit_id, self._organization_id),
        )
        self.toco_tareas |= bool(cur.rowcount)


@contextmanager
def cambio_en_exclusiva(
    *, organization_id: int, pursuit_id: int, actor_user_id: int
) -> Iterator[CambioObligaciones]:
    """Una transacción con la oportunidad bloqueada: todo lo de dentro, o nada.

    El segundo que llega espera aquí y lee ya lo que escribió el primero.
    ``NO KEY`` porque basta para eso y deja insertar comentarios o tareas, que
    solo comprueban que la oportunidad existe. Dentro no se abre otra conexión, y
    ``next_action`` se deriva al salir, en la misma transacción.
    """
    with connect() as conn:
        conn.execute(
            "SELECT 1 FROM pursuits WHERE id = %s AND organization_id = %s FOR NO KEY UPDATE",
            (pursuit_id, organization_id),
        )
        cambio = CambioObligaciones(
            conn,
            organization_id=organization_id,
            pursuit_id=pursuit_id,
            actor_user_id=actor_user_id,
        )
        yield cambio
        if cambio.toco_tareas:
            derivar_next_action(conn, organization_id, pursuit_id)
