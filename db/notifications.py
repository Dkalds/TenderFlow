"""CRUD para notificaciones in-app y seguimiento de lecturas.

Modelo simple:
  - Las "notificaciones" son licitaciones nuevas desde la última visita
    (derivadas de ``licitaciones.fecha_publicacion``).
  - ``notification_reads`` almacena qué notificaciones ha visto cada usuario
    para calcular el badge de no leídas.
  - Un ``notification_id`` es simplemente el ``id_externo`` de la licitación.

Desde v129 (ADR-030 fase 2) ``notification_reads`` y ``user_notifications``
llevan ``user_id`` junto a ``user_key`` y la lectura es dual (ver
``db/repositories/watchlist.py``). Desde v162 (fase 3) una alerta de
``user_notifications`` con ``user_id`` ya no lleva clave: la identidad de la
fila es ``(user_id, licitacion_id, type)``. Desde v165 lo mismo vale para
``notification_reads`` (``(user_id, notification_id)``) y ``user_event_prefs``
(``(user_id, event_type)``): quien escribe con id no escribe la clave. Las
lecturas siguen siendo duales para las filas que sólo tienen clave.

Desde v181 las marcas de lectura y la bandeja de alertas (lo que piden la
campana, el Resumen y Mi Watchlist) solo reciben ``user_id``: la mitad legacy
del predicado la resuelve la base con ``clave_legada_de_usuario(user_id)``, como
``db/saved_filters.py``. Una fila con OTRO id y tu misma clave no es tuya.
Siguen recibiendo la clave lo que aún la necesita: los productores sin id
(:func:`insert_user_notification`), el borrado GDPR y las preferencias de
correo.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, TypedDict

from db.connection import _PgConnAdapter
from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import instante_plazo_sql, instante_sql

#: Predicado de identidad dual. Parámetros: ``(user_id, user_key, user_id)``;
#: con ``user_id=None`` se reduce a ``user_key = %s``. El razonamiento está en
#: ``db/repositories/watchlist.py``. Interpolarlo con f-string no es inyección
#: (por eso el ``S608`` de este fichero está desactivado en ``pyproject.toml``):
#: es una constante del módulo, y los valores viajan siempre como ``%s``.
_IDENT = "(user_id = %s OR (user_key = %s AND (user_id IS NULL OR %s::int IS NULL)))"

#: Predicado de identidad por id (v181). Parámetros: ``(user_id, user_id)``.
_IDENT_ID = "(user_id = %s OR (user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))"

#: Objetivo del ``ON CONFLICT`` de las marcas de lectura escritas con id (v165).
_CONFLICTO_LECTURA = "ON CONFLICT (user_id, notification_id) WHERE user_id IS NOT NULL"

# Las dos lecturas de este módulo (`get_unread_ids`, `get_last_seen_ts`) van
# por el pool de lectura. Iban por el de escritura —`BEGIN` + consulta +
# `COMMIT` para un SELECT— y, además, así `GET /notifications` puede hacer todas
# sus lecturas en una sola conexión con `db.connection.lecturas_agrupadas`, que
# solo agrupa lo que pasa por `connect_read`. Leer lo que otra petición acaba de
# confirmar por el pool de escritura no cambia: es la misma base de datos.


def mark_read(notification_id: str, *, user_id: int) -> None:
    """Marca una notificación como leída para el usuario (idempotente)."""
    mark_all_read([notification_id], user_id=user_id)


def mark_all_read(notification_ids: list[str], *, user_id: int) -> None:
    """Marca una lista de notificaciones como leídas en una transacción."""
    if not notification_ids:
        return
    ts = now_utc_iso()
    with connect() as c:
        c.executemany(
            "INSERT INTO notification_reads (user_id, notification_id, read_at) "
            f"VALUES (%s, %s, %s) {_CONFLICTO_LECTURA} DO NOTHING",
            [(user_id, nid, ts) for nid in notification_ids],
        )


def get_unread_ids(candidate_ids: list[str], *, user_id: int) -> list[str]:
    """Devuelve los IDs de ``candidate_ids`` que el usuario NO ha leído."""
    if not candidate_ids:
        return []
    with connect_read() as c:
        placeholders = ",".join(["%s"] * len(candidate_ids))
        cur = c.execute(
            "SELECT notification_id FROM notification_reads "
            f"WHERE {_IDENT_ID} AND notification_id IN (" + placeholders + ")",
            [user_id, user_id, *candidate_ids],
        )
        read_ids = {row[0] for row in cur.fetchall()}
    return [nid for nid in candidate_ids if nid not in read_ids]


def get_last_seen_ts(*, user_id: int) -> str | None:
    """Devuelve la fecha de la notificación más reciente leída, o None.

    Las visitas a una ficha (:data:`PREFIJO_VISTA_FICHA`) no cuentan: abrir un
    expediente no es haber visto todo lo demás, y si contaran, cada ficha
    abierta vaciaría la banda de Mi Watchlist.
    """
    with connect_read() as c:
        row = c.execute(
            "SELECT MAX(read_at) FROM notification_reads "
            f"WHERE {_IDENT_ID} AND NOT starts_with(notification_id, %s)",
            (user_id, user_id, PREFIJO_VISTA_FICHA),
        ).fetchone()
    return row[0] if row else None


#: ``notification_id`` reservado para la marca de «visto todo» (F5.4). No es un
#: ``id_externo`` —ninguno empieza por doble guion bajo—, así que no puede
#: chocar con una lectura real ni aparecer como «leída» en la campana.
MARCA_VISITA = "__ultima_visita__"

#: Prefijo de la marca de visita a la ficha de un expediente: una fila por
#: usuario y expediente, ``__ficha__:<id_externo>``, que se actualiza en cada
#: visita. Como :data:`MARCA_VISITA`, ningún ``id_externo`` empieza así.
PREFIJO_VISTA_FICHA = "__ficha__:"


def ultima_visita_ficha(user_id: int, licitacion_id: str) -> str | None:
    """Cuándo abrió el usuario por última vez la ficha de ``licitacion_id``.

    Solo por ``user_id``: es una marca nueva (ADR-030 fase 3), sin filas
    heredadas con clave que leer.
    """
    with connect_read() as c:
        row = c.execute(
            "SELECT MAX(read_at) FROM notification_reads "
            "WHERE user_id = %s AND notification_id = %s",
            (user_id, PREFIJO_VISTA_FICHA + licitacion_id),
        ).fetchone()
    return row[0] if row else None


def titulos_de_fichas_vistas(user_id: int, *, limite: int) -> list[str]:
    """Los títulos de las últimas fichas que abrió el usuario, la más reciente primero."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT l.titulo FROM notification_reads r "
            "JOIN licitaciones l ON l.id_externo = substr(r.notification_id, %s) "
            f"WHERE {_IDENT_ID} AND starts_with(r.notification_id, %s) AND l.titulo IS NOT NULL "
            "ORDER BY r.read_at DESC LIMIT %s",
            (len(PREFIJO_VISTA_FICHA) + 1, user_id, user_id, PREFIJO_VISTA_FICHA, limite),
        ).fetchall()
    return [str(fila[0]) for fila in filas]


