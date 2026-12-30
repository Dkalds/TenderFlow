"""Repository para api_keys."""

from __future__ import annotations

from typing import Any, TypedDict

from psycopg import Connection

from db.connection import _PgConnAdapter
from db.database import connect, connect_read, get_table_columns, now_utc_iso
from db.repositories.base import rows_to_dicts
from observability.logging import get_logger

log = get_logger(__name__)


class ClaveActiva(TypedDict):
    """Lo que devuelve :meth:`ApiKeyRepository.get_by_hash` (nunca el hash)."""

    id: int
    #: Texto ISO; ``None`` si no caduca o si el esquema aún no tiene la columna.
    expires_at: str | None
    user_id: int | None
    scopes: str


class ClaveRotable(TypedDict):
    """Lo que devuelve :meth:`ApiKeyRepository.get_rotatable`."""

    user_id: int | None
    name: str
    scopes: str
    created_at: str | None
    expires_at: str | None
    tier: str | None
    organization_id: int | None


class ClaveRevocada(TypedDict):
    """Lo que devuelve :meth:`ApiKeyRepository.revoke_by_id`."""

    id: int
    name: str
    user_id: int | None


# Columnas de ``api_keys``, leídas una vez por proceso: ``get_by_hash`` corre en
# cada petición con API key y la consulta a ``information_schema`` costaba un
# viaje más a la BD cada vez. Las columnas solo cambian con una migración, que
# reinicia el proceso al desplegar.
_COLUMNAS_API_KEYS: frozenset[str] | None = None


class FilaAuthApiKey(TypedDict):
    """Proyección única para validar una API key y su titular activo."""

    id: int
    key_hash: str
    expires_at: str | None
    user_id: int | None
    scopes: str
    #: Organización dueña; ``None`` en una clave personal.
    organization_id: int | None
    owner: dict[str, object] | None
    #: Hay una concesión viva para el correo del titular o su dominio.
    concedido: bool


def traspasar_claves_de_organizacion(
    conn: _PgConnAdapter | Connection[tuple[object, ...]],
    user_id: int,
    organization_id: int | None = None,
) -> int:
    """Pasa las claves de organización de ``user_id`` a otra persona que las gestione.

    Una clave de organización es dato corporativo y sobrevive a quien la creó
    (ADR-030 §D), pero toda clave activa necesita un ``user_id`` (v183): el de su
    responsable. Cuando esa persona sale, pierde el rol o se da de baja, el
    responsable pasa a ser otro owner —o admin, si no queda ninguno— activo. Si
    no hay nadie, la clave se apaga: nadie podría revocarla.

    Corre en la transacción de quien llama. ``organization_id`` acota a una; sin
    él, todas. ``created_by`` no cambia. Devuelve cuántas se traspasaron o apagaron.
    """
    return int(
        conn.execute(
            "UPDATE api_keys k SET user_id = COALESCE(s.relevo, k.user_id), "
            "is_active = CASE WHEN s.relevo IS NULL THEN 0 ELSE 1 END "
            "FROM (SELECT a.id, (SELECT m.user_id FROM organization_memberships m "
            "        JOIN users u ON u.id = m.user_id AND u.deactivated_at IS NULL "
            "        WHERE m.organization_id = a.organization_id AND m.user_id <> a.user_id "
            "        AND m.status = 'active' AND m.role IN ('owner', 'admin') "
            "        ORDER BY (m.role = 'owner') DESC, m.created_at, m.user_id LIMIT 1) AS relevo "
            "      FROM api_keys a WHERE a.user_id = %s AND a.is_active = 1 "
            "      AND a.organization_id IS NOT NULL "
            "      AND (%s::integer IS NULL OR a.organization_id = %s)) s "
            "WHERE k.id = s.id",
            (user_id, organization_id, organization_id),
        ).rowcount
    )


