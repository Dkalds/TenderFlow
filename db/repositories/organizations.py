"""Persistencia de organizaciones y membresías."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from typing import Any, NotRequired, TypeAlias, TypedDict

from psycopg import Connection

from db.database import connect, connect_read, now_utc, now_utc_iso
from db.mcp_oauth import revocar_de_usuario_en
from db.repositories.api_keys import traspasar_claves_de_organizacion
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.pursuits import PursuitRepository, Relevo
from db.sql_fragments import instante_sql
from observability.logging import get_logger
from shared.tenant_context import tenant_scope

log = get_logger(__name__)

#: Las filas de ``connect()``: tuplas, como en el resto de ``db/``.
_Conexion: TypeAlias = Connection[tuple[object, ...]]

#: Roles que crean webhooks e invitaciones (:meth:`retirar_huellas_de_gestor`).
_GESTORES = frozenset({"owner", "admin"})

#: Tablas con ``organization_id`` (v64) que nacieron con el scope ``user_key``.
_TABLAS_ESCOPADAS = (
    "watchlist_items",
    "watchlist_rules",
    "watchlist_empresas",
    "watchlist_cpv",
    "saved_filters",
    "user_profiles",
    "user_notifications",
)

#: Tablas con ``organization_id`` y sin FK en cascada a ``organizations``: las
#: vacía :meth:`OrganizationRepository.borrar`.
_TABLAS_SIN_CASCADA = (
    "contratos_cartera",
    "cuenta_organos",
    "cuentas_objetivo",
    "domain_events",
    "etiquetas",
    "etiquetas_aplicadas",
    "notification_preferences",
    "plantillas_aplicadas",
    "plantillas_organizacion",
    "radar_dismissals",
    "webhooks",
)

#: Nombre con el que queda la organización personal de una cuenta anonimizada.
NOMBRE_ORGANIZACION_ELIMINADA = "Cuenta eliminada"

#: Columnas de una invitación que salen del repositorio. Se enumeran (en vez de
#: ``SELECT *``) porque ``token_hash`` **no** puede salir de ``db/``: es el
#: único secreto de la tabla y ninguna capa de arriba lo necesita para nada que
#: no sea la búsqueda por token, que se resuelve aquí dentro.
_INVITATION_COLUMNS = (
    "id, organization_id, email, role, invited_by_user_id, created_at, "
    "expires_at, accepted_at, accepted_user_id, revoked_at"
)

#: Quien firmó la invitación sigue gestionando el equipo. Se comprueba al canjear, y
#: no solo al darle de baja, para que ningún camino de salida deje una entrada abierta.
_EMISOR_GESTIONA = (
    "EXISTS (SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id "
    "WHERE m.organization_id = organization_invitations.organization_id "
    "AND m.user_id = organization_invitations.invited_by_user_id "
    "AND m.status = 'active' AND m.role IN ('owner', 'admin') AND u.deactivated_at IS NULL)"
)


class OrganizacionConRol(TypedDict):
    """La organización con el rol de quien pregunta (``_organization_with_role``)."""

    id: int
    name: str
    is_personal: bool
    role: str
    #: ``organizations.created_at`` es texto ISO, no ``timestamptz``.
    created_at: str


class Organizacion(TypedDict):
    """Una fila de :meth:`OrganizationRepository.get_by_id`."""

    id: int
    name: str
    is_personal: bool
    created_at: str
    updated_at: str


class Membresia(TypedDict):
    """Una fila de ``organization_memberships`` (fechas en texto ISO)."""

    organization_id: int
    user_id: int
    role: str
    status: str
    created_at: str
    updated_at: str


class Miembro(Membresia):
    """Una membresía con el nombre, el cargo y el correo de la cuenta (``users``)."""

    display_name: str | None
    cargo: str | None
    email: str | None


class Invitacion(TypedDict):
    """Las columnas de ``_INVITATION_COLUMNS`` (sin ``token_hash``)."""

    id: int
    organization_id: int
    email: str
    role: str
    invited_by_user_id: int | None
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    accepted_user_id: int | None
    revoked_at: datetime | None
    #: ``_EMISOR_GESTIONA``; solo la trae :meth:`OrganizationRepository.list_invitations`.
    emisor_gestiona: NotRequired[bool]


class ResumenOrganizacion(TypedDict):
    """Una fila de :meth:`OrganizationRepository.resumen_por_organizacion`."""

    id: int
    name: str
    is_personal: bool
    created_at: str
    settings: dict[str, object]
    owner_user_id: int | None
    invitaciones: int
    #: De cualquier miembro, activas o no.
    tiene_reglas: bool
    reglas_activas: int
    #: Alta de la regla activa más antigua.
    regla_activa_desde: str | None
    #: Licitaciones distintas en la campana a su nombre; la repetida consta en la que avisó antes.
    avisos: int
    #: De ellas, las que alguien abrió como oportunidad o descartó.
    avisos_usados: int
    #: Si a algún miembro le llegó un aviso de regla en la ventana, por la organización que sea.
    algun_miembro_avisado: bool


def _ajustes(crudo: object) -> dict[str, object]:
    """``settings_json`` deserializado; ``{}`` si está vacío o corrupto."""
    try:
        parsed = json.loads(str(crudo or "{}"))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class OrganizationRepository:
    """Queries finas para el scope colaborativo."""

    def ensure_personal_organization(self, user_id: int) -> OrganizacionConRol:
        """Devuelve o crea la organización personal y su membresía owner.

        **Camino rápido de solo lectura.** Se llama en cada petición que no
        trae ``organization_id`` (el prefetch del servidor, o el cliente antes
        de conocer su organización activa), y hasta 2026-09 abría siempre una
        transacción de escritura con un ``INSERT … ON CONFLICT DO NOTHING``:
        unos cinco viajes para, casi siempre, no escribir nada. Ahora primero
        se lee la organización personal con su rol por el pool de lectura (un
        viaje) y la escritura solo corre si falta algo. El resultado es el
        mismo en los dos caminos: si la fila existe con membresía activa, la
        escritura no habría cambiado nada y habría devuelto esa misma fila; si
        no, se va a la escritura de siempre, que crea lo que falte o falla
        igual que antes (membresía no activa).
        """
        personal = self.personal_organization_if_ready(user_id)
        if personal is not None:
            return personal
        now = now_utc_iso()
        with connect() as conn:
            existing_id = self._personal_for_user(conn, user_id)
            if existing_id is None:
                user_row = conn.execute(
                    "SELECT display_name, email FROM users WHERE id = %s",
                    (user_id,),
                ).fetchone()
                if user_row is None:
                    raise ValueError("Usuario no encontrado.")
                name = str(user_row[0] or user_row[1] or f"Usuario {user_id}")[:200]
                inserted = conn.execute(
                    "INSERT INTO organizations "
                    "(name, is_personal, personal_owner_user_id, created_by_user_id, "
                    " created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT(personal_owner_user_id) DO NOTHING RETURNING id",
                    (name, True, user_id, user_id, now, now),
                ).fetchone()
                organization_id = int(inserted[0]) if inserted else None
                if organization_id is None:
                    row = conn.execute(
                        "SELECT id FROM organizations WHERE personal_owner_user_id = %s",
                        (user_id,),
                    ).fetchone()
                    if row is None:
                        raise RuntimeError("No se pudo crear la organización personal.")
                    organization_id = int(row[0])
                conn.execute(
                    "INSERT INTO organization_memberships "
                    "(organization_id, user_id, role, status, created_at, updated_at) "
                    "VALUES (%s, %s, 'owner', 'active', %s, %s) "
                    "ON CONFLICT(organization_id, user_id) DO UPDATE SET "
                    "role = 'owner', status = 'active', updated_at = excluded.updated_at",
                    (organization_id, user_id, now, now),
                )
            else:
                organization_id = existing_id
                conn.execute(
                    "INSERT INTO organization_memberships "
                    "(organization_id, user_id, role, status, created_at, updated_at) "
                    "VALUES (%s, %s, 'owner', 'active', %s, %s) "
                    "ON CONFLICT(organization_id, user_id) DO NOTHING",
                    (organization_id, user_id, now, now),
                )
            result = self._organization_with_role(conn, organization_id, user_id)
        if result is None:
            raise RuntimeError("La organización personal quedó sin membresía.")
        return result

    def create_organization(self, name: str, owner_user_id: int) -> OrganizacionConRol:
        """Crea una organización compartida y asigna owner atómicamente."""
        now = now_utc_iso()
        with connect() as conn:
            row = conn.execute(
                "INSERT INTO organizations "
                "(name, is_personal, created_by_user_id, created_at, updated_at) "
                "VALUES (%s, FALSE, %s, %s, %s) RETURNING id",
                (name, owner_user_id, now, now),
            ).fetchone()
            organization_id = int(row[0])
            conn.execute(
                "INSERT INTO organization_memberships "
                "(organization_id, user_id, role, status, created_at, updated_at) "
                "VALUES (%s, %s, 'owner', 'active', %s, %s)",
                (organization_id, owner_user_id, now, now),
            )
            result = self._organization_with_role(conn, organization_id, owner_user_id)
        if result is None:
            raise RuntimeError("No se pudo crear la organización.")
        return result

    def add_membership(
        self,
        organization_id: int,
        user_id: int,
        role: str,
        *,
        invited_by_user_id: int | None = None,
        status: str = "active",
        relevos: Sequence[Relevo] = (),
    ) -> Miembro | None:
        """Crea o actualiza una membresía de forma idempotente.

        ``relevos`` van en la misma transacción: nadie sale dejando ofertas a
        medio pasar.

        ``None``, sin escribir nada, si la fila es de un owner activo y esto le
        quitaría la propiedad: el servicio lo mira antes, pero entre su lectura
        y esta transacción un traspaso puede haberlo hecho owner.
        """
        now = now_utc_iso()
        with connect() as conn:
            previo = conn.execute(
                "SELECT role, status FROM organization_memberships "
                "WHERE organization_id = %s AND user_id = %s FOR UPDATE",
                (organization_id, user_id),
            ).fetchone()
            owner_activo = ("owner", "active")
            if previo and tuple(previo) == owner_activo and (role, status) != owner_activo:
                return None
            conn.execute(
                "INSERT INTO organization_memberships "
                "(organization_id, user_id, role, status, invited_by_user_id, "
                " created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT(organization_id, user_id) DO UPDATE SET "
                "role = excluded.role, status = excluded.status, "
                "invited_by_user_id = excluded.invited_by_user_id, "
                "updated_at = excluded.updated_at",
                (
                    organization_id,
                    user_id,
                    role,
                    status,
                    invited_by_user_id,
                    now,
                    now,
                ),
            )
            if status != "active" or role == "viewer":
                self._retirar_huellas(conn, organization_id, user_id, baja=status != "active")
            elif previo and str(previo[0]) in _GESTORES and role not in _GESTORES:
                # Degradado a `member`: deja de gestionar webhooks e invitaciones.
                self.retirar_huellas_de_gestor(conn, user_id, organization_id)
            if relevos:
                PursuitRepository.relevar(
                    conn, organization_id, relevos, actor_user_id=invited_by_user_id or user_id
                )
            row = conn.execute(
                "SELECT m.organization_id, m.user_id, m.role, m.status, "
                "m.created_at, m.updated_at, u.display_name, u.cargo, u.email "
                "FROM organization_memberships m "
                "JOIN users u ON u.id = m.user_id "
                "WHERE m.organization_id = %s AND m.user_id = %s",
                (organization_id, user_id),
            )
            results = typed_rows(Miembro, rows_to_dicts(row))
        return results[0]

    def get_active_membership(self, organization_id: int, user_id: int) -> Membresia | None:
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT organization_id, user_id, role, status, created_at, updated_at "
                "FROM organization_memberships "
                "WHERE organization_id = %s AND user_id = %s AND status = 'active'",
                (organization_id, user_id),
            )
            rows = typed_rows(Membresia, rows_to_dicts(cur))
        return rows[0] if rows else None

    def membresias_activas(self, organization_ids: Collection[int]) -> set[tuple[int, int]]:
        """Pares ``(organización, usuario)`` con membresía activa, en una consulta."""
        if not organization_ids:
            return set()
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT organization_id, user_id FROM organization_memberships "
                "WHERE organization_id = ANY(%s) AND status = 'active'",
                (list(organization_ids),),
            ).fetchall()
        return {(int(org), int(user)) for org, user in filas}

    def membresias_con_cuenta_activa(self) -> list[tuple[int, int]]:
        """Todos los pares ``(organización, usuario)`` que pueden entrar hoy.

        Al azar: quien los recorre con un tope no deja fuera siempre a los mismos.
        """
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT m.organization_id, m.user_id FROM organization_memberships m "
                "JOIN users u ON u.id = m.user_id "
                "WHERE m.status = 'active' AND u.deactivated_at IS NULL ORDER BY random()"
            ).fetchall()
        return [(int(org), int(user)) for org, user in filas]

    def get_membership_role(self, organization_id: int, user_id: int) -> str | None:
        """Rol en la membresía en cualquier estado (también ``revoked``); ``None`` si no hay fila."""
        with connect_read() as conn:
            fila = conn.execute(
                "SELECT role FROM organization_memberships "
                "WHERE organization_id = %s AND user_id = %s",
                (organization_id, user_id),
            ).fetchone()
        return str(fila[0]) if fila else None

    def personal_organization_if_ready(self, user_id: int) -> OrganizacionConRol | None:
        """La organización personal con el rol del usuario, si ya está lista.

        "Lista" es que exista y que el usuario tenga en ella una membresía
        **activa**: exactamente la fila que devolvería
        :meth:`ensure_personal_organization` sin escribir nada (mismas
        columnas que ``_organization_with_role``). ``None`` en cualquier otro
        caso, y entonces hace falta el camino de escritura.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT o.id, o.name, o.is_personal, m.role, o.created_at "
                "FROM organizations o JOIN organization_memberships m "
                "ON m.organization_id = o.id "
                "WHERE o.personal_owner_user_id = %s AND m.user_id = %s "
                "AND m.status = 'active'",
                (user_id, user_id),
            )
            rows = typed_rows(OrganizacionConRol, rows_to_dicts(cur))
        return rows[0] if rows else None

    def list_for_user_con_personal(self, user_id: int) -> tuple[list[OrganizacionConRol], bool]:
        """Sus organizaciones con membresía activa y si su personal ya está lista.

        El segundo valor es ``True`` si entre las filas está la organización
        personal **del propio usuario** (``personal_owner_user_id``), no solo
        una con ``is_personal``: nada impide que alguien sea miembro de la
        personal de otro.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT o.id, o.name, o.is_personal, m.role, o.created_at, "
                "       (o.personal_owner_user_id IS NOT DISTINCT FROM %s) AS es_la_personal "
                "FROM organization_memberships m "
                "JOIN organizations o ON o.id = m.organization_id "
                "WHERE m.user_id = %s AND m.status = 'active' "
                "ORDER BY o.is_personal DESC, o.name, o.id",
                (user_id, user_id),
            )
            filas = rows_to_dicts(cur)
        tiene_personal = False
        for fila in filas:
            if fila.pop("es_la_personal", False):
                tiene_personal = True
        return typed_rows(OrganizacionConRol, filas), tiene_personal

    def get_for_user(self, organization_id: int, user_id: int) -> OrganizacionConRol | None:
        with connect_read() as conn:
            return self._organization_with_role(conn, organization_id, user_id)

    def get_by_id(self, organization_id: int) -> Organizacion | None:
        """La organización, sin pasar por la membresía de nadie.

        `get_for_user` y `list_for_user_con_personal` resuelven
        además el rol de quien pregunta, que es lo correcto para una petición
        HTTP. Los informes programados los genera el scheduler, donde no hay
        quien pregunte: sólo hace falta el nombre para el asunto del correo.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, name, is_personal, created_at, updated_at "
                "FROM organizations WHERE id = %s",
                (organization_id,),
            )
            filas = typed_rows(Organizacion, rows_to_dicts(cur))
        return filas[0] if filas else None

    def list_members(self, organization_id: int) -> list[Miembro]:
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT m.organization_id, m.user_id, m.role, m.status, "
                "m.created_at, m.updated_at, u.display_name, u.cargo, u.email "
                "FROM organization_memberships m "
                "JOIN users u ON u.id = m.user_id "
                "WHERE m.organization_id = %s ORDER BY m.role, m.user_id",
                (organization_id,),
            )
            return typed_rows(Miembro, rows_to_dicts(cur))

    # ── Invitaciones a correos sin cuenta (v104) ───────────────────────────

    def create_invitation(
        self,
        organization_id: int,
        email: str,
        role: str,
        *,
        token_hash: str,
        invited_by_user_id: int,
        expires_at: datetime,
    ) -> Invitacion:
        """Crea la invitación, reemplazando la pendiente del mismo correo.

        Reinvitar antes de que caduque la anterior es lo que hace cualquiera
        que crea que el correo se perdió, y el único parcial de v104 lo
        rechazaría con un error de integridad. Aquí se revoca la pendiente y se
        emite una nueva: el token viejo deja de valer en el acto, que es
        justamente lo que espera quien pulsa «reenviar».
        """
        now = now_utc()
        with connect() as conn:
            conn.execute(
                "UPDATE organization_invitations SET revoked_at = %s "
                "WHERE organization_id = %s AND lower(email) = lower(%s) "
                "AND accepted_at IS NULL AND revoked_at IS NULL",
                (now, organization_id, email),
            )
            cur = conn.execute(
                "INSERT INTO organization_invitations "
                "(organization_id, email, role, token_hash, invited_by_user_id, "
                " created_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                f"RETURNING {_INVITATION_COLUMNS}",
                (
                    organization_id,
                    email.strip().lower(),
                    role,
                    token_hash,
                    invited_by_user_id,
                    now,
                    expires_at,
                ),
            )
            rows = typed_rows(Invitacion, rows_to_dicts(cur))
        return rows[0]

    def list_invitations(self, organization_id: int) -> list[Invitacion]:
        """Invitaciones pendientes de la organización, la más reciente primero."""
        sql = (
            f"SELECT {_INVITATION_COLUMNS}, {_EMISOR_GESTIONA} AS emisor_gestiona "
            "FROM organization_invitations "
            "WHERE organization_id = %s AND accepted_at IS NULL AND revoked_at IS NULL "
            "ORDER BY created_at DESC, id DESC"
        )
        with connect_read() as conn:
            return typed_rows(Invitacion, rows_to_dicts(conn.execute(sql, (organization_id,))))

    def get_invitation(self, organization_id: int, invitation_id: int) -> Invitacion | None:
        with connect_read() as conn:
            cur = conn.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM organization_invitations "
                "WHERE id = %s AND organization_id = %s",
                (invitation_id, organization_id),
            )
            rows = typed_rows(Invitacion, rows_to_dicts(cur))
        return rows[0] if rows else None

    def get_pending_invitation_by_token(self, token_hash: str) -> Invitacion | None:
        """Invitación viva y sin caducar que corresponde a ese token.

        Una fila aceptada, revocada, caducada o de alguien que ya no gestiona el
        equipo devuelve ``None``: el «un solo uso» del token es esta condición,
        no la firma del token.
        """
        with connect_read() as conn:
            cur = conn.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM organization_invitations "
                "WHERE token_hash = %s AND accepted_at IS NULL "
                f"AND revoked_at IS NULL AND expires_at > %s AND {_EMISOR_GESTIONA}",
                (token_hash, now_utc()),
            )
            rows = typed_rows(Invitacion, rows_to_dicts(cur))
        return rows[0] if rows else None

    def revoke_invitation(self, organization_id: int, invitation_id: int, actor_id: int) -> bool:
        """Anula una invitación pendiente. ``False`` si ya no lo estaba."""
        with connect() as conn:
            cur = conn.execute(
                "UPDATE organization_invitations SET revoked_at = %s, revoked_by_user_id = %s "
                "WHERE id = %s AND organization_id = %s "
                "AND accepted_at IS NULL AND revoked_at IS NULL",
                (now_utc(), actor_id, invitation_id, organization_id),
            )
            return int(getattr(cur, "rowcount", 0) or 0) > 0

    @staticmethod
    def _aceptar_pendientes(
        conn: _Conexion, pendientes: list[Invitacion], user_id: int, now: datetime
    ) -> list[Invitacion]:
        aceptadas: list[Invitacion] = []
        for invitacion in pendientes:
            cur = conn.execute(
                "INSERT INTO organization_memberships "
                "(organization_id, user_id, role, status, invited_by_user_id, "
                " created_at, updated_at) VALUES (%s, %s, %s, 'active', %s, %s, %s) "
                "ON CONFLICT(organization_id, user_id) DO UPDATE SET "
                "role = excluded.role, status = 'active', "
                "updated_at = excluded.updated_at "
                "WHERE organization_memberships.role <> 'owner'",
                (
                    invitacion["organization_id"],
                    user_id,
                    invitacion["role"],
                    invitacion["invited_by_user_id"],
                    now_utc_iso(),
                    now_utc_iso(),
                ),
            )
            # Una invitación vieja puede bajar de rol a quien ya era admin.
            if cur.rowcount and invitacion["role"] != "admin":
                OrganizationRepository.retirar_huellas_de_gestor(
                    conn, user_id, invitacion["organization_id"]
                )
            cur = conn.execute(
                "UPDATE organization_invitations "
                "SET accepted_at = %s, accepted_user_id = %s WHERE id = %s "
                f"RETURNING {_INVITATION_COLUMNS}",
                (now, user_id, invitacion["id"]),
            )
            aceptadas.extend(typed_rows(Invitacion, rows_to_dicts(cur)))
        return aceptadas

    def accept_invitation_by_id(self, invitation_id: int, user_id: int) -> list[Invitacion]:
        """Acepta únicamente la invitación ``invitation_id`` si sigue vigente."""
        now = now_utc()
        with connect() as conn:
            cur = conn.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM organization_invitations "
                "WHERE id = %s AND accepted_at IS NULL "
                f"AND revoked_at IS NULL AND expires_at > %s AND {_EMISOR_GESTIONA} FOR UPDATE",
                (invitation_id, now),
            )
            pendientes = typed_rows(Invitacion, rows_to_dicts(cur))
            return self._aceptar_pendientes(conn, pendientes, user_id, now)

    def accept_invitations_for_email(self, email: str, user_id: int) -> list[Invitacion]:
        """Convierte en membresías activas las invitaciones vivas de ese correo.

        Es el camino que se dispara al registrarse o al entrar por OAuth: la
        persona demostró que controla el correo al que se invitó, así que no
        hace falta el token. Todo ocurre en una transacción para que una
        invitación no pueda quedar marcada como aceptada sin su membresía.

        El ``ON CONFLICT`` no toca una fila ``owner``: la propiedad de una
        organización no se degrada por aceptar una invitación (el mismo
        invariante que ``_guard_owner_row`` aplica en el alta).
        """
        now = now_utc()
        with connect() as conn:
            cur = conn.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM organization_invitations "
                "WHERE lower(email) = lower(%s) AND accepted_at IS NULL "
                f"AND revoked_at IS NULL AND expires_at > %s AND {_EMISOR_GESTIONA} "
                "ORDER BY id FOR UPDATE",
                (email, now),
            )
            pendientes = typed_rows(Invitacion, rows_to_dicts(cur))
            return self._aceptar_pendientes(conn, pendientes, user_id, now)

    def anonymize_invitations_for_user(self, user_id: int) -> None:
        """Borra del rastro de invitaciones el correo de quien ejerce el olvido.

        No se borra la fila: la organización tiene derecho a saber que hubo una
        invitación y quién la emitió. Lo que desaparece es el dato personal —el
        correo— y el vínculo con la cuenta.
        """
        with connect() as conn:
            row = conn.execute("SELECT email FROM users WHERE id = %s", (user_id,)).fetchone()
            email = str(row[0]) if row and row[0] else None
            if email is not None:
                conn.execute(
                    "UPDATE organization_invitations "
                    "SET email = '', token_hash = 'anonimizado:' || id::text, "
                    "    revoked_at = COALESCE(revoked_at, accepted_at, %s) "
                    "WHERE lower(email) = lower(%s)",
                    (now_utc(), email),
                )
            conn.execute(
                "UPDATE organization_invitations SET accepted_user_id = NULL "
                "WHERE accepted_user_id = %s",
                (user_id,),
            )

    def get_settings(self, organization_id: int) -> dict[str, Any]:
        """``settings_json`` deserializado; ``{}`` si la fila no existe o está corrupta."""
        with connect_read() as conn:
            row = conn.execute(
                "SELECT settings_json FROM organizations WHERE id = %s",
                (organization_id,),
            ).fetchone()
        return _ajustes(row[0]) if row is not None else {}

    def update_settings(
        self,
        organization_id: int,
        patch: dict[str, Any] | Callable[[dict[str, object]], dict[str, object]],
        *,
        validar: Callable[[dict[str, object]], None] | None = None,
    ) -> dict[str, Any]:
        """Fusiona ``patch`` sobre ``settings_json`` y devuelve el resultado.

        Fusión superficial a propósito: cada clave es una configuración entera
        (``tecnologias`` es la lista completa), no un árbol que haya que
        recorrer. Leer y escribir en la misma transacción evita que dos
        administradores pisándose se pierdan mutuamente una clave. Si lo nuevo sale
        de lo guardado, ``patch`` es una función: recibe la fila ya bloqueada.

        ``validar`` recibe lo fusionado antes de escribirlo, con la fila
        bloqueada: si lanza, no se guarda nada.
        """
        with connect() as conn:
            row = conn.execute(
                "SELECT settings_json FROM organizations WHERE id = %s FOR UPDATE",
                (organization_id,),
            ).fetchone()
            current: dict[str, Any] = {}
            if row is not None and row[0]:
                try:
                    parsed = json.loads(str(row[0]))
                    current = parsed if isinstance(parsed, dict) else {}
                except (json.JSONDecodeError, TypeError):
                    current = {}
            merged = {**current, **(patch(current) if callable(patch) else patch)}
            if validar is not None:
                validar(merged)
            conn.execute(
                "UPDATE organizations SET settings_json = %s, updated_at = %s WHERE id = %s",
                (json.dumps(merged, ensure_ascii=False), now_utc_iso(), organization_id),
            )
        return merged

    def resumen_por_organizacion(self, *, dias_avisos: int = 30) -> list[ResumenOrganizacion]:
        """Todas las organizaciones con su configuración, sus reglas y sus avisos.

        Una fila por organización (:class:`ResumenOrganizacion`). El owner es
        el de membresía activa más antigua (una organización tiene uno, pero el
        traspaso deja un instante con dos filas y el orden lo hace
        determinista). ``tiene_reglas`` cuenta las de cualquier miembro: es la
        misma condición que comprueba
        ``db.repositories.watchlist_rules.crear_reglas_por_defecto`` bajo
        cerrojo, aquí solo para contar sin escribir. Los avisos se cuentan por
        licitación: en un equipo, la misma llega a cada miembro.

        Cruza organizaciones a propósito: la consumen el panel de clientes del
        administrador y ``scripts/crear_alertas_por_defecto.py``.
        """
        creado = instante_sql("user_notifications", "created_at", "n", tipada=True)
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT o.id, o.name, o.is_personal, o.created_at, o.settings_json, "
                "  (SELECT m.user_id FROM organization_memberships m "
                "    WHERE m.organization_id = o.id AND m.role = 'owner' "
                "      AND m.status = 'active' "
                "    ORDER BY m.created_at, m.user_id LIMIT 1) AS owner_user_id, "
                "  (SELECT COUNT(*) FROM organization_invitations i "
                "    WHERE i.organization_id = o.id AND i.accepted_at IS NULL "
                "      AND i.revoked_at IS NULL AND i.expires_at > now()) AS invitaciones, "
                "  r.organization_id IS NOT NULL AS tiene_reglas, "
                "  COALESCE(r.activas, 0) AS reglas_activas, r.activa_desde AS regla_activa_desde, "
                "  COALESCE(a.avisos, 0) AS avisos, COALESCE(a.usados, 0) AS avisos_usados, "
                "  EXISTS (SELECT 1 FROM organization_memberships m "
                "            JOIN user_notifications n ON n.user_id = m.user_id "
                "           WHERE m.organization_id = o.id AND m.status = 'active' "
                "             AND n.type = 'rule_match' "
                f"            AND {creado} >= now() - make_interval(days => %s)) "
                "    AS algun_miembro_avisado "
                "FROM organizations o "
                "LEFT JOIN (SELECT organization_id, COUNT(*) FILTER (WHERE active = 1) AS activas, "
                "                  MIN(created_at) FILTER (WHERE active = 1) AS activa_desde "
                "             FROM watchlist_rules GROUP BY organization_id) r "
                "       ON r.organization_id = o.id "
                "LEFT JOIN (SELECT n.organization_id, COUNT(*) AS avisos, COUNT(*) FILTER (WHERE "
                "    EXISTS (SELECT 1 FROM pursuits p WHERE p.organization_id = n.organization_id "
                "             AND p.licitacion_id = n.licitacion_id) "
                "    OR EXISTS (SELECT 1 FROM radar_dismissals d "
                "                WHERE d.organization_id = n.organization_id "
                "                  AND d.id_externo = n.licitacion_id)) AS usados "
                "    FROM (SELECT DISTINCT n.organization_id, n.licitacion_id "
                "            FROM user_notifications n WHERE n.type = 'rule_match' "
                f"             AND {creado} >= now() - make_interval(days => %s)) n "
                "    GROUP BY n.organization_id) a ON a.organization_id = o.id "
                "ORDER BY o.id",
                (dias_avisos, dias_avisos),
            )
            filas = rows_to_dicts(cur)
        return typed_rows(
            ResumenOrganizacion, [{**f, "settings": _ajustes(f["settings_json"])} for f in filas]
        )

    def scope_coverage(self) -> dict[str, int]:
        """Filas totales y sin ``organization_id`` en las tablas escopadas (v64).

        Métrica de retirada del scope legacy ``user_key``-only: mientras
        ``sin_organizacion`` no llegue a 0, ``claim_legacy_scope`` todavía
        tiene trabajo pendiente (se dispara solo cuando un usuario pasa por
        una ruta org-aware, no en un backfill único).
        """
        # Un solo recorrido por tabla y un solo viaje: las dos cuentas salen del
        # mismo `COUNT` con `FILTER`, y las siete tablas van en un `UNION ALL`.
        consulta = " UNION ALL ".join(
            f"SELECT COUNT(*), COUNT(*) FILTER (WHERE organization_id IS NULL) FROM {table}"
            for table in _TABLAS_ESCOPADAS
        )
        with connect_read() as conn:
            filas = conn.execute(consulta).fetchall()
        total = sum(int(fila[0] or 0) for fila in filas)
        sin_organizacion = sum(int(fila[1] or 0) for fila in filas)
        return {"total": total, "sin_organizacion": sin_organizacion}

    def claim_legacy_rows(self, user_id: int) -> int:
        """Asigna filas sin scope al espacio personal, nunca a uno compartido.

        Desde v129 las siete tablas llevan ``user_id``, así que el predicado es
        el dual de ADR-030 fase 2 en todas: la fila es del usuario por su id, o
        —sin id, porque el backfill no pudo resolverla— por la clave que da su
        correo actual, que desde v181 calcula la base
        (``clave_legada_de_usuario``). Una fila con OTRO id y la misma clave no
        se reclama.
        """
        personal = self.ensure_personal_organization(user_id)
        organization_id = int(personal["id"])
        changed = 0
        with connect() as conn:
            for table in _TABLAS_ESCOPADAS:
                cur = conn.execute(
                    f"UPDATE {table} SET organization_id = %s "
                    "WHERE organization_id IS NULL "
                    "AND (user_id = %s OR "
                    "(user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))",
                    (organization_id, user_id, user_id),
                )
                changed += max(0, int(getattr(cur, "rowcount", 0) or 0))
            # Su copia en `follows`, o la paridad los vería distintos para siempre. Los
            # descartes no: `radar_dismissals` no se reclama.
            conn.execute(
                "UPDATE follows SET organization_id = %s "
                "WHERE organization_id IS NULL AND kind = 'seguir' "
                "AND (user_id = %s OR "
                "(user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))",
                (organization_id, user_id, user_id),
            )
        return changed

    def export_memberships_for_user(self, user_id: int) -> list[dict[str, object]]:
        """Vínculos de esta persona con organizaciones, incluidas las invitaciones.

        La invitación pendiente a su correo es un dato personal suyo que el
        sistema guarda —dice a qué organización se le invitó, con qué rol y
        quién lo hizo— y por tanto entra en la portabilidad (RGPD Art. 20). Sale
        con la misma forma que una membresía y ``status = 'invited'``, que es
        exactamente lo que representa; el token nunca sale de ``db/``.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT m.organization_id, o.name AS organization_name, "
                "m.user_id, m.role, m.status, m.created_at, m.updated_at "
                "FROM organization_memberships m "
                "JOIN organizations o ON o.id = m.organization_id "
                "WHERE m.user_id = %s "
                "UNION ALL "
                "SELECT i.organization_id, o.name AS organization_name, "
                "%s::int AS user_id, i.role, 'invited'::text AS status, "
                "i.created_at::text, i.created_at::text "
                "FROM organization_invitations i "
                "JOIN organizations o ON o.id = i.organization_id "
                "JOIN users u ON u.id = %s "
                "WHERE lower(i.email) = lower(u.email) "
                "AND i.accepted_at IS NULL AND i.revoked_at IS NULL "
                "ORDER BY 1",
                (user_id, user_id, user_id),
            )
            return rows_to_dicts(cur)

    def remove_memberships_for_user(self, user_id: int) -> None:
        """Elimina vínculos personales; no borra datos corporativos.

        Las invitaciones pendientes a su correo se anonimizan en la misma
        operación: si no, el derecho al olvido dejaría su dirección escrita en
        una tabla que nadie mira hasta que alguien abre ``/equipo``.

        De su organización personal se quita lo que la identifica: el nombre, los
        ajustes (con los datos del licitador), los NIF y el informe programado.
        """
        self.anonymize_invitations_for_user(user_id)
        with connect() as conn:
            # La personal se crea con `name = display_name or email`: sin esto el
            # correo o el nombre de quien ejerce el olvido seguían en claro en
            # `organizations.name` (y en backups, métricas y consultas MCP).
            conn.execute(
                "UPDATE organizations SET name = %s, settings_json = '{}', updated_at = %s "
                "WHERE personal_owner_user_id = %s AND is_personal",
                (NOMBRE_ORGANIZACION_ELIMINADA, now_utc_iso(), user_id),
            )
            for tabla in ("organization_nifs", "organization_report_schedules"):
                conn.execute(
                    f"DELETE FROM {tabla} WHERE organization_id IN (SELECT id "
                    "FROM organizations WHERE personal_owner_user_id = %s AND is_personal)",
                    (user_id,),
                )
            # Lo mismo que al salir. Donde ya estaba de baja se retiró entonces, y lo
            # que un owner reactivara después es del equipo.
            activas = conn.execute(
                "SELECT organization_id FROM organization_memberships "
                "WHERE user_id = %s AND status = 'active' ORDER BY organization_id",
                (user_id,),
            ).fetchall()
            for (organization_id,) in activas:
                self._retirar_huellas(conn, organization_id, user_id, baja=True)
            traspasar_claves_de_organizacion(conn, user_id)
            conn.execute(
                "DELETE FROM organization_memberships WHERE user_id = %s",
                (user_id,),
            )

    def organizaciones_con_unico_owner(self, user_id: int) -> list[str]:
        """Nombres de las organizaciones compartidas que se quedarían sin owner.

        Las personales no cuentan: son suyas y se vacían con su cuenta. Borrar la
        cuenta de quien es el único owner de un espacio compartido deja ese
        espacio sin quien lo administre.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT o.name FROM organization_memberships m "
                "JOIN organizations o ON o.id = m.organization_id "
                "WHERE m.user_id = %s AND m.role = 'owner' AND m.status = 'active' "
                "AND NOT o.is_personal "
                "AND NOT EXISTS (SELECT 1 FROM organization_memberships x "
                "                JOIN users u ON u.id = x.user_id "
                "                WHERE x.organization_id = m.organization_id "
                "                AND x.user_id <> m.user_id AND u.deactivated_at IS NULL "
                "                AND x.role = 'owner' AND x.status = 'active') "
                "ORDER BY m.organization_id",
                (user_id,),
            )
            return [str(row[0]) for row in cur.fetchall()]

    @staticmethod
    def _personal_for_user(conn: _Conexion, user_id: int) -> int | None:
        """Id de la organización personal de ``user_id``, si existe."""
        cur = conn.execute(
            "SELECT id, name, is_personal, created_at "
            "FROM organizations WHERE personal_owner_user_id = %s",
            (user_id,),
        )
        rows = rows_to_dicts(cur)
        return int(rows[0]["id"]) if rows else None

    @staticmethod
    def _organization_with_role(
        conn: _Conexion, organization_id: int, user_id: int
    ) -> OrganizacionConRol | None:
        cur = conn.execute(
            "SELECT o.id, o.name, o.is_personal, m.role, o.created_at "
            "FROM organizations o JOIN organization_memberships m "
            "ON m.organization_id = o.id "
            "WHERE o.id = %s AND m.user_id = %s AND m.status = 'active'",
            (organization_id, user_id),
        )
        rows = typed_rows(OrganizacionConRol, rows_to_dicts(cur))
        return rows[0] if rows else None

    # ── Ciclo de vida de la organización (C2.2, ADR-030 §D) ─────────────────

    def personal_de(self, user_id: int) -> int | None:
        """Id de la organización personal de ``user_id``, sin crearla si no la tiene.

        Por su dueño y no por la membresía: sigue saliendo cuando la cuenta ya
        se borró, que es lo que permite repetir una purga que se quedó a medias.
        """
        with connect_read() as conn:
            return self._personal_for_user(conn, user_id)

    def exportar_personal(self, user_id: int) -> list[dict[str, object]]:
        """Los ajustes, los NIF y el informe programado de su organización personal.

        Lo que :meth:`anonymize_memberships` le quita. De una compartida no sale nada:
        su identidad fiscal es de la empresa.
        """
        from db.repositories import report_schedules
        from db.repositories.organization_nifs import OrganizationNifRepository

        organizacion = self.personal_de(user_id)
        if organizacion is None:
            return []
        return [
            {
                "id": organizacion,
                "ajustes": self.get_settings(organizacion),
                "nifs": OrganizationNifRepository().list_for_organization(organizacion),
                "informe_programado": report_schedules.get(organizacion),
            }
        ]

    def es_personal(self, organization_id: int) -> bool:
        """¿Es la organización personal de alguien?

        La personal no se traspasa ni se borra: es el contenedor por defecto de
        una cuenta, y borrarla dejaría al usuario sin sitio donde escribir.
        Borrar la cuenta es otra operación, con su propio endpoint.
        """
        with connect_read() as c:
            fila = c.execute(
                "SELECT is_personal FROM organizations WHERE id = %s", (organization_id,)
            ).fetchone()
        return bool(fila and fila[0])

    def traspasar_propiedad(self, organization_id: int, *, de_user_id: int, a_user_id: int) -> bool:
        """Mueve el rol `owner` de un miembro a otro, en UNA transacción.

        Las dos escrituras van juntas a propósito: una organización con dos
        owners es un estado que ningún flujo sabe leer, y una sin ninguno no la
        puede administrar nadie. Si el `UPDATE` de destino falla, el de origen
        se deshace con él.

        Devuelve `False` si el destino no es miembro activo con la cuenta abierta
        — invitar y traspasar son cosas distintas, y hacerlas de una convertiría
        un error de tipeo en el email en una organización cuyo owner no existe —
        o si quien traspasa ya no es el owner.

        Las dos cosas se comprueban **dentro** de la transacción, con las dos
        filas bloqueadas: el servicio ya lo miró antes, pero entre esa lectura y
        estos `UPDATE` otro traspaso del mismo owner (dos pestañas, un doble
        envío) dejaba dos owners, y el destino saliendo a la vez, ninguno. Se
        bloquean siempre por `user_id` ascendente para que dos traspasos
        cruzados no se esperen el uno al otro.
        """
        with connect() as c:
            filas = c.execute(
                "SELECT m.user_id, m.role FROM organization_memberships m "
                "JOIN users u ON u.id = m.user_id "
                "WHERE m.organization_id = %s AND m.user_id IN (%s, %s) "
                "AND m.status = 'active' AND u.deactivated_at IS NULL "
                "ORDER BY m.user_id FOR UPDATE OF m",
                (organization_id, de_user_id, a_user_id),
            ).fetchall()
            roles = {int(fila[0]): str(fila[1]) for fila in filas}
            if roles.get(de_user_id) != "owner" or a_user_id not in roles:
                return False
            ahora = now_utc_iso()
            c.execute(
                "UPDATE organization_memberships SET role = 'owner', updated_at = %s "
                "WHERE organization_id = %s AND user_id = %s",
                (ahora, organization_id, a_user_id),
            )
            c.execute(
                "UPDATE organization_memberships SET role = 'admin', updated_at = %s "
                "WHERE organization_id = %s AND user_id = %s",
                (ahora, organization_id, de_user_id),
            )
        return True

    def salir(self, organization_id: int, user_id: int) -> bool:
        """Marca la membresía como `revoked`. No borra: el histórico se conserva.

        Un comentario firmado por alguien que ya no está sigue siendo suyo
        (ADR-030 §D: el dato corporativo sobrevive con el autor anonimizado, no
        desaparece con él).

        ``False`` si no hay membresía activa o es la de un owner, que no sale
        sin traspasar: pudo recibir la propiedad después de que el servicio
        mirase su rol.
        """
        with connect() as c:
            cur = c.execute(
                "UPDATE organization_memberships SET status = 'revoked', updated_at = %s "
                "WHERE organization_id = %s AND user_id = %s AND status = 'active' "
                "AND role <> 'owner'",
                (now_utc_iso(), organization_id, user_id),
            )
            salio = bool(getattr(cur, "rowcount", 0))
            if salio:
                self._retirar_huellas(c, organization_id, user_id, baja=True)
            return salio

    @staticmethod
    def retirar_huellas_de_gestor(
        conn: _Conexion, user_id: int, organization_id: int | None = None
    ) -> None:
        """Retira lo que exige rol `owner`/`admin` (webhooks e invitaciones pendientes).

        Las claves de API de la organización no se retiran: pasan a otro
        responsable (ADR-030 §D). Sin ``organization_id``, en todas: es lo que
        hace el cierre de la cuenta (``db.users``). Los webhooks, solo donde sigue
        siendo miembro: donde ya salió se apagaron entonces, y uno activo es que un
        owner lo revisó y lo reactivó.
        """
        traspasar_claves_de_organizacion(conn, user_id, organization_id)
        conn.execute(
            "UPDATE webhooks w SET active = 0 WHERE w.created_by = %s AND w.active = 1 "
            "AND (w.organization_id = %s OR (%s::integer IS NULL AND EXISTS ("
            "SELECT 1 FROM organization_memberships m WHERE m.user_id = w.created_by "
            "AND m.organization_id = w.organization_id AND m.status = 'active')))",
            (user_id, organization_id, organization_id),
        )
        conn.execute(
            "UPDATE organization_invitations SET revoked_at = %s "
            "WHERE invited_by_user_id = %s AND accepted_at IS NULL AND revoked_at IS NULL "
            "AND (%s::integer IS NULL OR organization_id = %s)",
            (now_utc(), user_id, organization_id, organization_id),
        )

    @classmethod
    def _retirar_huellas(
        cls, conn: _Conexion, organization_id: int, user_id: int, *, baja: bool
    ) -> None:
        """Lo que quien deja de ser miembro (o pasa a `viewer`) seguiría ejerciendo.

        La baja solo cambiaba el estado de la membresía, y varias cosas que esa
        persona dejó creadas seguían vivas, en la misma transacción que la baja:

        - **Sus webhooks** (``created_by``): seguían recibiendo los eventos de
          la organización. Quedan inactivos, no borrados: un owner o admin los
          revisa y los reactiva si eran de la integración del equipo.
        - **Sus invitaciones pendientes**: un enlace emitido antes de la baja
          seguía dando entrada, con el rol invitado, hasta siete días después.
        - **Su perfil de scoring compartido** (``visibility = 'organization'``):
          seguía aplicándose al Radar del equipo y nadie podía quitarlo. Pasa a
          ``private``: el perfil no se borra, deja de heredarlo el equipo.
        - **Las alertas de equipo**: retira sus suscripciones y responsabilidades,
          despublica sus reglas y, si sale, las pausa.
        - **Su asistente conectado a la organización**, solo si es una ``baja``:
          el token no valía sin la membresía, pero revivía al recuperarla y el
          consentimiento era de la pertenencia anterior. Un ``viewer`` lo conserva.
        """
        if baja:
            revocar_de_usuario_en(conn, user_id, organization_id)
        # Un reingreso no recupera el consentimiento ni lo compartido antes de salir.
        conn.execute(
            "WITH retiradas AS (UPDATE watchlist_rules "
            "SET visibility = 'private', ultimo_aviso_equipo = NULL, "
            "active = CASE WHEN %s THEN 0 ELSE active END "
            "WHERE organization_id = %s AND user_id = %s AND visibility = 'organization' "
            "RETURNING id) DELETE FROM watchlist_rule_members WHERE organization_id = %s "
            "AND (user_id = %s OR rule_id IN (SELECT id FROM retiradas))",
            (baja, organization_id, user_id, organization_id, user_id),
        )
        cls.retirar_huellas_de_gestor(conn, user_id, organization_id)
        conn.execute(
            "UPDATE user_profiles SET visibility = 'private' "
            "WHERE organization_id = %s AND user_id = %s AND visibility = 'organization'",
            (organization_id, user_id),
        )

    def contar_organizaciones_creadas(self, user_id: int) -> int:
        """Organizaciones compartidas (no personales) que esta persona ha creado."""
        with connect_read() as conn:
            fila = conn.execute(
                "SELECT COUNT(*) FROM organizations "
                "WHERE created_by_user_id = %s AND NOT is_personal",
                (user_id,),
            ).fetchone()
        return int(fila[0]) if fila else 0

    def contar_invitaciones_desde(self, user_id: int, desde: datetime) -> int:
        """Invitaciones y altas directas que esta persona ha emitido desde ``desde``.

        En cualquier organización. Una membresía cuenta si la creó ella para otra
        persona y no viene de canjear una invitación (esa ya contó al emitirse).
        ``organization_memberships.created_at`` es texto ISO: se convierte para
        compararlo con el instante.
        """
        with connect_read() as conn:
            fila = conn.execute(
                "SELECT (SELECT COUNT(*) FROM organization_invitations "
                "        WHERE invited_by_user_id = %s AND created_at >= %s) "
                "     + (SELECT COUNT(*) FROM organization_memberships m "
                "        WHERE m.invited_by_user_id = %s AND m.user_id <> m.invited_by_user_id "
                "          AND m.created_at::timestamptz >= %s "
                "          AND NOT EXISTS (SELECT 1 FROM organization_invitations i "
                "                          WHERE i.organization_id = m.organization_id "
                "                            AND i.accepted_user_id = m.user_id))",
                (user_id, desde, user_id, desde),
            ).fetchone()
        return int(fila[0]) if fila else 0

    def contar_dato_corporativo(self, organization_id: int) -> dict[str, int]:
        """Cuánto trabajo se llevaría por delante el borrado.

        Es lo que la confirmación literal enseña antes de pedirla: «vas a borrar
        14 oportunidades y 37 comentarios» es una advertencia; «¿seguro?» no.
        """
        conteos: dict[str, int] = {}
        with connect_read() as c:
            for etiqueta, sql in (
                ("oportunidades", "SELECT COUNT(*) FROM pursuits WHERE organization_id = %s"),
                (
                    "comentarios",
                    "SELECT COUNT(*) FROM pursuit_comments pc "
                    "JOIN pursuits p ON p.id = pc.pursuit_id "
                    "WHERE p.organization_id = %s",
                ),
                (
                    "miembros",
                    "SELECT COUNT(*) FROM organization_memberships "
                    "WHERE organization_id = %s AND status = 'active'",
                ),
                # C6.3: los adjuntos propios son lo único de esta lista que
                # además vive fuera de Postgres. Contarlos aquí es lo que hace
                # que la advertencia diga «y 12 ficheros» en vez de callarse
                # que la propuesta que subió el equipo se va con la organización.
                (
                    "adjuntos",
                    "SELECT COUNT(*) FROM pursuit_attachments WHERE organization_id = %s",
                ),
                # La biblioteca (v218) también vive fuera de Postgres. Su RLS es
                # estricta: sin ámbito de tenencia esto contaría cero.
                (
                    "documentos",
                    "SELECT COUNT(*) FROM organization_documents WHERE organization_id = %s",
                ),
            ):
                try:
                    fila = c.execute(sql, (organization_id,)).fetchone()
                    conteos[etiqueta] = int(fila[0]) if fila else 0
                except Exception:
                    # Una tabla que aún no existe no puede impedir que el owner
                    # vea el resto del recuento.
                    log.debug("conteo_dato_corporativo_fallo", tabla=etiqueta, exc_info=True)
                    conteos[etiqueta] = -1
        return conteos

    def borrar(self, organization_id: int) -> bool:
        """Borra la organización y todo lo suyo, en una transacción.

        Lo que cae con ella es **dato corporativo** (ADR-030 §D): oportunidades,
        comentarios, capacidades, claves de organización. También cae lo que cada
        miembro guardó en ella —perfil de scoring, favoritos, reglas—, por la
        misma FK. Las tablas que no la tienen se vacían aquí: sus cuentas con las
        notas, etiquetas y cartera quedaban sin dueño, y su webhook seguía
        recibiendo avisos sin que nadie pudiera apagarlo.
        """
        with tenant_scope(organization_id), connect() as c:
            for tabla in _TABLAS_SIN_CASCADA:
                c.execute(f"DELETE FROM {tabla} WHERE organization_id = %s", (organization_id,))
            cur = c.execute("DELETE FROM organizations WHERE id = %s", (organization_id,))
            return bool(getattr(cur, "rowcount", 0))