def _mover_marca(user_id: int, notification_id: str) -> str:
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO notification_reads (user_id, notification_id, read_at) "
            f"VALUES (%s, %s, %s) {_CONFLICTO_LECTURA} DO UPDATE SET read_at = excluded.read_at",
            (user_id, notification_id, ahora),
        )
    return ahora


def marcar_visita_ficha(user_id: int, licitacion_id: str) -> str:
    """La visita a la ficha de ``licitacion_id`` pasa a ser ahora. Devuelve la marca."""
    return _mover_marca(user_id, PREFIJO_VISTA_FICHA + licitacion_id)


def marcar_visita(*, user_id: int) -> str:
    """Mueve la última visita a ahora sin marcar ninguna notificación concreta.

    La última visita es ``MAX(read_at)`` de ``notification_reads``
    (:func:`get_last_seen_ts`), que por sí sola avanza leyendo algo en la
    campana. Lo que escribe «Marcar todo como visto», en Mi Watchlist, es una
    fila más con un ``notification_id`` reservado (:data:`MARCA_VISITA`) que se
    **actualiza** en cada llamada, así que no crece: una fila por usuario.

    Devuelve la marca escrita.
    """
    return _mover_marca(user_id, MARCA_VISITA)


#: Solo para quien tiene algún dispositivo: sin él, la fila nace sin nada que enviar.
_PUSH_TITULO = (
    "CASE WHEN f.licitacion_id = ANY(%s::text[]) IS NOT FALSE AND EXISTS ("
    "SELECT 1 FROM push_subscriptions d WHERE d.user_id = {persona}) THEN %s::text END"
)


def _push_params(titulo: str | None, solo: Sequence[str] | None, *persona: object) -> list[object]:
    return [None if solo is None else list(solo), *persona, titulo]