class ApiKeyRepository:
    # ── Lookups ──────────────────────────────────────────────

    def lookup_for_auth(self, key_hash: str) -> FilaAuthApiKey | None:
        """Lee la clave activa, su hash almacenado y su titular activo en una consulta.

        Sustituye las tres lecturas por petición de ``api/auth.py``
        (``get_by_hash`` + ``get_stored_hash`` + ``get_user_by_id``) por un
        único ``LEFT JOIN`` sobre el pool de lectura, manteniendo todas las
        comprobaciones de revocación, hash en tiempo constante, caducidad y
        titular activo.

        ``concedido`` repite la condición de ``db.access_grants.is_access_granted``
        para no pagar otro viaje a la base en cada petición.
        """
        global _COLUMNAS_API_KEYS
        with connect_read() as c:
            cols_info = _COLUMNAS_API_KEYS
            if cols_info is None:
                cols_info = frozenset(get_table_columns(c, "api_keys"))
                if cols_info:  # una tabla aún sin crear no se recuerda
                    _COLUMNAS_API_KEYS = cols_info
            tiene_user_id = "user_id" in cols_info
            select_parts = [
                "k.id",
                "k.key_hash",
                "k.expires_at" if "expires_at" in cols_info else "NULL AS expires_at",
                "k.user_id" if tiene_user_id else "NULL AS user_id",
                "k.scopes" if "scopes" in cols_info else "'*' AS scopes",
                "k.organization_id" if "organization_id" in cols_info else "NULL",
            ]
            if tiene_user_id:
                select_parts.extend(["u.id", "u.email", "u.display_name", "u.is_admin"])
                select_parts.append(
                    "EXISTS (SELECT 1 FROM access_grants g WHERE g.active AND ("
                    "(g.kind = 'email' AND g.value = lower(btrim(u.email))) OR "
                    "(g.kind = 'domain' AND g.value = split_part(lower(btrim(u.email)), '@', 2))))"
                )
                join_sql = " LEFT JOIN users u ON u.id = k.user_id AND u.deactivated_at IS NULL"
            else:
                select_parts.extend(["NULL", "NULL", "NULL", "NULL", "FALSE"])
                join_sql = ""
            row = c.execute(
                "SELECT "
                + ", ".join(select_parts)
                + " FROM api_keys k"
                + join_sql
                + " WHERE k.key_hash = %s AND k.is_active = 1",
                (key_hash,),
            ).fetchone()
        if row is None:
            return None
        owner: dict[str, object] | None = None
        if row[6] is not None:
            owner = {
                "id": int(row[6]),
                "email": row[7],
                "display_name": row[8],
                "is_admin": row[9],
            }
        return {
            "id": int(row[0]),
            "key_hash": str(row[1]),
            "expires_at": str(row[2]) if row[2] is not None else None,
            "user_id": int(row[3]) if row[3] is not None else None,
            "scopes": str(row[4] or "*"),
            "organization_id": int(row[5]) if row[5] is not None else None,
            "owner": owner,
            "concedido": bool(row[10]),
        }

    def get_by_hash(self, key_hash: str) -> ClaveActiva | None:
        global _COLUMNAS_API_KEYS
        with connect_read() as c:
            cols_info = _COLUMNAS_API_KEYS
            if cols_info is None:
                cols_info = frozenset(get_table_columns(c, "api_keys"))
                if cols_info:  # una tabla aún sin crear no se recuerda
                    _COLUMNAS_API_KEYS = cols_info
            select_parts = [
                "id",
                "expires_at" if "expires_at" in cols_info else "NULL AS expires_at",
                "user_id" if "user_id" in cols_info else "NULL AS user_id",
            ]
            if "scopes" in cols_info:
                select_parts.append("scopes")
            else:
                select_parts.append("'*' AS scopes")
            row = c.execute(
                "SELECT " + ", ".join(select_parts) + " FROM api_keys "
                "WHERE key_hash = %s AND is_active = 1",
                (key_hash,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "expires_at": row[1],
            "user_id": row[2],
            "scopes": row[3] if len(row) > 3 else "*",
        }

    def get_stored_hash(self, key_id: int) -> str | None:
        """Devuelve el ``key_hash`` almacenado para validación en tiempo constante."""
        with connect_read() as c:
            row = c.execute("SELECT key_hash FROM api_keys WHERE id = %s", (key_id,)).fetchone()
        return str(row[0]) if row else None

    def get_rotatable(self, key_id: int) -> ClaveRotable | None:
        """Devuelve ``{user_id, name, scopes, expires_at}`` de una key rotable, o ``None``.

        Rotable = existe, sigue activa y no ha caducado. El filtro no es
        cosmético: mientras la rotación se autenticaba con la propia key
        (``require_api_key`` → ``lookup_active_key``) solo se podía rotar una
        credencial viva. Al mover el endpoint a step-up por sesión, esa
        garantía se perdía — bastaba con conocer el id de una key revocada
        para acuñar otra activa con sus mismos scopes, anulando tanto la
        revocación manual como la automática del webhook de secret scanning de
        GitHub (``api/routes/security.py``) y la del alta de baja de un usuario.
        """
        with connect_read() as c:
            row = c.execute(
                "SELECT user_id, name, scopes, expires_at, tier, organization_id, created_at "
                "FROM api_keys "
                "WHERE id = %s AND is_active = 1 "
                "AND (expires_at IS NULL OR expires_at > %s)",
                (key_id, now_utc_iso()),
            ).fetchone()
        if not row:
            return None
        return {
            "user_id": int(row[0]) if row[0] is not None else None,
            "name": str(row[1]),
            "scopes": str(row[2] or "*"),
            "expires_at": str(row[3]) if row[3] is not None else None,
            "tier": str(row[4]) if row[4] is not None else None,
            "organization_id": int(row[5]) if row[5] is not None else None,
            "created_at": str(row[6]) if row[6] is not None else None,
        }

    def list_for_organization(self, organization_id: int) -> list[dict[str, object]]:
        """Las claves de una organización, sin hash ni token; la más reciente primero.

        ``autor_fuera`` dice que quien la creó ya no gestiona la organización:
        pudo quedarse con el secreto, así que toca rotarla.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT k.id, k.name, k.scopes, k.created_at, k.expires_at, k.last_used, "
                "k.is_active, COALESCE(k.tier, 'standard') AS tier, "
                "u.display_name AS creada_por, "
                "NOT EXISTS (SELECT 1 FROM organization_memberships m "
                "            JOIN users mu ON mu.id = m.user_id AND mu.deactivated_at IS NULL "
                "            WHERE m.organization_id = k.organization_id "
                "            AND m.user_id = k.created_by AND m.status = 'active' "
                "            AND m.role IN ('owner', 'admin')) AS autor_fuera "
                "FROM api_keys k LEFT JOIN users u ON u.id = k.created_by "
                "WHERE k.organization_id = %s ORDER BY k.created_at DESC, k.id DESC",
                (organization_id,),
            )
            return rows_to_dicts(cur)

    def get_all_for_user(self, user_id: int) -> list[dict[str, Any]]:
        """Lista las keys **personales** del usuario. Nunca incluye el hash ni el token.

        Devuelve ``id`` porque es el único identificador con el que el dueño
        puede señalar qué key rotar: ``POST /me/keys/rotate`` lo exige desde
        que pasó a step-up por sesión, y sin este campo no había forma de
        obtenerlo — el endpoint quedaba inalcanzable desde la UI.
        """
        with connect_read() as c:
            try:
                cur = c.execute(
                    # `tier` desde C2.3: sin él, la pantalla de Ajustes no
                    # puede decir qué límite tiene cada clave, y el usuario
                    # descubre su tier por un 429. `last_used` para decidir
                    # cuál revocar: una clave que nadie usa desde hace meses
                    # es la primera candidata. La más reciente primero: tras
                    # rotar, la nueva queda arriba.
                    "SELECT id, name, created_at, expires_at, last_used, is_active, "
                    "COALESCE(tier, 'standard') AS tier "
                    "FROM api_keys WHERE user_id = %s AND organization_id IS NULL "
                    "ORDER BY created_at DESC, id DESC",
                    (user_id,),
                )
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, r, strict=False)) for r in cur.fetchall()]
            except Exception:
                # No devolver [] en silencio: una lista vacía por fallo de BD es
                # indistinguible de "este usuario no tiene keys" y provocaría un
                # export GDPR silenciosamente incompleto.
                log.warning("api_keys_list_for_user_failed", user_id=user_id, exc_info=True)
                raise

    # ── Listings ─────────────────────────────────────────────

    def list_all(self, *, limit: int = 500) -> list[dict[str, Any]]:
        """Lista las API keys de la instancia con su dueño. Nunca el hash ni el token.

        Es lo que lee Ops > Accesos y claves: hasta 2026-10 no había ninguna
        pantalla desde la que ver las claves de otros, y en producción había 89
        activas sin dueño ni caducidad que nadie podía revocar. ``prefix`` son
        los ocho primeros caracteres del token —los que el integrador reconoce
        en su configuración— y no bastan para autenticar.

        ``estado`` se calcula aquí, con el mismo reloj que usa la validación
        (``expires_at`` contra ``now_utc_iso()``): una clave con ``is_active = 1``
        pero caducada no abre nada, y pintarla como «activa» engañaría a quien
        decide qué revocar. Las vivas primero; dentro, la más reciente arriba.
        """
        ahora = now_utc_iso()
        with connect_read() as c:
            cur = c.execute(
                "SELECT k.id, k.name, k.prefix, k.tier, k.scopes, k.user_id, "
                "u.email AS owner_email, u.display_name AS owner_name, "
                "(u.deactivated_at IS NOT NULL) AS owner_deactivated, "
                "k.organization_id, k.created_at, k.expires_at, k.last_used, k.is_active, "
                "CASE WHEN k.is_active = 0 THEN 'revocada' "
                "     WHEN k.expires_at IS NOT NULL AND k.expires_at <= %s THEN 'caducada' "
                "     ELSE 'activa' END AS estado "
                "FROM api_keys k LEFT JOIN users u ON u.id = k.user_id "
                "ORDER BY (k.is_active = 1 AND (k.expires_at IS NULL OR k.expires_at > %s)) DESC, "
                "k.created_at DESC, k.id DESC "
                "LIMIT %s",
                (ahora, ahora, limit),
            )
            return rows_to_dicts(cur)

    def resumen_instancia(self) -> dict[str, int]:
        """Cuántas claves hay y cuántas vivas carecen de dueño o de caducidad.

        Se cuenta sobre la tabla entera, no sobre la página que devuelve
        :meth:`list_all`: con el listado recortado, contar en el cliente daría
        una cifra que no es la de la instancia.
        """
        ahora = now_utc_iso()
        with connect_read() as c:
            fila = c.execute(
                "SELECT count(*), "
                "count(*) FILTER (WHERE vivas), "
                "count(*) FILTER (WHERE vivas AND user_id IS NULL), "
                "count(*) FILTER (WHERE vivas AND expires_at IS NULL) "
                "FROM (SELECT user_id, expires_at, "
                "      (is_active = 1 AND (expires_at IS NULL OR expires_at > %s)) AS vivas "
                "      FROM api_keys) k",
                (ahora,),
            ).fetchone()
        total, activas, sin_dueno, sin_caducidad = (int(v or 0) for v in fila)
        return {
            "total": total,
            "activas": activas,
            "activas_sin_dueno": sin_dueno,
            "activas_sin_caducidad": sin_caducidad,
        }

    # ── Mutations ────────────────────────────────────────────

    def update_last_used(self, key_id: int) -> None:
        try:
            with connect() as c:
                c.execute(
                    "UPDATE api_keys SET last_used = %s WHERE id = %s",
                    (now_utc_iso(), key_id),
                )
        except Exception:
            log.debug("api_key_update_last_used_failed", key_id=key_id, exc_info=True)

    def insert(
        self,
        *,
        key_hash: str,
        name: str,
        scopes: str,
        prefix: str,
        user_id: int,
        expires_at: str,
        tier: str | None = None,
        organization_id: int | None = None,
    ) -> None:
        """Inserta una API key pre-hasheada respetando columnas presentes.

        Es el único ``INSERT INTO api_keys`` del código de producción, y exige
        dueño y caducidad. Hasta 2026-10 los dos eran opcionales —y había un
        ``create()`` al lado que no aceptaba ninguno de los dos—: en producción
        se acumularon 89 claves activas sin usuario ni ``expires_at``, que no se
        revocan al dar de baja a nadie y no caducan nunca. El tipo ya lo pide;
        la comprobación cubre a quien llegue con un ``0`` o una cadena vacía.
        La restricción en la propia tabla (``NOT NULL``) necesita una migración.
        """
        if not user_id or user_id < 1:
            raise ValueError("Una clave de API necesita dueño (user_id).")
        if not expires_at:
            raise ValueError("Una clave de API necesita caducidad (expires_at).")
        now = now_utc_iso()
        with connect() as c:
            cols = get_table_columns(c, "api_keys")
            fields = ["key_hash", "name", "created_at", "is_active"]
            values: list[object] = [key_hash, name, now, 1]

            if "scopes" in cols:
                fields.append("scopes")
                values.append(scopes)
            if "user_id" in cols:
                fields.append("user_id")
                values.append(user_id)
            if "prefix" in cols:
                fields.append("prefix")
                values.append(prefix)
            if "expires_at" in cols:
                fields.append("expires_at")
                values.append(expires_at)
            if tier is not None:
                fields.append("tier")
                values.append(tier)
            if organization_id is not None:
                fields.extend(["organization_id", "created_by"])
                values.extend([organization_id, user_id])

            placeholders = ",".join(["%s"] * len(fields))
            c.execute(
                "INSERT INTO api_keys (" + ", ".join(fields) + ") VALUES (" + placeholders + ")",
                values,
            )

    def revoke(self, key_hash: str) -> bool:
        with connect() as c:
            cur = c.execute("UPDATE api_keys SET is_active = 0 WHERE key_hash = %s", (key_hash,))
            return bool(cur.rowcount)

    def revoke_for_user(self, key_id: int, user_id: int) -> bool:
        """Revoca una key **del usuario**. ``False`` si no existe o es de otro.

        El dueño va en el ``WHERE`` y no en una lectura previa: comprobar y
        luego actualizar deja una ventana, y además así un id ajeno y uno
        inexistente responden igual. Revocar una ya revocada cuenta como
        hecho (la fila casa aunque el valor no cambie).
        """
        with connect() as c:
            cur = c.execute(
                "UPDATE api_keys SET is_active = 0 "
                "WHERE id = %s AND user_id = %s AND organization_id IS NULL",
                (key_id, user_id),
            )
            return bool(cur.rowcount)

    def revoke_for_organization(self, key_id: int, organization_id: int) -> bool:
        """Como :meth:`revoke_for_user`, para una clave de la organización."""
        with connect() as c:
            cur = c.execute(
                "UPDATE api_keys SET is_active = 0 WHERE id = %s AND organization_id = %s",
                (key_id, organization_id),
            )
            return bool(cur.rowcount)

    def revoke_by_id(self, key_id: int) -> ClaveRevocada | None:
        """Revoca una API key por su ID interno, sea de quien sea.

        Es la revocación de administración: no filtra por dueño, al contrario
        que :meth:`revoke_for_user`. Devuelve ``{id, name, user_id}`` de la fila
        para que quien audita sepa de quién era, o ``None`` si el id no existe.
        Revocar una ya revocada devuelve la fila: el estado pedido es el que hay.
        """
        with connect() as c:
            fila = c.execute(
                "UPDATE api_keys SET is_active = 0 WHERE id = %s RETURNING id, name, user_id",
                (key_id,),
            ).fetchone()
        if fila is None:
            return None
        return {
            "id": int(fila[0]),
            "name": str(fila[1]),
            "user_id": int(fila[2]) if fila[2] is not None else None,
        }

    def deactivate_by_id(self, key_id: int) -> None:
        """Desactiva una key por ID y actualiza ``last_used`` (GDPR)."""
        with connect() as c:
            c.execute(
                "UPDATE api_keys SET is_active = 0, last_used = %s WHERE id = %s",
                (now_utc_iso(), key_id),
            )

    def deactivate_all_for_user(self, user_id: int) -> int:
        """Desactiva todas las keys personales del usuario (GDPR y baja de la cuenta).

        Las de organización no son suyas: pasan antes a otro responsable.
        """
        with connect() as c:
            try:
                traspasar_claves_de_organizacion(c, user_id)
                cur = c.execute(
                    "UPDATE api_keys SET is_active = 0, last_used = %s "
                    "WHERE user_id = %s AND organization_id IS NULL",
                    (now_utc_iso(), user_id),
                )
                return int(cur.rowcount)
            except Exception:
                # Camino GDPR de borrado de cuenta: devolver 0 en silencio deja
                # keys vivas de una cuenta que el usuario cree eliminada.
                log.warning("api_keys_deactivate_all_failed", user_id=user_id, exc_info=True)
                return 0

    def set_expiry(self, key_id: int, expires_at: str) -> None:
        """Establece ``expires_at`` en una API key (rotación con grace period)."""
        with connect() as c:
            cols_info = get_table_columns(c, "api_keys")
            if "expires_at" in cols_info:
                c.execute(
                    "UPDATE api_keys SET expires_at = %s WHERE id = %s",
                    (expires_at, key_id),
                )

    def vivas_por_prefijo(self, prefix: str) -> list[int]:
        """Ids de las claves vivas con ese prefijo (los ocho primeros caracteres).

        Quien tiene el token pero no ``API_HMAC_SECRET`` —un job de Actions— no
        puede calcular su hash: así encuentra su fila. El prefijo no autentica.
        """
        with connect_read() as c:
            filas = c.execute(
                "SELECT id FROM api_keys WHERE prefix = %s AND is_active = 1 "
                "AND (expires_at IS NULL OR expires_at > %s) ORDER BY id",
                (prefix, now_utc_iso()),
            ).fetchall()
        return [int(f[0]) for f in filas]

    def acortar_caducidad(self, key_id: int, hasta: str) -> bool:
        """Adelanta la caducidad de una clave viva; nunca la alarga ni la revive."""
        with connect() as c:
            cur = c.execute(
                "UPDATE api_keys SET expires_at = %s WHERE id = %s AND is_active = 1 "
                "AND (expires_at IS NULL OR expires_at > %s)",
                (hasta, key_id, hasta),
            )
            return bool(cur.rowcount)

    def revocar_sustitutas(self, key_id: int, desde: str) -> list[int]:
        """Revoca las copias de una clave emitidas después de ella y de ``desde``.

        Copia: mismo dueño, nombre y scopes. Devuelve los ids revocados.
        """
        with connect() as c:
            filas = c.execute(
                "UPDATE api_keys n SET is_active = 0 FROM api_keys v WHERE v.id = %s "
                "AND n.user_id = v.user_id AND n.name = v.name AND n.scopes = v.scopes "
                "AND n.id > v.id AND n.is_active = 1 AND n.created_at >= %s RETURNING n.id",
                (key_id, desde),
            ).fetchall()
        return [int(f[0]) for f in filas]

    def expirar_por_nombre(
        self, name: str, user_id: int, expires_at: str
    ) -> tuple[str | None, int] | None:
        """Pone ``expires_at`` a las claves vivas ``name`` de ``user_id``.

        Es la mitad de BD de ``scripts/rotate_api_keys.py`` (bajó aquí el
        2026-10-25, ADR-022): devuelve ``(scopes de la clave viva más reciente
        o None, claves marcadas)``, o ``None`` si a la tabla le faltan las
        columnas de seguridad (BD sin migrar). Solo las personales: la sustituta
        que crea el script lo es, y no reemplaza a una de organización.
        """
        with connect() as c:
            cols = get_table_columns(c, "api_keys")
            if not {"expires_at", "user_id", "scopes", "organization_id"}.issubset(cols):
                return None
            existing = c.execute(
                "SELECT scopes FROM api_keys WHERE name = %s AND user_id = %s AND is_active = 1 "
                "AND organization_id IS NULL "
                "AND (expires_at IS NULL OR expires_at > %s) ORDER BY id DESC LIMIT 1",
                (name, user_id, expires_at),
            ).fetchone()
            scopes = str(existing[0] or "*") if existing else None
            cur = c.execute(
                "UPDATE api_keys SET expires_at = %s "
                "WHERE name = %s AND user_id = %s AND is_active = 1 "
                "AND organization_id IS NULL "
                "AND (expires_at IS NULL OR expires_at > %s)",
                (expires_at, name, user_id, expires_at),
            )
            return scopes, int(cur.rowcount)


def tier_de_clave_por_hash(key_hash: str) -> tuple[bool, int | None]:
    """``(viva, límite por minuto)`` de esta API key (C2.3, D25).

    ``api_key_tiers`` existe desde ``v28`` con tres tiers sembrados y una
    columna ``tier`` en ``api_keys``, y **ninguna ruta ni middleware la leía**:
    una clave `free` y una `enterprise` recibían exactamente el mismo rate
    limit. Esta función es lo que faltaba para que el tier signifique algo.

    Devuelve:
        - ``(False, None)`` si la clave no existe, está revocada o caducó. El
          middleware solo abre un cubo propio para una clave viva: con una
          cabecera cualquiera, rotar valores estrenaba cuota en cada petición.
        - ``(True, límite)`` con el límite por minuto del tier.
        - ``(True, None)`` si el tier declara ``per_minute_limit = 0`` —que es
          como ``enterprise`` dice «sin límite»—. ``None`` significa «usa el
          default del middleware», no «cero requests»: confundir esas dos cosas
          dejaría fuera al tier que más paga.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT t.per_minute_limit FROM api_keys k "
            "LEFT JOIN api_key_tiers t ON t.tier = k.tier "
            "WHERE k.key_hash = %s AND k.is_active = 1 "
            "AND (k.expires_at IS NULL OR k.expires_at > %s) "
            "LIMIT 1",
            (key_hash, now_utc_iso()),
        ).fetchone()
    if not fila:
        return False, None
    limite = int(fila[0] or 0)
    return True, limite if limite > 0 else None
