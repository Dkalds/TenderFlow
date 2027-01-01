"""CRUD para la tabla ``users`` — gestión de usuarios OAuth y locales."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict

from db.access_grants import anotar_olvido, olvidar_correo
from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.organizations import OrganizationRepository
from observability.mailer import MotivoSupresion


class UsuarioPorId(TypedDict):
    """Fila de :func:`get_user_by_id` (``_COLUMNAS_POR_ID``)."""

    id: int
    email: str | None
    display_name: str | None
    oauth_provider: str | None
    oauth_sub: str | None
    password_hash: str | None
    is_admin: int
    created_at: str
    deactivated_at: str | None
    #: ``timestamptz`` (v154); el resto de fechas de la tabla son texto ISO.
    email_verified_at: datetime | None
    #: El que ve su equipo (v243).
    cargo: str | None


class UsuarioPorEmail(TypedDict):
    """Fila de :func:`get_user_by_email` (``_COLUMNAS_POR_EMAIL``)."""

    id: int
    email: str | None
    display_name: str | None
    oauth_provider: str | None
    oauth_sub: str | None
    password_hash: str | None
    email_verified_at: datetime | None


class UsuarioPorEmailCi(TypedDict):
    """Fila de :func:`get_users_by_email_ci` (``_COLUMNAS_POR_EMAIL_CI``)."""

    id: int
    email: str | None
    password_hash: str | None
    email_verified_at: datetime | None


class UsuarioActivo(TypedDict):
    """Fila de :func:`get_active_user_by_email_ci` (``_COLUMNAS_ACTIVA_POR_EMAIL_CI``)."""

    id: int
    email: str | None
    is_admin: int
    deactivated_at: str | None
    oauth_provider: str | None
    oauth_sub: str | None


class UsuarioListado(TypedDict):
    """Fila de :func:`list_users`, con el último acceso de ``access_log``."""

    id: int
    email: str | None
    display_name: str | None
    oauth_provider: str | None
    is_admin: int
    created_at: str
    deactivated_at: str | None
    last_access: str | None
    #: Lo más reciente entre ese acceso y la última petición de una sesión.
    ultimo_uso: str | None
    #: Motivo por el que no se le escribe (``email_supresiones``), o ``None``.
    correo_suspendido: MotivoSupresion | None


# Columnas de ``users`` que devuelve cada lectura de cuenta, con nombre y no
# ``SELECT *``: una columna nueva no viaja sola a quien ya recibe la fila (la
# de ``get_user_by_id`` acaba en ``AuthContext.owner`` en cada petición con API
# key). Cada lista cubre lo que leen sus llamadores, inventariado el
# 2026-11-16; quien necesite otra columna la añade aquí, a la lectura que usa.
# Debajo de cada una van los llamadores que piden algo más que ``id``,
# ``email`` y ``display_name``; los demás (exportaciones, feed de la
# watchlist, alta, eventos, restablecer contraseña…) solo leen esas tres.
#
# ``get_user_by_id``: ``api/auth.py`` → ``dual_auth``/``metrics`` (is_admin),
# ``admin_users._safe_user`` (oauth_provider, is_admin, created_at,
# deactivated_at), ``_me_cuenta`` (cargo), cambio de contraseña (password_hash) y los
# tests de vinculación y verificación (oauth_sub, email_verified_at).
_COLUMNAS_POR_ID = (
    "id, email, display_name, oauth_provider, oauth_sub, password_hash, is_admin, "
    "created_at, deactivated_at, email_verified_at, cargo"
)
# ``get_user_by_email``: login con contraseña (id, email, display_name,
# password_hash, email_verified_at), alta y scripts de siembra (id) y los tests
# de vinculación OAuth (oauth_provider, oauth_sub).
_COLUMNAS_POR_EMAIL = (
    "id, email, display_name, oauth_provider, oauth_sub, password_hash, email_verified_at"
)
# ``get_users_by_email_ci``: ``scripts/mcp_revocar.py`` (id, email) y los
# tests del alta cerrada (password_hash, email_verified_at).
_COLUMNAS_POR_EMAIL_CI = "id, email, password_hash, email_verified_at"
# ``get_active_user_by_email_ci`` y ``get_active_user_by_id``: alta de miembros
# (id) y login del MCP (id, email, is_admin, deactivated_at, oauth_provider,
# oauth_sub).
_COLUMNAS_ACTIVA_POR_EMAIL_CI = "id, email, is_admin, deactivated_at, oauth_provider, oauth_sub"


class CuentaDeOtroProveedorError(Exception):
    """El correo ya es de una cuenta vinculada a otro proveedor OAuth.

    ``get_or_create_oauth_user`` no la vincula (ADR-037): el callback la
    convierte en un error que la pantalla de login explica. Lleva el proveedor
    de la cuenta existente para el log, nunca el correo.
    """

    def __init__(self, user_id: int, proveedor_existente: str) -> None:
        super().__init__(f"La cuenta {user_id} ya entra con {proveedor_existente}")
        self.user_id = user_id
        self.proveedor_existente = proveedor_existente


class CuentaDesactivadaError(Exception):
    """La cuenta asociada al callback OAuth está dada de baja (`deactivated_at`)."""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"La cuenta {user_id} está desactivada")
        self.user_id = user_id


def get_or_create_oauth_user(
    *,
    email: str,
    oauth_provider: str,
    oauth_sub: str,
    display_name: str | None = None,
) -> int:
    """Busca un usuario por (oauth_provider, oauth_sub); si no existe lo crea.

    Si no existe esa identidad pero sí una cuenta con el mismo correo:

    - **sin proveedor** (alta con contraseña, o creada a mano): se vincula. El
      proveedor ha acreditado el correo —Google con ``email_verified``,
      Microsoft con ``xms_edov``—, que es lo mismo que demuestra un enlace de
      recuperación, y quien controla el buzón ya podía ponerle contraseña;
    - **del mismo proveedor** con otro ``sub``: se vincula, como siempre;
    - **de otro proveedor**: no se vincula y se lanza
      :class:`CuentaDeOtroProveedorError`. Que dos proveedores digan el mismo
      correo no basta para darle a la segunda identidad la cuenta de la primera
      (ADR-037, que revisa ADR-030 §C): cada uno responde de lo que acredita, y
      un tenant cualquiera de Entra no responde de una cuenta de Google.

    Returns:
        El ``id`` del usuario.

    Raises:
        CuentaDeOtroProveedorError: el correo es de una cuenta de otro proveedor.
        CuentaDesactivadaError: la cuenta encontrada está desactivada.
    """
    email_limpio = email.strip().lower() if email else ""
    with connect() as c:
        row = c.execute(
            "SELECT id, deactivated_at FROM users WHERE oauth_provider = %s AND oauth_sub = %s",
            (oauth_provider, oauth_sub),
        ).fetchone()
        if row:
            if row[1] is not None:
                raise CuentaDesactivadaError(int(row[0]))
            return int(row[0])

        # Si el email ya existe (usuario previo sin OAuth), vincular.
        #
        # El proveedor acaba de demostrar que quien entra controla ese buzón,
        # así que la cuenta queda verificada. Si **no** lo estaba, su contraseña
        # la puso alguien que nunca lo demostró —quizá un tercero que se dio de
        # alta con este correo antes que su dueño— y se borra: sobrevivir a la
        # vinculación le daría a ese tercero una llave de la cuenta real
        # (RFC 2026-10-21-alta-con-contrasena-tras-concesion §4).
        if email_limpio:
            # `FOR UPDATE` + `lower(email)`: dos callbacks a la vez o una cuenta
            # existente con mayúsculas distintas no pueden abrir una segunda fila
            # ni saltar el control de proveedor o de segundo factor.
            filas = c.execute(
                "SELECT id, oauth_provider, deactivated_at FROM users "
                "WHERE lower(email) = lower(%s) ORDER BY id FOR UPDATE",
                (email_limpio,),
            ).fetchall()
            for existente in filas:
                if existente[1] and existente[1] != oauth_provider:
                    raise CuentaDeOtroProveedorError(int(existente[0]), str(existente[1]))
                if existente[2] is not None:
                    raise CuentaDesactivadaError(int(existente[0]))
            if filas:
                row = filas[0]
                c.execute(
                    "UPDATE users SET oauth_provider = %s, oauth_sub = %s, "
                    "display_name = COALESCE(%s, display_name), "
                    "password_hash = CASE WHEN email_verified_at IS NULL "
                    "THEN NULL ELSE password_hash END, "
                    "email_verified_at = COALESCE(email_verified_at, NOW()) "
                    "WHERE id = %s",
                    (oauth_provider, oauth_sub, display_name, row[0]),
                )
                return int(row[0])

        cur = c.execute(
            "INSERT INTO users (email, oauth_provider, oauth_sub, display_name, created_at) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (email_limpio or None, oauth_provider, oauth_sub, display_name, now_utc_iso()),
        )
        return int(cur.fetchone()[0])


def create_user(
    *,
    email: str,
    password_hash: str,
    display_name: str | None = None,
) -> int:
    """Crea un usuario local (email + password) y devuelve su ``id``.

    Pensado para el alta self-service (``POST /auth/register``). El ``email``
    tiene constraint ``UNIQUE``: si ya existe, el motor lanza ``IntegrityError``.
    Para un error limpio (409), el caller debe verificar antes con
    :func:`get_user_by_email`.
    """
    with connect() as c:
        cur = c.execute(
            "INSERT INTO users (email, password_hash, display_name, created_at) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (email, password_hash, display_name, now_utc_iso()),
        )
        return int(cur.fetchone()[0])


def get_user_by_id(user_id: int, *, include_deactivated: bool = False) -> UsuarioPorId | None:
    """Devuelve un dict con los datos del usuario o None.

    Por el pool de lectura (autocommit: un viaje) y no por el de escritura
    (BEGIN, SELECT y COMMIT: tres): lo llaman cada petición con API key
    (``api/auth.py``) y ``/notifications``. ``connect()`` no es reentrante
    —siempre abre su propia transacción—, así que antes tampoco veía escrituras
    sin confirmar de quien lo llamara: lee exactamente lo mismo.
    """
    with connect_read() as c:
        sql = f"SELECT {_COLUMNAS_POR_ID} FROM users WHERE id = %s"
        if not include_deactivated:
            sql += " AND deactivated_at IS NULL"
        filas = typed_rows(UsuarioPorId, rows_to_dicts(c.execute(sql, (user_id,))))
    return filas[0] if filas else None


def get_active_user_by_id(user_id: int) -> UsuarioActivo | None:
    """La cuenta activa ``user_id``, sin ``password_hash``: el rol del MCP no puede leerlo."""
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLUMNAS_ACTIVA_POR_EMAIL_CI} FROM users "
            "WHERE id = %s AND deactivated_at IS NULL",
            (user_id,),
        )
        filas = typed_rows(UsuarioActivo, rows_to_dicts(cur))
    return filas[0] if filas else None


def get_user_by_email(
    email: str, *, include_deactivated: bool = False, o_en_minusculas: bool = False
) -> UsuarioPorEmail | None:
    """Busca usuario por email (pool de lectura, como :func:`get_user_by_id`).

    Con ``o_en_minusculas``, si no hay cuenta con el correo tal cual vale la que lo tenga
    en minúsculas. Las dos formas van en una sola consulta para que el login haga el mismo
    trabajo haya o no cuenta.
    """
    formas = [email, email.strip().lower()] if o_en_minusculas else [email]
    sql = f"SELECT {_COLUMNAS_POR_EMAIL} FROM users WHERE email = ANY(%s)"
    if not include_deactivated:
        sql += " AND deactivated_at IS NULL"
    with connect_read() as c:
        cur = c.execute(sql + " ORDER BY (email = %s) DESC LIMIT 1", (formas, email))
        filas = typed_rows(UsuarioPorEmail, rows_to_dicts(cur))
    return filas[0] if filas else None


def get_users_by_email_ci(
    email: str, *, include_deactivated: bool = False
) -> list[UsuarioPorEmailCi]:
    """Cuentas cuyo correo coincide sin distinguir mayúsculas, por ``id``.

    El alta self-service no canonicaliza el correo y ``users.email`` es único
    solo con su capitalización exacta, así que ``Ana@x.es`` y ``ana@x.es`` pueden
    existir a la vez. El login del MCP compara sin mayúsculas; quien opere a
    mano (``scripts/mcp_revocar.py``) debe poder alcanzar las mismas cuentas, y
    por eso devuelve todas las que casan, no una.
    """
    sql = f"SELECT {_COLUMNAS_POR_EMAIL_CI} FROM users WHERE lower(email) = lower(%s)"
    if not include_deactivated:
        sql += " AND deactivated_at IS NULL"
    with connect_read() as c:
        cur = c.execute(sql + " ORDER BY id", (email,))
        return typed_rows(UsuarioPorEmailCi, rows_to_dicts(cur))


def get_active_user_by_email_ci(
    email: str, *, solo_verificadas: bool = False
) -> UsuarioActivo | None:
    """Busca una cuenta activa por correo, sin distinguir mayúsculas.

    Pensado para el alta de miembros de organizaciones por correo: el alta
    self-service (``POST /auth/register``) no canonicaliza el valor antes de
    guardarlo, así que una comparación exacta puede fallar por diferencias de
    capitalización. No se usa en login para no tocar ese comportamiento.

    ``solo_verificadas`` deja fuera la cuenta cuyo buzón nadie ha demostrado
    (``email_verified_at IS NULL``, la del alta cerrada pendiente del enlace):
    su contraseña pudo fijarla un tercero, y meterla en una organización antes
    de verificar la daría por buena.
    """
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLUMNAS_ACTIVA_POR_EMAIL_CI} FROM users "
            "WHERE lower(email) = lower(%s) AND deactivated_at IS NULL "
            "AND (NOT %s OR email_verified_at IS NOT NULL)",
            (email, solo_verificadas),
        )
        filas = typed_rows(UsuarioActivo, rows_to_dicts(cur))
    return filas[0] if filas else None


def is_admin(user_id: int) -> bool:
    """Devuelve True si el usuario tiene el flag is_admin activo.

    Por el pool de escritura a propósito, como :func:`admin_granted_by`: el
    callback OAuth los lee justo después de ``get_or_create_oauth_user`` y
    ``set_admin`` en la misma petición, y deciden autorización.
    """
    with connect() as c:
        row = c.execute("SELECT is_admin FROM users WHERE id = %s", (user_id,)).fetchone()
        return bool(row and row[0])


def admin_granted_by(user_id: int) -> str | None:
    """Origen de la concesión de admin: ``'panel'``, ``'oauth'`` o ``None``.

    ``None`` significa "procedencia desconocida": son las concesiones
    anteriores a la migración v75, que no se degradan automáticamente porque
    no se puede saber quién las hizo.
    """
    with connect() as c:
        row = c.execute("SELECT admin_granted_by FROM users WHERE id = %s", (user_id,)).fetchone()
        return str(row[0]) if row and row[0] else None


def set_admin(user_id: int, is_admin_value: bool, granted_by: str | None = None) -> None:
    """Actualiza el flag ``is_admin`` y registra de dónde vino la concesión.

    ``granted_by`` responde a la pregunta que ``users.is_admin`` no podía
    contestar por ser un booleano sin procedencia: sin saber *quién* concedió
    el flag no se puede decidir quién puede retirarlo. Al degradar se limpia,
    para que un ``is_admin = 0`` no arrastre el origen de una concesión que ya
    no existe.
    """
    with connect() as c:
        c.execute(
            "UPDATE users SET is_admin = %s, admin_granted_by = %s WHERE id = %s",
            (1 if is_admin_value else 0, granted_by if is_admin_value else None, user_id),
        )


def set_display_name(user_id: int, display_name: str) -> None:
    """Cambia el nombre visible de una cuenta activa."""
    with connect() as c:
        c.execute(
            "UPDATE users SET display_name = %s WHERE id = %s AND deactivated_at IS NULL",
            (display_name, user_id),
        )


def set_cargo(user_id: int, cargo: str | None) -> None:
    """Cambia el cargo que ve el equipo; ``None`` lo quita."""
    with connect() as c:
        c.execute(
            "UPDATE users SET cargo = %s WHERE id = %s AND deactivated_at IS NULL",
            (cargo, user_id),
        )


def set_admin_by_email(email: str, *, is_admin: bool) -> None:
    """Promueve o degrada un usuario por email."""
    with connect() as c:
        c.execute(
            "UPDATE users SET is_admin = %s WHERE email = %s",
            (1 if is_admin else 0, email),
        )


def list_users(limit: int = 200, *, include_deactivated: bool = False) -> list[UsuarioListado]:
    """Devuelve todos los usuarios registrados con su último uso.

    El último uso es lo más reciente entre el inicio de sesión y la última
    petición de una sesión: esta se renueva sin volver a entrar y dura semanas.
    """
    with connect_read() as c:
        where = "" if include_deactivated else "WHERE u.deactivated_at IS NULL "
        cur = c.execute(
            "SELECT u.id, u.email, u.display_name, u.oauth_provider, u.is_admin, "
            "       u.created_at, u.deactivated_at, "
            "       MAX(a.logged_in_at) AS last_access, "
            "       GREATEST(MAX(a.logged_in_at), "
            "                (SELECT MAX(se.last_seen_at) FROM sessions se "
            "                  WHERE se.user_id = u.id)) AS ultimo_uso, "
            # La misma clave que `db.email_supresion.hash_de_email`.
            "       (SELECT s.motivo FROM email_supresiones s WHERE s.email_hash = "
            "        encode(sha256(convert_to(lower(btrim(u.email)), 'UTF8')), 'hex')) "
            "         AS correo_suspendido "
            "FROM users u "
            "LEFT JOIN access_log a ON a.user_id = u.id "
            f"{where}"
            "GROUP BY u.id "
            "ORDER BY ultimo_uso DESC NULLS LAST "
            "LIMIT %s",
            (limit,),
        )
        return typed_rows(UsuarioListado, rows_to_dicts(cur))


def ultimo_uso(user_id: int) -> str | None:
    """El de :func:`list_users`, para una sola persona."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT GREATEST((SELECT MAX(logged_in_at) FROM access_log WHERE user_id = %s), "
            "                (SELECT MAX(last_seen_at) FROM sessions WHERE user_id = %s))",
            (user_id, user_id),
        ).fetchone()
    return fila[0] if fila else None