def insert_user_notification(
    *,
    type_: str,
    title: str,
    body: str | None,
    licitacion_id: str | None,
    organization_id: int,
    user_id: int | None = None,
    user_key: str | None = None,
    rule_id: int | None = None,
    created_at: str | None = None,
    push_titulo: str | None = None,
) -> bool:
    """Escribe una alerta in-app en ``user_notifications``; idempotente.

    La identidad de la alerta es ``(user_id, licitacion_id, type)`` (índice
    único parcial de v162), así que quien llama codifica en ``type_`` lo que
    hace única a la alerta (``deadline_7``, ``pursuit_asignada``,
    ``adjudicacion_detectada``…) y repetir la llamada no duplica la fila,
    tampoco tras un cambio de correo. Devuelve ``True`` sólo si insertó.

    Es la única escritura de alertas de producto: cada productor (reglas,
    recordatorios, pursuits, adjudicaciones, el despachador de eventos) pasa
    por aquí y ninguno repite su propio ``INSERT``.

    ``organization_id`` no admite ``None``: una alerta sin organización queda
    fuera del alcance de cualquier lectura con ámbito y el usuario no la ve en
    ningún sitio. Los productores la tienen a mano; que sea obligatoria impide
    que uno nuevo la olvide.

    Identidad (ADR-030 fase 3). Con ``user_id`` la fila nace **sin**
    ``user_key`` —la clave derivada del correo ya no se escribe para quien
    tiene id— y la idempotencia la vigila la base, no un ``SELECT`` previo.
    ``user_key`` sólo se usa cuando no hay ``user_id``: favoritos que el
    backfill de v129 no resolvió y eventos en cola anteriores a esa revisión.
    Entonces la fila se escribe como siempre y la lectura dual la sirve. Hace
    falta al menos una de las dos.
    """
    return bool(
        insert_user_notifications(
            type_=type_,
            title=title,
            filas=[(licitacion_id, body)],
            organization_id=organization_id,
            user_id=user_id,
            user_key=user_key,
            rule_id=rule_id,
            created_at=created_at,
            push_titulo=push_titulo,
        )
    )


def insert_user_notifications(
    *,
    type_: str,
    title: str,
    filas: Sequence[tuple[str | None, str | None]],
    organization_id: int,
    user_id: int | None = None,
    user_key: str | None = None,
    rule_id: int | None = None,
    created_at: str | None = None,
    push_titulo: str | None = None,
    push_solo: Sequence[str] | None = None,
) -> int:
    """Varias alertas del mismo destinatario en una sola conexión; idempotente.

    Lo mismo que :func:`insert_user_notification` para cada ``(licitacion_id,
    body)`` de ``filas``, pero en una sola sentencia: una regla escribe cientos
    de alertas de una vez y un viaje a la base por fila agotaría la pasada. Un
    fallo no deja la mitad escrita; las que falten las vuelve a encontrar la
    siguiente pasada. Devuelve cuántas insertó.

    ``push_titulo`` es lo que dirán sus dispositivos (:func:`reclamar_push`); con
    ``push_solo``, solo de esas licitaciones.
    """
    if user_id is None and not user_key:
        raise ValueError("insert_user_notifications: hace falta user_id o user_key")
    if not filas:
        return 0
    # Con ``user_id`` la fila nace sin ``user_key`` y su identidad la vigila el
    # índice único parcial de v162; sin él se escribe la clave y arbitra el
    # ``UNIQUE`` de siempre (ADR-030 fase 3).
    if user_id is not None:
        clave, conflicto = None, "(user_id, licitacion_id, type) WHERE user_id IS NOT NULL"
    else:
        clave, conflicto = user_key, "(user_key, licitacion_id, type)"
    with connect() as c:
        cur = c.execute(
            "INSERT INTO user_notifications "
            "(user_key, user_id, created_at, type, title, body, licitacion_id, rule_id, "
            " organization_id, push_titulo) "
            "SELECT %s::text, %s::integer, %s::text, %s::text, %s::text, f.body, "
            "       f.licitacion_id, %s::integer, %s::integer, "
            f"      {_PUSH_TITULO.format(persona='%s::integer')} "
            "FROM unnest(%s::text[], %s::text[]) AS f(licitacion_id, body) "
            f"ON CONFLICT {conflicto} DO NOTHING",
            (
                clave,
                user_id,
                created_at or now_utc_iso(),
                type_,
                title,
                rule_id,
                organization_id,
                *_push_params(push_titulo, push_solo, user_id),
                [licitacion_id for licitacion_id, _ in filas],
                [body for _, body in filas],
            ),
        )
        return int(cur.rowcount)


