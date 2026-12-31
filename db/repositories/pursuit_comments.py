"""Persistencia del hilo de comentarios de cada oportunidad (``pursuit_comments``)."""

from __future__ import annotations

from typing import TypedDict

from db.connection import _PgConnAdapter
from db.database import connect, connect_read, now_utc_iso
from db.notifications import quitar_extracto_de_mencion
from db.repositories.base import rows_to_dicts, typed_rows
from observability.logging import get_logger

log = get_logger(__name__)


class ComentarioRow(TypedDict):
    """Una fila de ``_COMMENT_SELECT`` (``created_at`` es texto ISO)."""

    id: int
    pursuit_id: int
    organization_id: int
    #: ``NULL`` tras anonimizar al autor (:meth:`PursuitCommentRepository.anonymize_author`).
    author_user_id: int | None
    #: ``COALESCE`` sobre un ``LEFT JOIN`` a ``users``.
    author_name: str | None
    body: str
    created_at: str


# El nombre visible del autor se resuelve aquí y no en el frontend: los
# miembros de un espacio ya ven el correo de sus compañeros en
# ``/organizations/{id}/members``, así que usarlo de respaldo cuando no hay
# ``display_name`` no expone nada nuevo.
_COMMENT_SELECT = (
    "SELECT c.id, c.pursuit_id, c.organization_id, c.author_user_id, "
    "COALESCE(NULLIF(u.display_name, ''), u.email) AS author_name, "
    "c.body, c.created_at "
    "FROM pursuit_comments c "
    "LEFT JOIN users u ON u.id = c.author_user_id "
)


