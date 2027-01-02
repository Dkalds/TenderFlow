"""Repository para watchlist y pending_digests: ítems de seguimiento y digests.

La lectura por CPV y su matching viven en ``db/watchlist.py`` (ADR-022,
«Entidades con las dos caras»).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, TypedDict

from db.database import connect, connect_read
from db.repositories.base import ColaDeCorreo, rows_to_dicts, typed_rows
from db.sql_fragments import admite_empresas_sql
from observability.logging import get_logger

if TYPE_CHECKING:
    from db.repositories.follows import FavoritoListado

log = get_logger(__name__)


class ResumenDeUnDia(TypedDict):
    """Lo que se encoló un día para el correo agrupado de una persona."""

    dia: str
    frecuencia: str
    expedientes: int
    #: De esos, los que siguen sin salir.
    pendientes: int


class PlazoLicitacion(TypedDict):
    """Fechas de una licitación seguida, para los recordatorios de plazo."""

    id_externo: str
    titulo: str | None
    organo_contratacion: str | None
    fecha_limite: str | None
    fecha_fin: str | None
    fecha_publicacion: str | None


class FavoritoCalendario(TypedDict):
    """Favorito con alguna fecha de compromiso, para el calendario ICS."""

    id_externo: str
    titulo: str | None
    fecha_limite: str | None
    fecha_fin: str | None
    url: str | None


_WATCHLIST_LIC_COLS = (
    "id_externo, titulo, descripcion, organo_contratacion, "
    "cpv, importe, ccaa, estado, fecha_publicacion, url"
)

# ── Identidad (ADR-030 fase 3, v181) ─────────────────────────────────────────
#
# Cada tabla de usuario lleva ``user_id`` (la identidad interna) junto a
# ``user_key`` (la clave derivada del correo, en retirada). El predicado se
# escribe UNA vez y recibe siempre el par ``(user_id, user_id)``: la fila es del
# usuario si lleva su id, o si —sin id todavía, porque el backfill no pudo
# resolverla— lleva la clave que ``clave_legada_de_usuario(user_id)`` calcula en
# la base con su correo actual. Una fila con OTRO id y la misma clave no es
# suya: es lo que impide que quien registre después el correo antiguo herede
# los datos del anterior. Las columnas ``user_key`` se siguen escribiendo con
# esa misma función.
_IDENT = "(user_id = %s OR (user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))"


class WatchlistRepository:
    """Acceso a las tablas ``watchlist_cpv``, ``watchlist_items`` y ``pending_digests``."""

    # ── Recordatorios de plazos (``services/deadline_reminders.py``) ─────────
    # Bajaron aquí desde ese servicio el 2026-10-25 (ADR-022, ratchet TID251).
    # Devuelven tuplas y no dicts porque el servicio solo necesita unas columnas
    # y decide qué hacer con las filas sin organización (ver su docstring).

    def favoritos_con_organizacion(
        self, user_ids: Sequence[int]
    ) -> list[tuple[int, str, int | None, bool]]:
        """``(user_id, id_externo, organization_id, compartido)`` de esos usuarios.

        Sin los de quien ya no puede entrar en la organización del favorito: no
        lo ve ni lo puede borrar, y seguiría avisando para siempre.

        Una sola sentencia para todos: el job de recordatorios leía usuario a
        usuario. Es el predicado de ``_IDENT`` en lote: la fila es del usuario
        si lleva su id o, sin id, la clave que ``clave_legada_de_usuario`` da a
        su correo actual (los guardados bajo un correo anterior que el backfill
        no resolvió: sin ellos no tendrían recordatorio; para que lleguen aquí,
        :meth:`usuarios_con_favoritos` cuenta a sus dueños). Las dos ramas no se
        solapan (``user_id`` nulo o no), así que ``UNION ALL`` no duplica. Las
        filas legacy con ``organization_id IS NULL`` se devuelven tal cual: el
        servicio las cuenta y las descarta.
        """
        if not user_ids:
            return []
        ids = list(user_ids)
        with connect_read() as c:
            filas = c.execute(
                "SELECT f.user_id, f.id_externo, f.organization_id, f.visibility = 'organization' "
                "FROM (SELECT user_id, id_externo, organization_id, visibility "
                "      FROM watchlist_items WHERE user_id = ANY(%s::integer[]) "
                "      UNION ALL "
                "      SELECT u.id, w.id_externo, w.organization_id, w.visibility "
                "      FROM (SELECT id, clave_legada_de_usuario(id) AS clave "
                "            FROM unnest(%s::integer[]) AS t(id)) u "
                "      JOIN watchlist_items w ON w.user_id IS NULL AND w.user_key = u.clave) f "
                "WHERE f.organization_id IS NULL OR EXISTS ("
                "  SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id "
                "  WHERE m.organization_id = f.organization_id AND m.user_id = f.user_id "
                "    AND m.status = 'active' AND u.deactivated_at IS NULL)",
                (ids, ids),
            ).fetchall()
        return [
            (int(fila[0]), str(fila[1]), None if fila[2] is None else int(fila[2]), bool(fila[3]))
            for fila in filas
        ]

    def plazos_de_licitaciones(self, ids: list[str]) -> list[PlazoLicitacion]:
        """``titulo``, ``organo_contratacion`` y las tres fechas."""
        if not ids:
            return []
        with connect_read() as c:
            cur = c.execute(
                "SELECT id_externo, titulo, organo_contratacion, fecha_limite, fecha_fin, "
                "       fecha_publicacion FROM licitaciones WHERE id_externo = ANY(%s)",
                (ids,),
            )
            return typed_rows(PlazoLicitacion, rows_to_dicts(cur))

    def usuarios_con_favoritos(self) -> list[int]:
        """``user_id`` de cada usuario con algún favorito.

        Barrido global por diseño: lo recorre el job de recordatorios, que no
        corre en nombre de nadie. Cuenta las dos ramas de ``_IDENT``: las filas
        con su id y las legadas sin id guardadas bajo la clave que
        ``clave_legada_de_usuario`` da a su correo actual. Sin la segunda, quien
        solo tenía favoritos legados no recibía ningún recordatorio. Las filas
        sin id cuya clave no es la de ningún usuario no tienen a quién avisar.
        """
        with connect_read() as c:
            filas = c.execute(
                "SELECT user_id FROM watchlist_items WHERE user_id IS NOT NULL "
                "UNION "
                # Una llamada por usuario, no por favorito; casa por idx_wl_items_user.
                "SELECT u.id FROM users u WHERE EXISTS ("
                "  SELECT 1 FROM watchlist_items w "
                "  WHERE w.user_id IS NULL AND w.user_key = clave_legada_de_usuario(u.id)) "
                "ORDER BY 1"
            ).fetchall()
        return [int(fila[0]) for fila in filas]

    def query_licitaciones_batch(
        self, entries: list[dict[str, Any]], default_since: str
    ) -> dict[int, list[dict[str, Any]]]:
        """Candidatas de cada entrada, por su ``id``: una consulta por ventana.

        Por ``id`` y no por ``cpv_prefix``: dos entradas con el mismo prefijo y
        distinta ventana (una recién creada junto a otra ya avisada) compartían
        la de la última consulta, y la nueva perdía su ventana inicial.
        """
        from collections import defaultdict

        by_since: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for entry in entries:
            raw_since = entry.get("last_notified_at") or default_since
            by_since[str(raw_since)].append(entry)

        result: dict[int, list[dict[str, Any]]] = {}

        with connect_read() as c:
            for since_date, grp_entries in by_since.items():
                cpv_prefixes = [e["cpv_prefix"] for e in grp_entries]
                placeholders = " OR ".join("cpv LIKE %s" for _ in cpv_prefixes)
                params: list[object] = [since_date] + [p + "%" for p in cpv_prefixes]
                cur = c.execute(
                    "SELECT " + _WATCHLIST_LIC_COLS + " FROM licitaciones "
                    "WHERE fecha_publicacion >= %s AND (" + placeholders + ") "
                    "ORDER BY fecha_publicacion DESC",
                    params,
                )
                rows = rows_to_dicts(cur)

                for entry in grp_entries:
                    result[int(entry["id"])] = [
                        r for r in rows if (r.get("cpv") or "").startswith(entry["cpv_prefix"])
                    ]

        return result

    def store_pending_digest(
        self,
        *,
        user_key: str,
        recipient: str,
        entry_id: int,
        licitacion_id: str,
        frequency: str,
        matched_at: str,
        user_id: int | None = None,
    ) -> bool:
        """Persiste una coincidencia en ``pending_digests``.

        ``user_id`` se escribe junto a ``user_key`` cuando el productor lo
        conoce (escritura doble de ADR-030 fase 2).
        """
        return self.store_pending_digests(
            user_key=user_key,
            recipient=recipient,
            entry_id=entry_id,
            licitacion_ids=[licitacion_id],
            frequency=frequency,
            matched_at=matched_at,
            user_id=user_id,
        )

    def store_pending_digests(
        self,
        *,
        user_key: str,
        recipient: str,
        entry_id: int,
        licitacion_ids: Sequence[str],
        frequency: str,
        matched_at: str,
        user_id: int | None = None,
    ) -> bool:
        """Varias coincidencias de una misma entrada en una sola conexión.

        Todas o ninguna: un fallo se registra y devuelve ``False`` sin dejar la
        mitad encolada. ``ON CONFLICT`` hace que repetir no duplique.
        """
        if not licitacion_ids:
            return True
        try:
            with connect() as c:
                c.executemany(
                    "INSERT INTO pending_digests "
                    "(user_key, user_id, recipient_email, entry_id, licitacion_id, "
                    " frequency, matched_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT(entry_id, licitacion_id) DO NOTHING",
                    [
                        (user_key, user_id, recipient, entry_id, lic, frequency, matched_at)
                        for lic in licitacion_ids
                    ],
                )
            return True
        except Exception as exc:
            log.warning(
                "pending_digest_store_failed",
                entry_id=entry_id,
                licitaciones=len(licitacion_ids),
                error=str(exc),
            )
            return False

    def load_pending_digests(self, frequency: str) -> list[dict[str, Any]]:
        """Carga los digests pendientes (no enviados) para una frecuencia dada.

        ``entry_id`` apunta a dos tablas según quién encoló la fila: el job de
        reglas (``watchlist_rules``, el producto vivo) o el legado de
        ``watchlist_cpv``. La tabla no lleva discriminador, así que se resuelve
        por ``(id, user_key)``: una regla del mismo usuario con ese id gana, y
        sólo si no la hay se cae al legado. Antes se unía sólo a ``watchlist_cpv``
        por ``id``, y un digest de reglas salía con los criterios de una entrada
        ajena que casualmente compartía número.

        Desde v129 la correlación admite también ``user_id``: una regla creada
        tras un cambio de correo lleva otra ``user_key`` que el digest que la
        cita, y sin el id el correo saldría sin sus criterios.

        ``rule_organization_id`` es la organización de la regla: contra su
        capacidad se calcula el checklist que el correo enseña (B3). Por eso antes
        de leer se descartan los avisos encolados de quien salió de esa
        organización o tiene la cuenta de baja, y los que perdieron su evento
        porque la organización se borró: se dan por enviados.
        """
        with connect() as c:
            c.execute(
                "UPDATE pending_digests pd SET sent = 1 "
                "WHERE pd.sent = 0 AND pd.frequency = %s AND ("
                "  EXISTS (SELECT 1 FROM users u "
                "          WHERE u.id = pd.user_id AND u.deactivated_at IS NOT NULL) "
                "  OR (pd.entry_id < 0 AND NOT EXISTS (SELECT 1 FROM domain_events de "
                "          WHERE de.id = (-pd.entry_id) / 100)) "
                "  OR EXISTS (SELECT 1 FROM ("
                "      SELECT r.organization_id FROM watchlist_rules r "
                "       WHERE r.id = pd.entry_id AND r.user_id = pd.user_id "
                "      UNION ALL "
                "      SELECT de.organization_id FROM domain_events de "
                "       WHERE pd.entry_id < 0 AND de.id = (-pd.entry_id) / 100) o "
                "    WHERE o.organization_id IS NOT NULL AND pd.user_id IS NOT NULL "
                "      AND NOT EXISTS (SELECT 1 FROM organization_memberships m "
                "        WHERE m.organization_id = o.organization_id "
                "          AND m.user_id = pd.user_id AND m.status = 'active')))",
                (frequency,),
            )
        with connect_read() as c:
            cur = c.execute(
                "SELECT pd.id, pd.recipient_email, pd.entry_id, pd.licitacion_id, pd.user_key, "
                "       pd.user_id, pd.matched_at, "
                "       l.titulo, l.descripcion, l.organo_contratacion, "
                "       l.cpv, l.importe, l.ccaa, l.estado, l.fecha_publicacion, "
                "       l.fecha_limite, l.tecnologia, l.url, "
                # Base del importe (ADR-032): el correo dice «sin IVA» o
                # «base desconocida», nunca un importe de base ignorada.
                "       l.importe_tipo, l.importe_base_sin_iva, l.importe_con_iva, "
                "       COALESCE(r.cpv, w.cpv_prefix) AS cpv_prefix, "
                "       COALESCE(r.keyword, w.keyword) AS keyword, "
                "       COALESCE(r.min_importe, w.min_importe) AS min_importe, "
                "       COALESCE(r.ccaa, w.ccaa) AS entry_ccaa, "
                "       r.nombre AS rule_nombre, r.organization_id AS rule_organization_id, "
                "       de.event_type AS evento_tipo, de.payload_json AS evento_payload, "
                "       de.organization_id AS evento_organization_id "
                "FROM pending_digests pd "
                "LEFT JOIN licitaciones l ON l.id_externo = pd.licitacion_id "
                "LEFT JOIN watchlist_rules r ON pd.entry_id > 0 AND r.id = pd.entry_id "
                "  AND (r.user_key = pd.user_key "
                "       OR (pd.user_id IS NOT NULL AND r.user_id = pd.user_id)) "
                "LEFT JOIN watchlist_cpv w ON pd.entry_id > 0 AND w.id = pd.entry_id "
                "  AND r.id IS NULL "
                # Filas del despachador de eventos (S4.1): `entry_id` negativo
                # que codifica `-(event_id * 100 + posición)`. Ver
                # `scheduler/jobs/event_dispatch.entry_id_de_digest`.
                "LEFT JOIN domain_events de ON pd.entry_id < 0 "
                "  AND de.id = (-pd.entry_id) / 100 "
                "WHERE pd.sent = 0 AND pd.frequency = %s "
                "ORDER BY pd.recipient_email, pd.entry_id",
                (frequency,),
            )
            return rows_to_dicts(cur)

    def digests_sin_enviar(self, *, inmediatas: str, diarias: str, semanales: str) -> ColaDeCorreo:
        """Avisos encolados sin salir; atrasados, los de antes del límite de su frecuencia.

        A quien eligió los días de su resumen se le mide con el límite semanal, y lo
        de quien está en pausa, o volvió hace menos, no está atrasado: lo pidió así.
        ``afectados`` son personas.
        """
        with connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*), "
                "  COUNT(*) FILTER (WHERE pd.matched_at < CASE "
                "    WHEN pd.frequency = 'immediate' THEN %(inmediatas)s "
                "    WHEN pd.frequency = 'weekly' OR s.user_id IS NOT NULL THEN %(semanales)s "
                "    ELSE %(diarias)s END "
                "    AND (s.pausa_hasta IS NULL "
                "         OR s.pausa_hasta < (%(semanales)s)::timestamptz::date)), "
                "  COUNT(DISTINCT COALESCE(pd.user_id::text, pd.user_key)), MIN(pd.matched_at) "
                "FROM pending_digests pd "
                "LEFT JOIN user_notification_settings s ON s.user_id = pd.user_id "
                "WHERE pd.sent = 0",
                {"inmediatas": inmediatas, "semanales": semanales, "diarias": diarias},
            ).fetchone()
        return ColaDeCorreo(*fila)

    def dejar_para_el_resumen(self, user_id: int, digest_ids: list[int]) -> None:
        """Pasa a su resumen diario lo que espera a que esa persona vuelva de la pausa."""
        with connect() as c:
            c.execute(
                f"UPDATE pending_digests SET frequency = 'daily' WHERE {_IDENT} AND id = ANY(%s)",
                (user_id, user_id, digest_ids),
            )

    def digests_de_un_evento(self, evento_id: int, user_id: int) -> dict[int, str]:
        """Las filas de esa persona sobre ese evento que aún esperan, con su ``user_key``."""
        with connect_read() as c:
            filas = c.execute(
                f"SELECT id, user_key FROM pending_digests WHERE {_IDENT} AND sent = 0 "
                # Un rango y no una división: así usa el índice de `entry_id`.
                "AND entry_id BETWEEN %s AND %s",
                (user_id, user_id, -(evento_id * 100 + 99), -evento_id * 100),
            ).fetchall()
        return {int(id_): str(clave) for id_, clave in filas}

    def alguno_enviado(self, digest_ids: list[int], *, user_keys: list[str]) -> bool:
        """Si otra pasada ya ha cerrado alguna de esas filas."""
        with connect_read() as c:
            fila = c.execute(
                "SELECT 1 FROM pending_digests "
                "WHERE id = ANY(%s) AND user_key = ANY(%s) AND sent = 1 LIMIT 1",
                (digest_ids, user_keys),
            ).fetchone()
        return fila is not None

    def resumenes_por_dia(self, user_id: int, *, desde: str) -> list[ResumenDeUnDia]:
        """Avisos agrupados en correo de esa persona, por día en que se encolaron.

        ``desde`` no recorta lo que sigue sin salir: un aviso atascado interesa
        más cuanto más viejo es.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT (nucleo_iso_a_timestamptz(matched_at) AT TIME ZONE 'Europe/Madrid')"
                "         ::date::text AS dia, frequency AS frecuencia, "
                # Un expediente que casa con dos reglas son dos filas de la cola.
                "       COUNT(DISTINCT licitacion_id)::int AS expedientes, "
                "       COUNT(DISTINCT licitacion_id) FILTER (WHERE sent = 0)::int AS pendientes "
                f"FROM pending_digests WHERE {_IDENT} AND (sent = 0 OR matched_at >= %s) "
                "GROUP BY 1, 2 ORDER BY 1 DESC, 2",
                (user_id, user_id, desde),
            )
            return typed_rows(ResumenDeUnDia, rows_to_dicts(cur))

    def correo_del_expediente(self, user_id: int, licitacion_id: str) -> dict[int, bool]:
        """Regla → si su correo sobre ese expediente ya no espera en la cola."""
        with connect_read() as c:
            filas = c.execute(
                "SELECT entry_id, sent = 1 FROM pending_digests "
                f"WHERE {_IDENT} AND licitacion_id = %s AND entry_id > 0",
                (user_id, user_id, licitacion_id),
            ).fetchall()
        return {int(regla): bool(salio) for regla, salio in filas}

    def mark_digests_sent(self, digest_ids: list[int]) -> None:
        """Marca los digests como enviados."""
        if not digest_ids:
            return
        with connect() as c:
            placeholders = ",".join("%s" for _ in digest_ids)
            c.execute(
                "UPDATE pending_digests SET sent = 1 WHERE id IN (" + placeholders + ")",
                digest_ids,
            )

    def reencolar_digests(
        self, digest_ids: list[int], *, user_keys: list[str], ahora: str, perdidos_desde: str | None
    ) -> int:
        """Deja para la pasada siguiente las filas de un correo que no salió.

        Pasan a ``immediate``, la cola que se drena en cada pasada: reabrir la
        ventana del diario o del semanal mandaría otro resumen a quien ya lo
        recibió. ``matched_at`` se pone a ``ahora`` porque el plazo cuenta desde
        el primer fallo, y una coincidencia semanal puede llevar siete días
        esperando su primer intento.

        Las que ya estaban en ``immediate`` desde antes de ``perdidos_desde`` se
        dan por perdidas (``sent = 1``); con ``None``, ninguna. Devuelve cuántas.

        ``user_keys`` son las de las propias filas: un mismo buzón puede tener
        varias tras un cambio de correo.
        """
        with connect() as c:
            perdidas: int = c.execute(
                "UPDATE pending_digests SET sent = 1 "
                "WHERE id = ANY(%s) AND user_key = ANY(%s) "
                "  AND frequency = 'immediate' AND matched_at < %s",
                (digest_ids, user_keys, perdidos_desde),
            ).rowcount
            c.execute(
                "UPDATE pending_digests SET frequency = 'immediate', matched_at = %s "
                "WHERE id = ANY(%s) AND user_key = ANY(%s) AND frequency <> 'immediate'",
                (ahora, digest_ids, user_keys),
            )
        return perdidas

    def exportar_digests(self, user_id: int, limit: int) -> list[dict[str, object]]:
        """Avisos por correo encolados o enviados al usuario (RGPD Art. 15/20)."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT recipient_email, licitacion_id, frequency, matched_at, sent "
                f"FROM pending_digests WHERE {_IDENT} ORDER BY id DESC LIMIT %s",
                (user_id, user_id, limit),
            )
            return rows_to_dicts(cur)

    def borrar_digests(self, user_id: int) -> None:
        """Borra los avisos por correo del usuario, también los ya enviados (RGPD Art. 17).

        Llevan su dirección en ``recipient_email``; los que estaban sin enviar
        saldrían hacia una cuenta que ya no existe.
        """
        with connect() as c:
            c.execute(f"DELETE FROM pending_digests WHERE {_IDENT}", (user_id, user_id))

    def export_cpv(self, user_id: int) -> list[dict[str, object]]:
        """Exporta entradas de watchlist CPV del usuario (GDPR Art. 15/20).

        Histórico: hasta 2026-08 consultaba una tabla ``watchlist`` inexistente
        con el error tragado por un ``except``, así que el export devolvía
        siempre ``[]``. Sin ``except``: si la query falla, el export debe
        fallar, no fingir que el usuario no tiene datos.

        La lectura incluye lo guardado con un correo anterior: un export que
        sólo mirase la clave del correo actual lo dejaría fuera.
        """
        with connect_read() as c:
            cur = c.execute(
                f"SELECT * FROM watchlist_cpv WHERE {_IDENT} LIMIT 5000",  # SELECT *: export RGPD: la fila entera es el contrato
                (user_id, user_id),
            )
            return rows_to_dicts(cur)

    def anonymize_cpv(self, user_id: int) -> None:
        """Anonimiza la watchlist CPV del usuario (GDPR Art. 17).

        ``watchlist_cpv`` no tiene columna ``name``; la PII real es
        ``email``/``user_id`` (v53) además del propio ``user_key``. Un fallo
        aquí debe propagarse: un borrado GDPR que falla en silencio es
        incumplimiento, no robustez.
        """
        with connect() as c:
            c.execute(
                "UPDATE watchlist_cpv SET user_key = 'DELETED', email = NULL, "
                f"user_id = NULL WHERE {_IDENT}",
                (user_id, user_id),
            )

    # ------------------------------------------------------------------
    # watchlist_items — favoritos de licitaciones individuales (v45)
    # ------------------------------------------------------------------

    # ``organization_id`` es obligatoria en los métodos de watchlist_items y no
    # tiene rama ``None``. La tuvo: quien omitía el argumento caía en una query
    # sin filtro de organización (lectura) o escribía una fila con organización
    # nula (``add_item``), invisible para siempre a la rama con ámbito. Un
    # llamador que hoy la omita falla al tipar, que es cuando toca enterarse.
    # Los llamadores reciben el valor ya resuelto por ``api.tenancy``
    # (``ctx["organization_id"]``, que nunca es ``None``).

    # El predicado de identidad es ``_IDENT`` con alias: el anterior,
    # ``wi.user_id = %s OR wi.user_key = %s``, dejaba ver una fila con OTRO
    # ``user_id`` a quien compartiera su clave. Va escrito como literal y no
    # compuesto desde ``_IDENT`` porque el escáner de
    # ``tests/test_user_key_sql_isolation.py`` sólo pliega literales.
    _ITEMS_SCOPE_WHERE = (
        "WHERE wi.organization_id = %s AND (wi.visibility = 'organization' OR "
        "(wi.user_id = %s OR (wi.user_id IS NULL "
        "AND wi.user_key = clave_legada_de_usuario(%s)))) "
    )

    def list_items(
        self,
        user_id: int,
        organization_id: int,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[FavoritoListado]:
        """Favoritos del usuario, enriquecidos con datos de la licitación.

        El backend es la fuente de la analítica/join (ADR-014): el frontend
        nunca debe fabricar este enriquecimiento por su cuenta.

        Con ``FOLLOWS_LECTURA`` encendido la pertenencia sale de ``follows``
        (ADR-031 §B, fase 2) y de aquí sólo la nota personal: ver
        :func:`db.repositories.follows.favoritos_desde_follows`.

        ``limit=None`` mantiene el listado completo para llamadores internos y
        tests existentes; la ruta HTTP pasa un techo explícito.
        """
        from db.repositories import follows as _follows

        if _follows.lectura_desde_follows():
            return _follows.favoritos_desde_follows(
                organization_id, user_id, limit=limit, offset=offset
            )
        sql = (
            "SELECT wi.id, wi.id_externo, wi.created_at, "
            "       wi.organization_id, wi.visibility, "
            # Lo compartido es el expediente: la nota, solo a quien la escribió.
            "       CASE WHEN wi.user_id = %s OR (wi.user_id IS NULL "
            "       AND wi.user_key = clave_legada_de_usuario(%s)) THEN wi.nota END AS nota, "
            "       l.titulo, l.organo_contratacion, l.importe, l.estado, l.fecha_publicacion, "
            f"       l.fecha_limite, {admite_empresas_sql()} AS admite_empresas "
            "FROM watchlist_items wi "
            "LEFT JOIN licitaciones l ON l.id_externo = wi.id_externo "
            + self._ITEMS_SCOPE_WHERE
            + "ORDER BY wi.created_at DESC, wi.id DESC"
        )
        params: list[object] = [user_id, user_id, organization_id, user_id, user_id]
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params.extend([max(1, int(limit)), max(0, int(offset))])
        elif offset > 0:
            sql += " OFFSET %s"
            params.append(int(offset))
        with connect_read() as c:
            cur = c.execute(sql, tuple(params))
            return typed_rows(_follows.FavoritoListado, rows_to_dicts(cur))

    def calendar_items(self, user_id: int, organization_id: int) -> list[FavoritoCalendario]:
        """Favoritos con fecha de compromiso, para el calendario ICS.

        Comparte el predicado de visibilidad de :meth:`list_items` a propósito:
        son la misma colección vista por dos superficies. Hasta 2026-09 esta
        query vivía en ``api/routes/exports.py`` (violando ADR-022) y filtraba
        sólo por ``wi.user_key``, sin ``organization_id`` ni ``visibility`` --
        y quien la sirve es un enlace firmado de larga vida, sin sesión.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.titulo, l.fecha_limite, l.fecha_fin, l.url "
                "FROM watchlist_items wi "
                "JOIN licitaciones l ON l.id_externo = wi.id_externo "
                + self._ITEMS_SCOPE_WHERE
                + "AND (l.fecha_limite IS NOT NULL OR l.fecha_fin IS NOT NULL)",
                (organization_id, user_id, user_id),
            )
            return typed_rows(FavoritoCalendario, rows_to_dicts(cur))

    def add_item(
        self,
        user_id: int,
        id_externo: str,
        organization_id: int,
        visibility: str = "private",
    ) -> dict[str, Any]:
        """Añade un favorito de forma idempotente.

        Si el usuario ya tiene ese ``id_externo`` no duplica ni falla: devuelve
        el registro existente sin tocarlo. «Ya lo tiene» se decide con ``_IDENT``
        (su id, o su clave legada en las filas sin id) y no sólo con el índice
        único por ``user_id``: tras un cambio de correo una fila antigua sin id
        sigue siendo suya, y el ``ON CONFLICT`` no la vería.
        """
        with connect() as c:
            existente = c.execute(
                "SELECT id, user_key, user_id, id_externo, organization_id, "
                "visibility, nota, created_at "
                f"FROM watchlist_items WHERE {_IDENT} AND id_externo = %s "
                "ORDER BY id LIMIT 1",
                (user_id, user_id, id_externo),
            )
            rows = rows_to_dicts(existente)
            if rows:
                return rows[0]
            c.execute(
                "INSERT INTO watchlist_items "
                "(user_key, user_id, id_externo, organization_id, visibility) "
                "VALUES (clave_legada_de_usuario(%s), %s, %s, %s, %s) "
                "ON CONFLICT (user_id, id_externo) WHERE user_id IS NOT NULL DO NOTHING",
                (user_id, user_id, id_externo, organization_id, visibility),
            )
            cur = c.execute(
                "SELECT id, user_key, user_id, id_externo, organization_id, "
                "visibility, nota, created_at "
                "FROM watchlist_items WHERE user_id = %s AND id_externo = %s",
                (user_id, id_externo),
            )
            rows = rows_to_dicts(cur)

        # Escritura doble hacia `follows` (ADR-031 §B, fase aditiva): el
        # favorito sigue viviendo aquí y se lee de aquí; `follows` es la copia
        # que la unificación va a necesitar, y mantenerla al día desde el
        # primer día es lo que hace medible la paridad. No lanza nunca (ver
        # `db/repositories/follows.py::registrar`).
        from db.repositories import follows as _follows

        _follows.registrar(
            user_id=user_id,
            organization_id=organization_id,
            target_type="licitacion",
            target_id=id_externo,
            visibility=visibility,
        )
        return rows[0] if rows else {}

    #: Tope de la nota, igual que el CHECK de v124.
    MAX_NOTA = 2000

    def set_nota(self, user_id: int, id_externo: str, nota: str | None) -> bool:
        """Escribe (o borra, con `None`) la nota **personal** de un favorito (C6.6).

        El filtro es solo la identidad, deliberadamente, y no la organización: la
        nota es de quien la escribe. Un favorito con `visibility='organization'`
        lo ven todos los miembros, pero la nota no —dos personas que siguen el
        mismo expediente tienen cada una la suya, en su propia fila—. Acotar por
        organización aquí permitiría que un compañero sobrescribiera la nota de
        otro sin que nada fallara.

        `False` si esa persona no tiene ese favorito.
        """
        limpia = (nota or "").strip()
        with connect() as c:
            cur = c.execute(
                f"UPDATE watchlist_items SET nota = %s WHERE {_IDENT} AND id_externo = %s",
                ((limpia[: self.MAX_NOTA] or None), user_id, user_id, id_externo),
            )
            return bool(getattr(cur, "rowcount", 0))

    def remove_item(self, user_id: int, id_externo: str, organization_id: int) -> bool:
        """Elimina un favorito propio. ``True`` si borró algo."""
        from db.repositories import follows as _follows

        with connect() as c:
            cur = c.execute(
                "DELETE FROM watchlist_items WHERE organization_id = %s "
                f"AND id_externo = %s AND {_IDENT}",
                (organization_id, id_externo, user_id, user_id),
            )
            borrado = bool(cur.rowcount > 0)
            en_otra = c.execute(
                f"SELECT 1 FROM watchlist_items WHERE id_externo = %s AND {_IDENT}",
                (id_externo, user_id, user_id),
            ).fetchone()

        # Se limpia `follows` aunque aquí no hubiera nada: si las dos tablas
        # divergieron, esta es la ocasión de cuadrarlas. Salvo que el favorito sea
        # de otra organización, que sigue siéndolo.
        if en_otra is None:
            _follows.olvidar(
                user_id=user_id,
                target_type="licitacion",
                target_id=id_externo,
            )
        return borrado

    def export_items(self, user_id: int) -> list[dict[str, object]]:
        """Exporta los favoritos (watchlist_items) del usuario (GDPR)."""
        with connect_read() as c:
            try:
                cur = c.execute(
                    f"SELECT * FROM watchlist_items WHERE {_IDENT} LIMIT 5000",  # SELECT *: export RGPD: la fila entera es el contrato
                    (user_id, user_id),
                )
                return rows_to_dicts(cur)
            except Exception:
                # Export GDPR: un [] por fallo de BD entrega un export
                # incompleto que el usuario lee como completo.
                log.warning("watchlist_export_items_failed", exc_info=True)
                return []

    def anonymize_items(self, user_id: int) -> None:
        """Anonimiza (borra) los favoritos del usuario (GDPR).

        A diferencia de ``watchlist`` (que tiene columna ``name`` a anonimizar
        in-place), ``watchlist_items`` no guarda datos personales adicionales
        más allá de ``user_id``/``user_key``; se eliminan las filas para
        cumplir con el derecho al olvido sin dejar remanentes.
        """
        with connect() as c:
            try:
                c.execute(
                    f"DELETE FROM watchlist_items WHERE {_IDENT}",
                    (user_id, user_id),
                )
            except Exception:
                log.debug("watchlist_items_anonymize_failed", exc_info=True)