def insertar_avisos_equipo(
    *,
    rule_id: int,
    organization_id: int,
    titular: int,
    evento: int,
    created_at: str,
    titulo: str,
    filas: Sequence[tuple[str, str]],
    urgentes: list[str],
    push_titulo: str | None = None,
    push_solo: Sequence[str] | None = None,
) -> int:
    """Una pasada para todos los suscriptores; la baja bloquea la misma regla.

    El instante del alta excluye avisos que ya estaban en cola al suscribirse.
    El titular tiene su propia entrega, incluso cuando asume la revisión.
    """
    with connect() as c:
        regla = c.execute(
            "UPDATE watchlist_rules SET ultimo_aviso_equipo = GREATEST(ultimo_aviso_equipo, %s) "
            f"WHERE id = %s AND organization_id = %s AND {_IDENT_ID} "
            "AND active = 1 AND visibility = 'organization' RETURNING id",
            (evento, rule_id, organization_id, titular, titular),
        ).fetchone()
        if not regla:
            return 0
        # Como máximo 24 h; si cierra antes de 48 h, dejar un día de margen.
        # Sin hora publicada el margen se cuenta desde el inicio del día peninsular.
        fila = c.execute(
            "WITH nuevas AS (INSERT INTO user_notifications "
            "(user_id, created_at, type, title, body, licitacion_id, rule_id, organization_id, "
            " push_titulo) "
            "SELECT s.user_id, %s, 'rule_match', "
            "CASE WHEN f.licitacion_id = ANY(%s::text[]) THEN 'Cierre próximo · ' ELSE '' END "
            "|| %s, f.body, f.licitacion_id, s.rule_id, s.organization_id, "
            f"{_PUSH_TITULO.format(persona='s.user_id')} "
            "FROM watchlist_rule_members s JOIN organization_memberships m "
            "ON m.organization_id = s.organization_id AND m.user_id = s.user_id "
            "CROSS JOIN unnest(%s::text[], %s::text[]) AS f(licitacion_id, body) "
            "WHERE s.rule_id = %s AND s.organization_id = %s AND s.user_id <> %s "
            "AND s.suscrita_desde <= %s::timestamptz AND m.status = 'active' "
            "AND (NOT s.solo_urgentes OR f.licitacion_id = ANY(%s::text[])) "
            "ON CONFLICT (user_id, licitacion_id, type) WHERE user_id IS NOT NULL DO NOTHING "
            "RETURNING id, user_id, licitacion_id), cierres AS ("
            "SELECT n.id, n.user_id, COALESCE("
            f"{instante_plazo_sql('l.fecha_limite')}, "
            "(nucleo_iso_a_timestamptz(LEFT(l.fecha_limite, 10)) AT TIME ZONE 'UTC') "
            "AT TIME ZONE 'Europe/Madrid') AS cierre "
            "FROM nuevas n LEFT JOIN licitaciones l ON l.id_externo = n.licitacion_id "
            "AND n.licitacion_id = ANY(%s::text[])), primera AS ("
            "SELECT DISTINCT ON (user_id) id, user_id, "
            "GREATEST(now(), LEAST(now() + interval '24 hours', cierre - interval '24 hours')) "
            "AS escalar_el FROM cierres ORDER BY user_id, cierre, id), plazos AS ("
            "UPDATE watchlist_rule_members s SET aviso_pendiente = primera.id, "
            "escalar_el = primera.escalar_el FROM primera "
            "WHERE s.user_id = primera.user_id AND s.rule_id = %s AND s.organization_id = %s "
            # Una vez en el outbox sigue pendiente, con escalar_el NULL, hasta la revisión.
            "AND (s.aviso_pendiente IS NULL OR primera.escalar_el < s.escalar_el) "
            "AND s.escalado_desde <= %s::timestamptz) "
            "SELECT count(*) FROM nuevas",
            (
                created_at,
                urgentes,
                titulo,
                *_push_params(push_titulo, push_solo),
                [i for i, _ in filas],
                [body for _, body in filas],
                rule_id,
                organization_id,
                titular,
                created_at,
                urgentes,
                urgentes,
                rule_id,
                organization_id,
                created_at,
            ),
        ).fetchone()
        return int(fila[0]) if fila else 0


def insertar_escalado(rule_id: int, organization_id: int, titular: int, aviso: int) -> int:
    """La revisión y la baja invalidan el aviso pendiente incluso si ya está en el outbox."""
    with connect() as c:
        regla = c.execute(
            "SELECT id FROM watchlist_rules "
            f"WHERE id = %s AND organization_id = %s AND {_IDENT_ID} "
            "AND active = 1 AND visibility = 'organization' FOR UPDATE",
            (rule_id, organization_id, titular, titular),
        ).fetchone()
        if not regla:
            return 0
        cur = c.execute(
            "INSERT INTO user_notifications "
            "(user_id, created_at, type, title, body, licitacion_id, rule_id, organization_id) "
            "SELECT n.user_id, %s, 'rule_sin_revision', 'Revisión de equipo pendiente', "
            "n.title, n.licitacion_id, n.rule_id, n.organization_id "
            "FROM watchlist_rule_members s JOIN user_notifications n "
            "ON n.id = s.aviso_pendiente AND n.user_id = s.user_id "
            "AND n.organization_id = s.organization_id AND n.rule_id = s.rule_id "
            "JOIN organization_memberships m ON m.user_id = s.user_id "
            "AND m.organization_id = s.organization_id AND m.status = 'active' "
            "WHERE s.rule_id = %s AND s.organization_id = %s AND s.aviso_pendiente = %s "
            "AND s.escalado_desde IS NOT NULL AND s.escalar_el IS NULL AND n.type = 'rule_match' "
            "ON CONFLICT (user_id, licitacion_id, type) WHERE user_id IS NOT NULL DO NOTHING",
            (now_utc_iso(), rule_id, organization_id, aviso),
        )
        return int(cur.rowcount)


