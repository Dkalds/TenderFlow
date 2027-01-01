"""Persistencia de enlaces compartibles revocables de comité (v231)."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict

from db.audit import registrar_evento
from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from shared.audit_events import EXPORT_SHARE_LINK_CREATED


class ShareLinkRow(TypedDict):
    id: int
    pursuit_id: int
    organization_id: int
    etiqueta: str | None
    created_by: int | None
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    #: Quien lo creó sigue en la organización y con la cuenta activa. Si no, el
    #: enlace no abre: se llevaría consigo una vista del equipo.
    autor_en_equipo: bool


_AUTOR_EN_EQUIPO = (
    "EXISTS (SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id "
    "WHERE m.organization_id = pursuit_share_links.organization_id "
    "AND m.user_id = pursuit_share_links.created_by "
    "AND m.status = 'active' AND u.deactivated_at IS NULL)"
)
_COLS = (
    "id, pursuit_id, organization_id, etiqueta, created_by, created_at, expires_at, revoked_at, "
    f"{_AUTOR_EN_EQUIPO} AS autor_en_equipo"
)


class PursuitShareLinksRepository:
    """CRUD de enlaces compartidos de comité. Nunca almacena el token en claro."""

    def crear(
        self,
        *,
        pursuit_id: int,
        organization_id: int,
        token_hash: str,
        etiqueta: str | None,
        created_by: int,
        expires_at: datetime,
    ) -> ShareLinkRow:
        with connect() as c:
            cur = c.execute(
                f"INSERT INTO pursuit_share_links "
                "(pursuit_id, organization_id, token_hash, etiqueta, created_by, expires_at) "
                f"VALUES (%s, %s, %s, %s, %s, %s) RETURNING {_COLS}",
                (pursuit_id, organization_id, token_hash, etiqueta, created_by, expires_at),
            )
            fila = typed_rows(ShareLinkRow, rows_to_dicts(cur))[0]
            registrar_evento(
                c,
                event_type=EXPORT_SHARE_LINK_CREATED,
                user_id=created_by,
                resource=f"org:{organization_id}",
                detail={"link_id": fila["id"], "pursuit_id": pursuit_id},
            )
        return fila

    def listar_por_pursuit(self, pursuit_id: int, organization_id: int) -> list[ShareLinkRow]:
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {_COLS} FROM pursuit_share_links "
                "WHERE pursuit_id = %s AND organization_id = %s "
                "ORDER BY created_at DESC, id DESC",
                (pursuit_id, organization_id),
            )
            return typed_rows(ShareLinkRow, rows_to_dicts(cur))

    def revocar(self, link_id: int, pursuit_id: int, organization_id: int) -> bool:
        with connect() as c:
            cur = c.execute(
                "UPDATE pursuit_share_links SET revoked_at = NOW() "
                "WHERE id = %s AND pursuit_id = %s AND organization_id = %s AND revoked_at IS NULL",
                (link_id, pursuit_id, organization_id),
            )
            return bool(cur.rowcount)

    def resolver_activo(self, token_hash: str) -> ShareLinkRow | None:
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {_COLS} FROM pursuit_share_links "
                "WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > NOW() "
                f"AND {_AUTOR_EN_EQUIPO}",
                (token_hash,),
            )
            filas = typed_rows(ShareLinkRow, rows_to_dicts(cur))
        return filas[0] if filas else None