def deactivate_user(user_id: int) -> None:
    """Soft-delete: marca deactivated_at sin borrar datos ni audit trail.

    Sus webhooks quedan inactivos y sus invitaciones pendientes, anuladas: ya no
    hay quien responda de ellos. Tampoco conserva el rol de administrador.
    Reactivar la cuenta no recupera nada de eso.
    """
    with connect() as c:
        c.execute(
            "UPDATE users SET deactivated_at = COALESCE(deactivated_at, %s), "
            "is_admin = 0, admin_granted_by = NULL WHERE id = %s",
            (now_utc_iso(), user_id),
        )
        OrganizationRepository.retirar_huellas_de_gestor(c, user_id)


def reactivate_user(user_id: int) -> None:
    """Revierte un soft-delete (operación administrativa).

    Vuelve sin el rol de administrador aunque la baja no se lo quitara: darlo es
    una decisión aparte.
    """
    with connect() as c:
        c.execute(
            "UPDATE users SET deactivated_at = NULL, is_admin = 0, admin_granted_by = NULL "
            "WHERE id = %s AND deactivated_at IS NOT NULL",
            (user_id,),
        )


def anonymize_user(user_id: int) -> None:
    """Anonimiza PII del usuario (GDPR Art.17 erasure).

    - Desactiva la cuenta si no lo estaba, y con ella sus webhooks, sus invitaciones
      pendientes y su rol de administrador.
    - Nullifica email, display_name, cargo, oauth_sub y password_hash en users.
    - Nullifica email en access_log.
    - Revoca la concesión de acceso a ese correo y borra la dirección de ella, salvo
      que quede otra cuenta con el mismo.
    - Conserva el esqueleto de auditoría (user_id, auth_method, logged_in_at).
    """
    concesion: int | None = None
    with connect() as c:
        fila = c.execute("SELECT email FROM users WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
        c.execute(
            "UPDATE users SET email = NULL, display_name = NULL, cargo = NULL, oauth_sub = NULL, "
            "password_hash = NULL, is_admin = 0, admin_granted_by = NULL, "
            "deactivated_at = COALESCE(deactivated_at, %s) WHERE id = %s",
            (now_utc_iso(), user_id),
        )
        c.execute(
            "UPDATE access_log SET email = NULL WHERE user_id = %s",
            (user_id,),
        )
        OrganizationRepository.retirar_huellas_de_gestor(c, user_id)
        # `users.email` distingue mayúsculas y la concesión no: vale para las dos cuentas.
        if (
            fila
            and fila[0]
            and not c.execute(
                "SELECT 1 FROM users WHERE lower(btrim(email)) = lower(btrim(%s)) LIMIT 1",
                (fila[0],),
            ).fetchone()
        ):
            concesion = olvidar_correo(c, str(fila[0]))
    if concesion is not None:
        anotar_olvido(concesion)


def log_access(
    *,
    auth_method: str,
    user_id: int | None = None,
) -> None:
    """Registra un inicio de sesión en ``access_log``.

    La columna ``email`` no se rellena: ese dato personal ya está en ``users``
    y ``user_id`` basta para reconstruir los accesos.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO access_log (user_id, auth_method, logged_in_at) VALUES (%s, %s, %s)",
            (user_id, auth_method, now_utc_iso()),
        )


def export_account(user_id: int) -> list[dict[str, object]]:
    """La fila de ``users`` de la persona para el export RGPD, sin credenciales.

    Columnas enumeradas a propósito: ``password_hash`` no sale de aquí.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, email, display_name, cargo, oauth_provider, oauth_sub, created_at::text, "
            "email_verified_at::text, deactivated_at::text FROM users WHERE id = %s",
            (user_id,),
        )
        return rows_to_dicts(cur)


def export_access_log(user_id: int) -> list[dict[str, object]]:
    """Inicios de sesión de la persona (``access_log``) para el export RGPD."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, user_id, email, auth_method, logged_in_at::text AS logged_in_at "
            "FROM access_log WHERE user_id = %s ORDER BY id DESC LIMIT 5000",
            (user_id,),
        )
        return rows_to_dicts(cur)