def quitar_extracto_de_mencion(
    conexion: _PgConnAdapter, comment_id: int, organization_id: int
) -> None:
    """Pone el expediente en el lugar del texto en los avisos de mención de un comentario.

    En la transacción de quien borra el comentario.
    """
    conexion.execute(
        "UPDATE user_notifications n SET body = n.licitacion_id "
        "FROM pursuit_comment_mentions m "
        "WHERE m.comment_id = %s AND n.organization_id = %s AND n.type = %s "
        "AND (n.user_id = m.user_id OR (n.user_id IS NULL "
        "     AND n.user_key = clave_legada_de_usuario(m.user_id)))",
        (comment_id, organization_id, f"pursuit_mencion:{comment_id}"),
    )


#: Filtro de lectura de «Ver todas» en la campana. Cerrado: el predicado SQL de
#: cada valor está escrito aquí y no se compone desde lo que llega por la query.
EstadoLectura = Literal["todas", "sin_leer", "leidas"]

_PREDICADO_LECTURA: dict[str, str] = {
    "todas": "",
    "sin_leer": " AND NOT g.leida",
    "leidas": " AND g.leida",
}

#: Qué filas son el mismo aviso para quien las lee. Un disparo de una regla deja
#: una fila por licitación —esa identidad es el anti-join de ``matches_since`` y
#: no se toca—, todas con la misma regla, hora y título.
_CLAVE_DE_AVISO = (
    "CASE WHEN n.type = 'rule_match' "
    "THEN CONCAT_WS('|', n.rule_id, n.created_at, n.title) ELSE n.id::text END"
)

#: :data:`_IDENT_ID` con el alias de ``user_notifications``.
_IDENT_N = "(n.user_id = %s OR (n.user_id IS NULL AND n.user_key = clave_legada_de_usuario(%s)))"

#: La oportunidad a la que enlaza una alerta. Subconsulta escalar y no
#: ``LEFT JOIN``: un expediente por lotes tiene una oportunidad por lote (v110)
#: y el join repetía la alerta una vez por cada una. Gana la del expediente
#: entero; si no la hay, la más antigua. Un recordatorio de lote solo puede
#: abrir su propia oportunidad, identificada por el sufijo ``_p<id>``.
_PURSUIT_DE_LA_ALERTA = (
    "(SELECT p.id FROM pursuits p WHERE p.organization_id = n.organization_id "
    "AND p.licitacion_id = n.licitacion_id "
    "AND p.id::text = COALESCE(substring(n.type, '_p([0-9]+)(:|$)'), p.id::text) "
    "ORDER BY p.lote_numero IS NOT NULL, p.id LIMIT 1) AS pursuit_id"
)

#: Ruta de la consola a la que lleva un aviso que no es de un expediente: el
#: ``enlace`` de su evento, cuyo id va en el ``type``. ``NULL`` en los demás. El
#: ``CASE`` y no un ``WHERE``: fija que el texto se comprueba antes de convertirlo.
_DESTINO_DE_LA_ALERTA = (
    "CASE WHEN n.type ~ '^renovacion_segmento:[0-9]{1,18}$' THEN ("
    "SELECT de.payload_json::jsonb->>'enlace' FROM domain_events de "
    "WHERE de.id = split_part(n.type, ':', 2)::bigint) END AS destino"
)


_COLUMNAS_ALERTA = (
    "n.id, n.created_at, n.type, n.title, n.body, n.licitacion_id, n.rule_id, "
    f"{_PURSUIT_DE_LA_ALERTA}, {_DESTINO_DE_LA_ALERTA}"
)


def _ambito(user_id: int, organization_id: int | None) -> tuple[str, tuple[int, ...]]:
    """La cláusula de organización que sigue a ``_IDENT_N``, si la hay, y los parámetros de ambas."""
    if organization_id is None:
        return "", (user_id, user_id)
    return " AND n.organization_id = %s", (user_id, user_id, organization_id)