class PursuitCommentRepository:
    """Queries del hilo, siempre acotadas por ``organization_id`` y ``pursuit_id``."""

    def list_for_pursuit(
        self,
        organization_id: int,
        pursuit_id: int,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[ComentarioRow], int]:
        """Página de comentarios **desde el más reciente**, más el total del hilo.

        Se pagina desde el final porque es lo que un chat necesita: la primera
        página son los últimos mensajes, no los primeros. La página vuelve en
        orden descendente; el servicio la invierte para presentarla en orden
        cronológico.
        """
        with connect_read() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) FROM pursuit_comments "
                "WHERE organization_id = %s AND pursuit_id = %s AND deleted_at IS NULL",
                (organization_id, pursuit_id),
            ).fetchone()
            cur = conn.execute(
                _COMMENT_SELECT + "WHERE c.organization_id = %s AND c.pursuit_id = %s "
                "AND c.deleted_at IS NULL ORDER BY c.id DESC LIMIT %s OFFSET %s",
                (organization_id, pursuit_id, limit, offset),
            )
            items = typed_rows(ComentarioRow, rows_to_dicts(cur))
        return items, int(total_row[0] if total_row else 0)

    def get(self, organization_id: int, pursuit_id: int, comment_id: int) -> ComentarioRow | None:
        with connect_read() as conn:
            return self._get_scoped(conn, organization_id, pursuit_id, comment_id)

    def create(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        author_user_id: int,
        body: str,
        idempotency_key: str | None = None,
    ) -> tuple[ComentarioRow, bool]:
        """Inserta el comentario; reintentar con la misma clave devuelve el original.

        Mismo contrato que ``pursuit_events`` (índice único parcial sobre
        ``(pursuit_id, idempotency_key)``): un cliente que reenvía tras un corte
        de red no duplica el mensaje. Devuelve ``(fila, creado)``.
        """
        now = now_utc_iso()
        with connect() as conn:
            if idempotency_key:
                existing = self._by_idempotency_key(conn, pursuit_id, idempotency_key)
                if existing is not None:
                    return existing, False
            inserted = conn.execute(
                "INSERT INTO pursuit_comments "
                "(pursuit_id, organization_id, author_user_id, body, idempotency_key, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT DO NOTHING RETURNING id",
                (pursuit_id, organization_id, author_user_id, body, idempotency_key, now),
            ).fetchone()
            if inserted is None:
                # Carrera entre dos reintentos con la misma clave: gana el primero.
                existing = self._by_idempotency_key(conn, pursuit_id, str(idempotency_key))
                if existing is None:
                    raise RuntimeError("No se pudo guardar el comentario.")
                return existing, False
            row = self._get_scoped(conn, organization_id, pursuit_id, int(inserted[0]))
            if row is None:
                raise RuntimeError("No se pudo guardar el comentario.")
            return row, True

    def delete(self, organization_id: int, pursuit_id: int, comment_id: int) -> bool:
        """Marca el comentario como borrado; ``False`` si no existía dentro del scope.

        Borrado lógico desde v131. El hilo de una oportunidad es trabajo
        **compartido**: con un `DELETE`, cualquier miembro de la organización
        podía hacer desaparecer sin rastro la razón por la que el equipo decidió
        lo que decidió, y el ledger de `pursuit_events` seguía diciendo «Ana
        comentó» sobre un comentario que ya no existía.

        El `deleted_at IS NULL` del `WHERE` hace la operación idempotente:
        borrar dos veces devuelve `False` la segunda, igual que antes.

        El extracto que llevan los avisos de mención se quita en la misma
        transacción, también el del evento que aún espera reparto: el aviso
        queda, con el expediente en el lugar del texto.
        """
        with connect() as conn:
            cur = conn.execute(
                "UPDATE pursuit_comments SET deleted_at = now() "
                "WHERE organization_id = %s AND pursuit_id = %s AND id = %s "
                "AND deleted_at IS NULL",
                (organization_id, pursuit_id, comment_id),
            )
            if not cur.rowcount:
                return False
            conn.execute(
                "UPDATE domain_events SET payload_json = (payload_json::jsonb - 'detalle')::text "
                "WHERE aggregate_type = 'pursuit_comment' AND aggregate_id = %s "
                "AND event_type = 'pursuit.mentioned'",
                (str(comment_id),),
            )
            quitar_extracto_de_mencion(conn, comment_id, organization_id)
            return True

    def export_for_user(self, user_id: int) -> list[dict[str, object]]:
        """Comentarios escritos por el usuario (portabilidad RGPD)."""
        with connect_read() as conn:
            cur = conn.execute(
                # `deleted_at` viaja en el export a propósito: un comentario
                # borrado lógicamente **sigue estando** en la base, así que el
                # derecho de acceso lo alcanza. Omitirlo sería decirle al
                # usuario que no tenemos algo que sí tenemos.
                # El texto solo sale de las organizaciones donde sigue siendo
                # miembro activo; de las que dejó queda la constancia de que
                # escribió, no lo que el equipo conversó (ver
                # `PursuitRepository.export_personal_data`).
                "SELECT c.id, c.pursuit_id, c.organization_id, c.author_user_id, "
                "CASE WHEN EXISTS (SELECT 1 FROM organization_memberships m "
                "                  WHERE m.organization_id = c.organization_id "
                "                  AND m.user_id = c.author_user_id AND m.status = 'active') "
                "     THEN c.body END AS body, "
                "c.created_at, c.deleted_at "
                "FROM pursuit_comments c WHERE c.author_user_id = %s ORDER BY c.id LIMIT 5000",
                (user_id,),
            )
            return rows_to_dicts(cur)

    def anonymize_author(self, user_id: int) -> None:
        """Desvincula la autoría; el texto sigue siendo trabajo del equipo.

        Mismo criterio que ``PursuitRepository.anonymize_user_references``: se
        borra el vínculo personal, no el registro corporativo.
        """
        with connect() as conn:
            conn.execute(
                "UPDATE pursuit_comments SET author_user_id = NULL WHERE author_user_id = %s",
                (user_id,),
            )

    # ── Menciones (C6.2, v124) ───────────────────────────────────────────

    def guardar_menciones(self, comment_id: int, user_ids: list[int]) -> int:
        """Persiste a quién menciona un comentario. Devuelve cuántas se guardaron.

        Se guardan los **ids**, no el nombre resuelto: congelar el nombre dentro
        del texto significa que cuando la persona cambia su `display_name`, el
        comentario menciona a alguien que ya no se llama así y sin forma de saber
        a quién apuntaba.

        No lanza: un fallo aquí no puede tumbar el comentario, que ya está
        escrito. Perder la mención degrada la notificación; perder el comentario
        pierde el trabajo.
        """
        if not user_ids:
            return 0
        try:
            with connect() as conn:
                for user_id in user_ids:
                    conn.execute(
                        "INSERT INTO pursuit_comment_mentions (comment_id, user_id, created_at) "
                        "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (comment_id, int(user_id), now_utc_iso()),
                    )
        except Exception:
            log.warning("pursuit_menciones_insert_failed", comment_id=comment_id, exc_info=True)
            return 0
        return len(user_ids)

    @staticmethod
    def _get_scoped(
        conn: _PgConnAdapter, organization_id: int, pursuit_id: int, comment_id: int
    ) -> ComentarioRow | None:
        cur = conn.execute(
            _COMMENT_SELECT + "WHERE c.organization_id = %s AND c.pursuit_id = %s "
            "AND c.id = %s AND c.deleted_at IS NULL",
            (organization_id, pursuit_id, comment_id),
        )
        rows = typed_rows(ComentarioRow, rows_to_dicts(cur))
        return rows[0] if rows else None

    @staticmethod
    def _by_idempotency_key(
        conn: _PgConnAdapter, pursuit_id: int, idempotency_key: str
    ) -> ComentarioRow | None:
        cur = conn.execute(
            _COMMENT_SELECT + "WHERE c.pursuit_id = %s AND c.idempotency_key = %s",
            (pursuit_id, idempotency_key),
        )
        rows = typed_rows(ComentarioRow, rows_to_dicts(cur))
        return rows[0] if rows else None