class PushPendiente(TypedDict):
    """Lo que hace falta de un aviso de la campana para mandarlo a los dispositivos."""

    id: int
    user_id: int
    type: str
    push_titulo: str
    licitacion_id: str | None
    organization_id: int | None
    pursuit_id: int | None


_REGLA_AL_MOMENTO = (
    "EXISTS (SELECT 1 FROM watchlist_rules r "
    "WHERE r.id = {alias}.rule_id AND r.frequency = 'immediate')"
)

#: Qué sale ahora. Lo leído o de hace más de un día ya no avisa de nada. Las alertas de
#: reglas siguen el ritmo de su correo: esperan a quien está en pausa, y si la regla no
#: es inmediata salen juntas una vez al día.
_PUSH_ENVIABLE = (
    "n.push_titulo IS NOT NULL AND n.push_at IS NULL AND n.read_at IS NULL "
    "AND nucleo_iso_a_timestamptz(n.created_at) > now() - interval '24 hours' "
    "AND EXISTS (SELECT 1 FROM push_subscriptions d WHERE d.user_id = n.user_id) "
    "AND (n.type <> 'rule_match' OR (NOT EXISTS ("
    "  SELECT 1 FROM user_notification_settings a WHERE a.user_id = n.user_id "
    "  AND a.pausa_hasta > (now() AT TIME ZONE 'Europe/Madrid')::date) "
    f"AND ({_REGLA_AL_MOMENTO.format(alias='n')} OR NOT EXISTS ("
    "  SELECT 1 FROM user_notifications h WHERE h.user_id = n.user_id "
    "  AND h.type = 'rule_match' AND h.push_at >= date_trunc('day', now(), 'Europe/Madrid') "
    f" AND NOT {_REGLA_AL_MOMENTO.format(alias='h')}))))"
)


def personas_con_push() -> list[int]:
    """Quién tiene algo por mandar a sus dispositivos."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT n.user_id FROM user_notifications n "
            f"WHERE {_PUSH_ENVIABLE} ORDER BY n.user_id"
        ).fetchall()
    return [int(user_id) for (user_id,) in filas]


def reclamar_push(user_id: int) -> list[PushPendiente]:
    """Da por enviado lo pendiente de esa persona y lo devuelve, para que nadie más lo mande.

    Se reclama antes de enviar: si el proceso muere en medio, ese aviso se queda en la
    campana y no sale dos veces.
    """
    with connect() as c:
        filas = rows_to_dicts(
            c.execute(
                "WITH enviadas AS (UPDATE user_notifications n SET push_at = now() "
                f"WHERE {_IDENT_ID} AND {_PUSH_ENVIABLE} RETURNING n.*) "
                "SELECT n.id, n.user_id, n.type, n.push_titulo, n.licitacion_id, "
                f"n.organization_id, {_PURSUIT_DE_LA_ALERTA} FROM enviadas n ORDER BY n.id",
                (user_id, user_id),
            )
        )
    return typed_rows(PushPendiente, filas)


def devolver_push(user_id: int, ids: list[int]) -> None:
    """Lo que ningún dispositivo llegó a aceptar vuelve a estar pendiente."""
    with connect() as c:
        c.execute(
            f"UPDATE user_notifications SET push_at = NULL WHERE {_IDENT_ID} AND id = ANY(%s)",
            (user_id, user_id, ids),
        )


class AvisoDeRegla(TypedDict):
    """El aviso de la campana que una regla dejó sobre un expediente."""

    cuando: str
    rule_id: int | None


def ultimo_aviso(user_id: int) -> str | None:
    """Cuándo le entró a esa persona lo último que tiene en la campana."""
    with connect_read() as c:
        fila = c.execute(
            f"SELECT MAX(created_at) FROM user_notifications WHERE {_IDENT_ID}", (user_id, user_id)
        ).fetchone()
    return fila[0] if fila else None


def aviso_de_regla(user_id: int, licitacion_id: str) -> AvisoDeRegla | None:
    """El aviso por regla de ese expediente. Hay uno por persona, casen las reglas que casen."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT created_at AS cuando, rule_id FROM user_notifications "
            f"WHERE {_IDENT_ID} AND licitacion_id = %s AND type = 'rule_match' "
            "ORDER BY created_at LIMIT 1",
            (user_id, user_id, licitacion_id),
        )
        return next(iter(typed_rows(AvisoDeRegla, rows_to_dicts(cur))), None)


class PaginaAlertas(TypedDict):
    """Una página de la bandeja de alertas de una persona en una organización."""

    items: list[dict[str, Any]]
    #: Cuántas alertas cumplen el filtro, no cuántas trae la página.
    total: int
    #: Las no leídas, sea cual sea el filtro: es el número del distintivo de la
    #: campana, y no puede bajar porque alguien mire solo las leídas.
    sin_leer: int


def listar_alertas(
    organization_id: int,
    *,
    user_id: int,
    estado: EstadoLectura = "todas",
    limit: int = 20,
    offset: int = 0,
    agrupadas: bool = False,
) -> PaginaAlertas:
    """La bandeja completa de la campana, paginada y con filtro de lectura.

    Es lo que el canal ``in_app`` del outbox (``scheduler/jobs/event_dispatch``)
    y los productores directos (reglas, plazos) dejaron para esta persona en
    esta organización: lo suyo, no el mercado.

    El orden es **cronológico** (lo más reciente arriba, ``id`` como
    desempate) y no «sin leer primero» como la vista previa antigua: con
    paginación por desplazamiento, un orden que dependa de ``read_at`` movería
    de página la alerta que alguien acaba de abrir y la página siguiente
    saltaría una. Lo nuevo entra por arriba; lo leído se queda donde estaba.

    ``organization_id`` es obligatorio: una lectura sin ámbito mezclaría las
    bandejas de todas las organizaciones de la persona, y la campana trabaja
    sobre la organización activa, como el resto de la consola.

    ``pursuit_id`` llega resuelto igual que en
    ``services.notifications.get_user_alerts``: si el expediente ya es una
    oportunidad de la organización, la campana enlaza a su ficha.

    Con ``agrupadas``, las licitaciones de un mismo disparo de una regla son una
    sola entrada: ``ids`` trae todas, el resto de columnas son de la primera que
    se escribió (la publicada más tarde, que es el orden del disparo), está
    leída cuando lo están todas y los recuentos son de entradas.
    """
    filtro = _PREDICADO_LECTURA[estado]
    en_org, params = _ambito(user_id, organization_id)
    grupos = (
        "WITH g AS (SELECT MIN(n.id) AS id, ARRAY_AGG(n.id ORDER BY n.id) AS ids, "
        "BOOL_AND(n.read_at IS NOT NULL) AS leida FROM user_notifications n "
        f"WHERE {_IDENT_N}{en_org} "
        f"GROUP BY {_CLAVE_DE_AVISO if agrupadas else 'n.id'}) "
    )
    with connect_read() as c:
        cur = c.execute(
            f"{grupos}SELECT {_COLUMNAS_ALERTA}, "
            "CASE WHEN g.leida THEN n.read_at END AS read_at, g.ids "
            f"FROM g JOIN user_notifications n ON n.id = g.id WHERE TRUE{filtro} "
            f"ORDER BY {instante_sql('user_notifications', 'created_at', 'n')} DESC, "
            "n.id DESC LIMIT %s OFFSET %s",
            (*params, limit, offset),
        )
        items = rows_to_dicts(cur)
        # Los dos recuentos en una sola consulta: ``FILTER`` ahorra el segundo
        # viaje que pediría el número del distintivo.
        fila = c.execute(
            f"{grupos}SELECT COUNT(*) FILTER (WHERE TRUE{filtro}), "
            "COUNT(*) FILTER (WHERE NOT g.leida) FROM g",
            params,
        ).fetchone()
    total, sin_leer = (int(fila[0]), int(fila[1])) if fila else (0, 0)
    return PaginaAlertas(items=items, total=total, sin_leer=sin_leer)


# ---------------------------------------------------------------------------
# Alertas in-app de la campana y preferencias de correo
#
# Vivían en ``services/notifications.py`` con ``connect``/``connect_read``
# importados en el servicio (whitelist TID251) y diez ``noqa: S608``. ADR-022:
# el SQL vive en ``db/``; el servicio conserva lo que es regla —el modo por
# defecto de cada evento, la validación contra el catálogo y el fail-safe de la
# lectura—. El comportamiento es el mismo, sentencia a sentencia.
# ---------------------------------------------------------------------------


def alertas_de_usuario(
    limit: int = 50,
    organization_id: int | None = None,
    *,
    user_id: int,
) -> list[dict[str, Any]]:
    """Alertas de reglas/plazos, las no leídas primero y luego por fecha.

    ``pursuit_id`` sale de ``_PURSUIT_DE_LA_ALERTA`` por ``(organization_id,
    licitacion_id)``: ver ``services.notifications.get_user_alerts``.
    """
    en_org, params = _ambito(user_id, organization_id)
    creado = instante_sql("user_notifications", "created_at", "n")
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLUMNAS_ALERTA}, n.read_at FROM user_notifications n "
            f"WHERE {_IDENT_N}{en_org} ORDER BY n.read_at IS NOT NULL, {creado} DESC LIMIT %s",
            (*params, limit),
        )
        return rows_to_dicts(cur)


def exportar_alertas_de_usuario(user_id: int, *, limit: int) -> list[dict[str, object]]:
    """Las alertas de la persona, de todas sus organizaciones, para su export RGPD.

    De un equipo que dejó queda la constancia de que se le avisó, no lo que escribió el equipo
    ni la oportunidad y el destino, que se calculan al leer y dirían lo que tiene hoy (ver
    ``PursuitRepository.export_personal_data``).
    """
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLUMNAS_ALERTA}, n.read_at, n.organization_id, "
            "(n.organization_id IS NULL OR EXISTS (SELECT 1 FROM organization_memberships m "
            "WHERE m.organization_id = n.organization_id AND m.user_id = %s "
            "AND m.status = 'active')) AS legible "
            f"FROM user_notifications n WHERE {_IDENT_N} ORDER BY n.id DESC LIMIT %s",
            (user_id, user_id, user_id, limit),
        )
        filas = rows_to_dicts(cur)
    del_equipo = dict.fromkeys(("title", "body", "pursuit_id", "destino"))
    return [fila if fila.pop("legible") else fila | del_equipo for fila in filas]


def contar_alertas_sin_leer(organization_id: int | None = None, *, user_id: int) -> int:
    """Número de alertas no leídas del usuario (en la organización, si se da)."""
    en_org, params = _ambito(user_id, organization_id)
    with connect_read() as c:
        row = c.execute(
            f"SELECT COUNT(*) FROM user_notifications n WHERE {_IDENT_N}{en_org} AND n.read_at IS NULL",
            params,
        ).fetchone()
    return int(row[0]) if row else 0


def marcar_alertas_leidas(
    alert_ids: list[int],
    organization_id: int | None = None,
    *,
    user_id: int,
) -> None:
    """Marca como leídas las alertas indicadas que sigan sin leer."""
    if not alert_ids:
        return
    en_org, params = _ambito(user_id, organization_id)
    with connect() as c:
        c.execute(
            f"UPDATE user_notifications n SET read_at = %s WHERE {_IDENT_N}{en_org} "
            "AND n.id = ANY(%s) AND n.read_at IS NULL",
            (now_utc_iso(), *params, alert_ids),
        )


def marcar_todas_alertas_leidas(organization_id: int | None = None, *, user_id: int) -> None:
    """Marca como leídas todas las alertas pendientes del usuario."""
    en_org, params = _ambito(user_id, organization_id)
    with connect() as c:
        c.execute(
            f"UPDATE user_notifications n SET read_at = %s WHERE {_IDENT_N}{en_org} AND n.read_at IS NULL",
            (now_utc_iso(), *params),
        )


def borrar_alertas_de_usuario(user_key: str, *, user_id: int | None = None) -> int:
    """Borra todas las alertas in-app del usuario (GDPR). Filas borradas.

    Se lleva también sus marcas de lectura: ``notification_reads`` guarda qué
    vio y cuándo (de ahí sale su «última visita»), que es dato personal. Las
    marcas no cuentan en lo que devuelve, que siguen siendo alertas.
    """
    with connect() as c:
        c.execute(
            f"DELETE FROM notification_reads WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        cur = c.execute(
            f"DELETE FROM user_notifications WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        return int(cur.rowcount)


def leer_modo_email(event_type: str, *, user_id: int) -> str | None:
    """El ``modo`` guardado para ese usuario y evento, o ``None`` si no hay fila.

    Con identidad dual pueden convivir dos filas: la del ``user_id`` (desde
    v165 una sola, y sin clave) y una que el backfill no resolvió, sólo con la
    clave que la base deriva del id. Gana la del id; entre iguales, la más
    reciente. No captura errores: el fail-safe hacia el modo por defecto es
    regla del servicio (``services.notifications.modo_email_de``).
    """
    with connect_read() as c:
        row = c.execute(
            f"SELECT modo FROM user_event_prefs WHERE {_IDENT_ID} AND event_type = %s "
            "ORDER BY CASE WHEN user_id = %s THEN 0 ELSE 1 END, updated_at DESC LIMIT 1",
            (user_id, user_id, event_type, user_id),
        ).fetchone()
    if row is None:
        return None
    return None if row[0] is None else str(row[0])


def borrar_preferencias_email(user_key: str, *, user_id: int | None = None) -> int:
    """Borra las preferencias de correo del usuario (GDPR). Filas borradas."""
    with connect() as c:
        cur = c.execute(
            f"DELETE FROM user_event_prefs WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        return int(cur.rowcount)
