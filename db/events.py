"""Event sourcing ligero — append-only log de eventos de dominio, y **outbox**.

La tabla ``domain_events`` almacena eventos inmutables, salvo el extracto de una
mención, que se quita al borrar el comentario::

    domain_events(id, event_type, aggregate_id, aggregate_type,
                  payload_json, actor_id, created_at,
                  organization_id, dispatched_at)      -- v107

Desde el plan 2026-09 v2 (S4.1) esta tabla es además el **outbox** del
producto: una mutación relevante escribe su evento en la misma transacción que
el cambio, y un despachador (``scheduler/jobs/event_dispatch.py``) lo abanica
después hacia ``user_notifications``, ``pending_digests``,
``webhook_deliveries`` y la señal de caché. Antes cada productor escribía
directamente en el almacén de salida que le convenía, así que añadir un canal
obligaba a tocar todos los productores y una entrega fallida no dejaba rastro
de qué la había originado.

Dos entradas, y la diferencia importa:

- :func:`append_domain_event` **valida contra el catálogo** de
  ``shared/events.py`` y es la que usan los productores nuevos. Un tipo mal
  escrito falla donde se escribe, no seis horas después en el despachador.
- :func:`append_event` no valida. Es la puerta histórica y la siguen usando la
  señal de caché y ``services/tech_signal.py``, además de los tests que
  ejercen el log genérico con tipos inventados. Convertirla en estricta habría
  significado meter en el catálogo nombres que no son eventos de producto.

Idempotencia del abanico: ``domain_event_dispatches`` lleva un único por
``(event_id, canal)``. El despachador reclama el par antes de entregar, así
que una interrupción a mitad no duplica entregas al reintentar. Los canales con
varios destinatarios (correo inmediato, webhooks) anotan además una fila por
cada uno que ya lo recibió (:func:`registrar_entrega`).

Uso:
    from db.events import append_domain_event, get_events

    append_domain_event(
        "pursuit.created", pursuit_id, "pursuit",
        {"pursuit_id": 1, "licitacion_id": "X", "organization_id": 7},
        organization_id=7, actor_id=user_id, conn=c,
    )
"""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from collections.abc import Collection
from contextlib import nullcontext
from contextvars import ContextVar
from datetime import timedelta
from typing import TYPE_CHECKING, Any, TypedDict

from db.database import connect, connect_read, now_utc, now_utc_iso
from db.repositories.base import ColaDeCorreo, rows_to_dicts, typed_rows
from observability.logging import get_logger
from shared.dates import instante_utc
from shared.events import CATALOGO, Canal, validar_payload, validar_tipo

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)

#: Duración máxima de un reclamo en vuelo antes de poder ser retomado (segundos).
CHANNEL_LEASE_SECONDS = 300

#: Tokens de propiedad de lease por ``(event_id, canal)`` en el contexto activo.
#: Garantiza que un worker lento cuyo lease expiró y fue retomado por otro
#: proceso nunca complete ni borre el reclamo del nuevo propietario.
_LEASE_TOKENS: ContextVar[dict[tuple[int, str], str] | None] = ContextVar(
    "_LEASE_TOKENS", default=None
)


class Seguidor(TypedDict):
    """Quién sigue un expediente, en una organización (:func:`seguidores_de_licitaciones`)."""

    organization_id: int | None
    #: ``None`` en un favorito legado cuya clave no es de ningún usuario.
    user_id: int | None
    #: Solo lo sabe esta persona: favorito sin compartir y sin oportunidad abierta del equipo.
    privado: bool


class EventoDominio(TypedDict):
    """Una fila de ``domain_events`` con ``payload_json`` ya decodificado."""

    id: int
    event_type: str
    aggregate_id: str
    aggregate_type: str
    actor_id: int | None
    created_at: str
    # Any: cada tipo de evento define su payload (``shared.events``); aquí es JSON libre.
    payload: dict[str, Any]


class EventoPendiente(EventoDominio):
    """Un evento de :func:`pending_events`, que trae además su organización."""

    organization_id: int | None


_CACHE_INVALIDATION_EVENT = "cache.invalidated"
_CACHE_INVALIDATION_AGGREGATE_ID = "global"
_CACHE_INVALIDATION_AGGREGATE_TYPE = "cache"

#: Techo de la alerta de ``domain_events_pending``. El plan pide avisar si la
#: cola supera 1.000 durante una hora; la ventana la impone la regla de
#: Prometheus, este número es el umbral que comparte con ella.
UMBRAL_PENDIENTES_ALERTA = 1000

#: TTL del muestreo de la cola para ``/metrics``. Prometheus raspa cada pocos
#: segundos y el conteo es una lectura a BD: sin memoización, el endpoint de
#: métricas abriría una conexión por scrape para un número que cambia lento.
_TTL_MUESTREO_PENDIENTES_S = 20.0

_pendientes_cache: tuple[float, int] = (0.0, 0)
_metrica_pendientes_registrada = False


_INSERT_EVENTO = (
    "INSERT INTO domain_events "
    "(event_type, aggregate_id, aggregate_type, payload_json, actor_id, created_at, "
    " organization_id) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id"
)

_SELECT_EVENTO = (
    "SELECT id, event_type, aggregate_id, aggregate_type, payload_json, actor_id, created_at "
    "FROM domain_events "
)

#: La reserva ``(event_id, canal)`` sin completar y, si hay token, solo la nuestra.
_RECLAMO_PROPIO = (
    "event_id = %s AND canal = %s AND completed_at IS NULL "
    "AND (%s::text IS NULL OR lease_token = %s)"
)


def append_event(
    event_type: str,
    aggregate_id: str | int,
    aggregate_type: str,
    payload: dict[str, Any],
    *,
    actor_id: int | None = None,
    organization_id: int | None = None,
    conn: _PgConnAdapter | None = None,
) -> int:
    """Añade un evento al log. Devuelve el ID del evento creado.

    **No valida el tipo**: es la puerta histórica y la usan la señal de caché
    (``cache.invalidated``) y ``services/tech_signal.py`` con nombres que no
    son eventos de producto. Para todo lo que el despachador tiene que
    repartir, la puerta es :func:`append_domain_event`, que sí valida.

    ``conn`` permite escribir el evento **en la transacción de quien llama**,
    que es lo que convierte esta tabla en un outbox: si la mutación se revierte,
    su evento se va con ella y nadie entrega un aviso de algo que no pasó. Sin
    ``conn`` abre su propia transacción, como siempre.

    ``actor_id`` es el id numérico del usuario que origina el evento:
    ``domain_events.actor_id`` es ``INTEGER`` en Postgres. Antes se insertaba
    ``str(actor_id)``, lo que SQLite aceptaba por afinidad de tipos pero
    Postgres rechaza con ``InvalidTextRepresentation`` en cuanto el valor no
    es numérico. Detectado al correr la suite contra el motor real (ADR-018).
    """
    payload_json = json.dumps(payload, ensure_ascii=False, default=str)
    params = (
        event_type,
        str(aggregate_id),
        aggregate_type,
        payload_json,
        int(actor_id) if actor_id is not None else None,
        now_utc_iso(),
        int(organization_id) if organization_id is not None else None,
    )
    with nullcontext(conn) if conn is not None else connect() as c:
        row = c.execute(_INSERT_EVENTO, params).fetchone()
    event_id = int(row[0]) if row else 0
    log.debug("event_appended", event_type=event_type, aggregate_id=aggregate_id, event_id=event_id)
    return event_id


def append_domain_event(
    event_type: str,
    aggregate_id: str | int,
    aggregate_type: str,
    payload: dict[str, Any],
    *,
    organization_id: int | None = None,
    actor_id: int | None = None,
    conn: _PgConnAdapter | None = None,
) -> int:
    """Escribe un evento **del catálogo** en el outbox. Devuelve su id.

    Valida tipo y campos obligatorios contra ``shared/events.py`` antes de
    tocar la base: un evento con el nombre mal escrito, o sin los datos que su
    plantilla y su notificación necesitan, no puede llegar a la tabla.

    Raises:
        TipoDeEventoDesconocido: el tipo no está en el catálogo.
        PayloadIncompleto: faltan campos obligatorios del tipo.
    """
    validar_tipo(event_type)
    validar_payload(event_type, payload)
    return append_event(
        event_type,
        aggregate_id,
        aggregate_type,
        payload,
        actor_id=actor_id,
        organization_id=organization_id,
        conn=conn,
    )


def get_events(
    aggregate_type: str,
    aggregate_id: str | int,
    *,
    event_type: str | None = None,
    limit: int = 1000,
) -> list[EventoDominio]:
    """Devuelve todos los eventos de un agregado, ordenados por created_at.

    Por el pool de escritura a propósito, como :func:`agregados_con_evento`: los
    productores la leen para no emitir dos veces, y esa decisión tiene que ver
    lo que acaban de escribir.
    """
    params: list[object] = [aggregate_type, str(aggregate_id)]
    extra = ""
    if event_type:
        extra = " AND event_type=%s"
        params.append(event_type)
    params.append(limit)
    with connect() as c:
        cur = c.execute(
            f"{_SELECT_EVENTO}WHERE aggregate_type=%s AND aggregate_id=%s{extra} "
            f"ORDER BY created_at, id LIMIT %s",
            params,
        )
        return typed_rows(EventoDominio, _con_payload(cur))


def _con_payload(cur: _PgConnAdapter) -> list[dict[str, Any]]:
    """Las filas de ``domain_events`` con ``payload_json`` ya abierto en ``payload``."""
    eventos = rows_to_dicts(cur)
    for ev in eventos:
        try:
            ev["payload"] = json.loads(ev.pop("payload_json") or "{}")
        except (TypeError, ValueError):
            # Un payload ilegible no puede parar la cola entera: el evento se
            # despacha con payload vacío y queda el aviso para investigarlo.
            log.warning("domain_event_payload_ilegible", event_id=ev["id"])
            ev["payload"] = {}
    return eventos


def agregados_con_evento(
    event_type: str, aggregate_type: str, aggregate_ids: Collection[str]
) -> set[str]:
    """Cuáles de esos agregados ya tienen un evento de ese tipo.

    La idempotencia de los productores que corren en cada pasada: preguntan por
    todos sus candidatos en una consulta y emiten solo los que faltan.
    """
    if not aggregate_ids:
        return set()
    with connect() as c:
        filas = c.execute(
            "SELECT DISTINCT aggregate_id FROM domain_events "
            "WHERE event_type=%s AND aggregate_type=%s AND aggregate_id = ANY(%s)",
            (event_type, aggregate_type, list(aggregate_ids)),
        ).fetchall()
    return {str(fila[0]) for fila in filas}


def eventos_de_agregados(
    event_type: str, aggregate_type: str, aggregate_ids: Collection[str]
) -> dict[str, list[EventoDominio]]:
    """Los eventos de ese tipo de varios agregados, por agregado y del más viejo al más nuevo.

    Para el productor al que no le basta con saber si hay evento
    (:func:`agregados_con_evento`) sino qué decía el anterior. Por el pool de
    escritura, por lo mismo que :func:`get_events`.
    """
    if not aggregate_ids:
        return {}
    with connect() as c:
        cur = c.execute(
            _SELECT_EVENTO
            + "WHERE event_type=%s AND aggregate_type=%s AND aggregate_id = ANY(%s) ORDER BY id",
            (event_type, aggregate_type, list(aggregate_ids)),
        )
        eventos = typed_rows(EventoDominio, _con_payload(cur))
    por_agregado: dict[str, list[EventoDominio]] = {}
    for evento in eventos:
        por_agregado.setdefault(str(evento["aggregate_id"]), []).append(evento)
    return por_agregado


def relanzamientos_avisados(licitacion_ids: Collection[str]) -> list[tuple[str, str, int | None]]:
    """``(la nueva, la anterior, organización)`` de cada ``licitacion.relanzada`` de esas."""
    if not licitacion_ids:
        return []
    with connect() as c:
        filas = c.execute(
            "SELECT aggregate_id, payload_json::jsonb ->> 'anterior_id', organization_id "
            "FROM domain_events WHERE event_type = 'licitacion.relanzada' "
            "AND (aggregate_id = ANY(%s) OR payload_json::jsonb ->> 'anterior_id' = ANY(%s))",
            (list(licitacion_ids), list(licitacion_ids)),
        ).fetchall()
    return [(str(nueva), str(anterior), organizacion) for nueva, anterior, organizacion in filas]


def casaron_con_una_alerta(licitacion_ids: Collection[str]) -> set[str]:
    """Las que alguna regla de un cliente ya encontró: su aviso enlaza a ellas."""
    if not licitacion_ids:
        return set()
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT l FROM domain_events, "
            "jsonb_array_elements_text(payload_json::jsonb -> 'licitaciones') l "
            "WHERE event_type = 'watchlist_rule.matched' AND l = ANY(%s)",
            (list(licitacion_ids),),
        ).fetchall()
    return {str(f[0]) for f in filas}


def vencimientos_contados_por_cuentas(
    organization_ids: Collection[int], licitacion_ids: Collection[str]
) -> set[tuple[int, int, str, str]]:
    """``(persona, organización, contrato, fecha de fin)`` de cada ``cuenta.vencimiento_proximo``.

    El agregado de ese evento es ``<cuenta>:<contrato>``. Por el pool de
    escritura, como :func:`get_events`: su productor corre justo antes que quien
    la llama, en la misma pasada.
    """
    if not organization_ids or not licitacion_ids:
        return set()
    with connect() as c:
        filas = c.execute(
            "SELECT organization_id, payload_json FROM domain_events "
            "WHERE event_type = 'cuenta.vencimiento_proximo' AND organization_id = ANY(%s) "
            "  AND substr(aggregate_id, strpos(aggregate_id, ':') + 1) = ANY(%s)",
            (list(organization_ids), list(licitacion_ids)),
        ).fetchall()
    contados: set[tuple[int, int, str, str]] = set()
    for organization_id, payload_json in filas:
        payload = json.loads(str(payload_json))
        contados.update(
            (
                int(seguidor["user_id"]),
                int(organization_id),
                str(payload.get("licitacion_id")),
                str(payload.get("fecha_fin")),
            )
            for seguidor in payload.get("seguidores") or []
            if seguidor.get("user_id") is not None
        )
    return contados


def agregados_pendientes(event_type: str, aggregate_type: str) -> set[str]:
    """Agregados con un evento de ese tipo que el despachador aún no repartió.

    Lo usa el productor de reglas: su anti-join mira la campana, que el
    despachador escribe después, así que reevaluar una regla con su aviso aún
    en cola lo emitiría dos veces. Usa el índice parcial de pendientes (v107).
    """
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT aggregate_id FROM domain_events "
            "WHERE dispatched_at IS NULL AND event_type=%s AND aggregate_type=%s",
            (event_type, aggregate_type),
        ).fetchall()
    return {str(fila[0]) for fila in filas}


def get_events_by_type(event_type: str, *, limit: int = 500) -> list[EventoDominio]:
    """Los eventos de un tipo concreto, del más viejo al más nuevo."""
    with connect_read() as c:
        cur = c.execute(
            _SELECT_EVENTO + "WHERE event_type=%s ORDER BY created_at, id LIMIT %s",
            (event_type, limit),
        )
        return typed_rows(EventoDominio, _con_payload(cur))


# ── Outbox: cola pendiente, reclamo por canal y métrica ──────────────────────


def pending_events(limit: int = 200, *, salvo: Collection[int] = ()) -> list[EventoPendiente]:
    """Eventos aún sin despachar, por turnos: el más antiguo de cada organización,
    luego el segundo de cada una, y así.

    La cola de una organización no retrasa a las demás. Los que no son de ninguna
    comparten turno.

    ``salvo`` son los ya intentados en la pasada: los que fallaron siguen pendientes
    y volverían a ocupar el lote. Con turnos no sirve recordar el último id, porque
    detrás de él quedan eventos más antiguos sin repartir.

    El orden es por ``id`` y no por ``created_at``: ``created_at`` es TEXT ISO
    y dos eventos escritos en el mismo milisegundo empatarían, mientras que la
    secuencia de la tabla es total.
    """
    with connect_read() as c:
        cur = c.execute(
            # El turno se calcula solo con los ids: ordenar la cola entera con sus
            # payloads costaría memoria para quedarse con un lote.
            "WITH turnos AS ("
            "  SELECT id, row_number() OVER (PARTITION BY organization_id ORDER BY id) AS turno "
            "  FROM domain_events WHERE dispatched_at IS NULL AND id <> ALL(%s::int[])"
            "), lote AS (SELECT id, turno FROM turnos ORDER BY turno, id LIMIT %s) "
            "SELECT e.id, e.event_type, e.aggregate_id, e.aggregate_type, e.payload_json, "
            "       e.actor_id, e.created_at, e.organization_id "
            "FROM lote JOIN domain_events e ON e.id = lote.id ORDER BY lote.turno, e.id",
            (list(salvo), limit),
        )
        return typed_rows(EventoPendiente, _con_payload(cur))


def _obtener_lease_token(event_id: int, canal: Canal) -> str | None:
    return (_LEASE_TOKENS.get() or {}).get((event_id, canal))


def _olvidar_lease_token(event_id: int, canal: Canal) -> None:
    actuales = _LEASE_TOKENS.get() or {}
    _LEASE_TOKENS.set({k: v for k, v in actuales.items() if k != (event_id, canal)} or None)


def claim_channel(
    event_id: int,
    canal: Canal,
    *,
    lease_seconds: int = CHANNEL_LEASE_SECONDS,
) -> bool:
    """Reclama ``(event_id, canal)`` con lease acotado y token propio (revisión ``v195``).

    Devuelve ``True`` solo si la reserva es nuestra. Si un despachador previo
    murió a mitad sin completar ni liberar el canal, otro puede retomarlo en
    cuanto vence ``lease_until``; un canal completado (``completed_at`` no nulo)
    o con lease vigente nunca se reentrega.
    """
    ahora = now_utc()
    ahora_iso = ahora.isoformat()
    vence_iso = (ahora + timedelta(seconds=max(1, int(lease_seconds)))).isoformat()
    lease_token = uuid.uuid4().hex
    with connect() as c:
        cur = c.execute(
            "INSERT INTO domain_event_dispatches "
            "(event_id, canal, created_at, lease_until, lease_token) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (event_id, canal) DO UPDATE "
            "SET created_at = EXCLUDED.created_at, "
            "    lease_until = EXCLUDED.lease_until, "
            "    lease_token = EXCLUDED.lease_token "
            "WHERE domain_event_dispatches.completed_at IS NULL "
            "AND domain_event_dispatches.lease_until IS NOT NULL "
            "AND domain_event_dispatches.lease_until < EXCLUDED.created_at",
            (event_id, canal, ahora_iso, vence_iso, lease_token),
        )
        reclamado = bool(cur.rowcount > 0)
    if reclamado:
        _LEASE_TOKENS.set({**(_LEASE_TOKENS.get() or {}), (event_id, canal): lease_token})
    return reclamado


def complete_channel(event_id: int, canal: Canal) -> None:
    """Sella ``(event_id, canal)`` como entregado (``completed_at``) y cierra su lease.

    Si el contexto actual registró un ``lease_token`` en :func:`claim_channel`,
    exige que coincida en BD (``AND lease_token = %s``) junto con
    ``completed_at IS NULL`` para que un worker lento cuyo lease ya fue
    retomado por otro proceso nunca complete el reclamo ajeno.
    """
    token = _obtener_lease_token(event_id, canal)
    with connect() as c:
        c.execute(
            "UPDATE domain_event_dispatches "
            "SET completed_at = %s, lease_until = NULL, lease_token = NULL "
            f"WHERE {_RECLAMO_PROPIO}",
            (now_utc_iso(), event_id, canal, token, token),
        )
    _olvidar_lease_token(event_id, canal)


def entregas_registradas(event_id: int, canal: Canal) -> set[str]:
    """Destinatarios que ya recibieron ese evento por ese canal (:func:`registrar_entrega`)."""
    prefijo = f"{canal}:"
    with connect() as c:
        filas = c.execute(
            "SELECT canal FROM domain_event_dispatches "
            "WHERE event_id = %s AND starts_with(canal, %s)",
            (event_id, prefijo),
        ).fetchall()
    return {str(fila[0]).removeprefix(prefijo) for fila in filas}


def registrar_entrega(event_id: int, canal: Canal, destinatario: str) -> None:
    """Anota que ``destinatario`` ya tiene el evento, en una fila ``canal:destinatario``.

    Es para los canales que salen a varios: si uno falla se libera el canal
    entero, y sin estas filas el reintento repetiría a los que ya lo recibieron.

    Se anota **después** de entregar y ya completada, no se reclama antes: un
    reclamo huérfano haría que :func:`_reabrir_caducados` reabriera el evento.
    ``destinatario`` es un id opaco, nunca un correo: la tabla la lee el MCP.
    """
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO domain_event_dispatches (event_id, canal, created_at, completed_at) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (event_id, canal) DO NOTHING",
            (event_id, f"{canal}:{destinatario}", ahora, ahora),
        )


class EnvioDeEvento(TypedDict):
    """Un evento que salió por correo a una persona: cuándo y de qué tipo."""

    cuando: str
    tipo: str


def envios_por_correo(user_id: int, *, limit: int) -> list[EnvioDeEvento]:
    """Los últimos eventos que se mandaron por correo a esa persona nada más pasar.

    Los que esperan a un resumen están en ``pending_digests``. De sus plazos se anota
    además la entrega, como ``digest:<organización>:<persona>:resumen``, y no salen aquí.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT d.completed_at AS cuando, e.event_type AS tipo "
            "FROM domain_event_dispatches d JOIN domain_events e ON e.id = d.event_id "
            "WHERE starts_with(d.canal, 'digest:') AND split_part(d.canal, ':', 3) = %s "
            "  AND split_part(d.canal, ':', 4) = '' "
            "ORDER BY d.id DESC LIMIT %s",
            (str(user_id), limit),
        )
        return typed_rows(EnvioDeEvento, rows_to_dicts(cur))


def _reabrir_caducados(conn: _PgConnAdapter, ahora_iso: str) -> int:
    """Reabre eventos con algún canal cuyo lease caducó sin completarse (``v195``).

    Cubre el caso en que un proceso muere tras ``claim_channel`` mientras otra
    pasada concurrente ya marcó ``dispatched_at`` en ``domain_events``: al
    caducar ``lease_until``, el evento vuelve a la cola y solo se reintenta el
    canal no completado.
    """
    cur = conn.execute(
        "UPDATE domain_events "
        "SET dispatched_at = NULL "
        "WHERE dispatched_at IS NOT NULL "
        "AND id IN ("
        "  SELECT event_id FROM domain_event_dispatches "
        "  WHERE completed_at IS NULL "
        "  AND lease_until IS NOT NULL "
        "  AND lease_until < %s"
        ")",
        (ahora_iso,),
    )
    return int(cur.rowcount or 0)


def reabrir_reclamos_caducados(ahora_iso: str | None = None) -> int:
    """:func:`_reabrir_caducados` en su propia transacción.

    El despachador no pasa por aquí: reabre dentro de :func:`caducar_pendientes`.
    """
    with connect() as c:
        return _reabrir_caducados(c, ahora_iso or now_utc_iso())


def release_channel(event_id: int, canal: Canal) -> None:
    """Libera un reclamo cuyo canal falló, para que el reintento lo repita.

    Sin esto, un webhook caído consumiría su reserva en el primer intento y la
    entrega no se volvería a intentar jamás: la idempotencia se convertiría en
    pérdida de mensajes.

    Si el contexto actual registró un ``lease_token`` en :func:`claim_channel`,
    exige ``AND lease_token = %s`` para que un worker lento cuyo lease expiró
    nunca borre el reclamo del nuevo worker ni reabra un evento ya completado.

    Además **reabre el evento** (``dispatched_at = NULL``) en la misma
    transacción cuando efectivamente libera la fila.
    """
    token = _obtener_lease_token(event_id, canal)
    with connect() as c:
        cur = c.execute(
            f"DELETE FROM domain_event_dispatches WHERE {_RECLAMO_PROPIO}",
            (event_id, canal, token, token),
        )
        if cur.rowcount > 0:
            c.execute(
                "UPDATE domain_events SET dispatched_at = NULL WHERE id = %s",
                (event_id,),
            )
    _olvidar_lease_token(event_id, canal)


def mark_dispatched(
    event_id: int,
    *,
    expected_channels: Collection[Canal] | None = None,
) -> bool:
    """Marca el evento como despachado (todos sus canales resueltos).

    Si se recibe ``expected_channels`` (no vacío), solo escribe
    ``dispatched_at`` cuando todos los canales esperados ya tienen
    ``completed_at IS NOT NULL`` en ``domain_event_dispatches``, evitando que
    una pasada concurrente cierre el evento mientras otro worker entrega un
    canal en vuelo. Devuelve ``True`` si selló la fila.
    """
    canales = list(dict.fromkeys(expected_channels)) if expected_channels else []
    with connect() as c:
        if canales:
            cur = c.execute(
                "UPDATE domain_events SET dispatched_at = %s "
                "WHERE id = %s AND dispatched_at IS NULL "
                "AND ("
                "  SELECT COUNT(DISTINCT canal) FROM domain_event_dispatches "
                "  WHERE event_id = %s AND canal = ANY(%s) AND completed_at IS NOT NULL"
                ") = %s",
                (now_utc_iso(), event_id, event_id, canales, len(canales)),
            )
        else:
            cur = c.execute(
                "UPDATE domain_events SET dispatched_at = %s "
                "WHERE id = %s AND dispatched_at IS NULL",
                (now_utc_iso(), event_id),
            )
        return bool(cur.rowcount > 0)


def sellar_sin_canal(con_canal: Collection[str]) -> int:
    """Saca de la cola los pendientes cuyo tipo no está en ``con_canal``. Devuelve cuántos.

    Una sola sentencia: de uno en uno (:func:`mark_dispatched`) cada evento cuesta una
    transacción, y un millar se comía el presupuesto de la pasada sin entregar nada.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE domain_events SET dispatched_at = %s "
            "WHERE dispatched_at IS NULL AND event_type <> ALL(%s)",
            (now_utc_iso(), list(con_canal)),
        )
        return int(cur.rowcount)


def caducar_pendientes(
    creados_antes_de: str,
    *,
    salvo: Collection[str] = (),
    sin_intento_antes_de: str | None = None,
    vencen_hasta: str | None = None,
) -> dict[str, int]:
    """Da por despachados, **sin entregarlos**, los pendientes anteriores a la marca.

    Devuelve el conteo por ``event_type`` de lo que caducó. Es la política de
    antigüedad máxima del despachador (``EVENT_DISPATCH_MAX_AGE_HOURS``): un
    aviso de hace una semana no es noticia, y entregar de golpe la cola
    acumulada sería un aluvión de correos y webhooks sobre cosas que ya no
    importan.

    Una sola sentencia y no un bucle por lote: la cola que motivó esto tenía
    semanas de eventos, y caducarlos de doscientos en doscientos habría costado
    decenas de pasadas del cierre.

    ``created_at`` es TEXT ISO en UTC escrito por ``now_utc_iso`` (mismo
    formato en todas las filas), así que la comparación de cadenas ordena como
    la de instantes. Se evita el ``::timestamptz`` a propósito: una sola fila
    con una marca ilegible haría fallar la sentencia entera y la cola no se
    podría caducar nunca.

    ``salvo`` son tipos que no caducan nunca: los que su productor ya dio por
    avisados al escribirlos (``shared.events.TIPOS_SIN_CADUCIDAD``).

    ``sin_intento_antes_de`` es la marca para los que no tienen ninguna fila en
    ``domain_event_dispatches``: esperan turno, no se atascaron. Sin ella valen lo mismo,
    y no se aplica a los que vencen (``vence`` del payload) hasta el día ``vencen_hasta``.
    """
    ahora = now_utc_iso()
    with connect() as c:
        # Antes de caducar viejos, reabrimos cualquier evento cuyo worker murió
        # a mitad de entrega con un lease ya vencido (v195). Lo reabierto pasa
        # por la misma antigüedad máxima: si ya la supera
        # (``EVENT_DISPATCH_MAX_AGE_HOURS``) y su tipo no está en ``salvo``, la
        # sentencia siguiente lo cierra otra vez sin entregarlo.
        _reabrir_caducados(c, ahora)
        cur = c.execute(
            "UPDATE domain_events e SET dispatched_at = %s "
            "WHERE dispatched_at IS NULL AND created_at < %s "
            "AND NOT (event_type = ANY(%s)) "
            "AND (created_at < %s OR EXISTS ("
            "  SELECT 1 FROM domain_event_dispatches d WHERE d.event_id = e.id) "
            # Con `CASE`: un payload ilegible tampoco puede hacer fallar la sentencia.
            "  OR CASE WHEN pg_input_is_valid(payload_json, 'jsonb') "
            "     THEN payload_json::jsonb ->> 'vence' <= %s END) "
            "RETURNING event_type",
            (
                ahora,
                creados_antes_de,
                list(salvo),
                sin_intento_antes_de or creados_antes_de,
                vencen_hasta,
            ),
        )
        return dict(Counter(str(fila[0]) for fila in cur.fetchall()))


def count_pending_events() -> int:
    """Cuántos eventos esperan despacho. Alimenta ``domain_events_pending``."""
    with connect_read() as c:
        row = c.execute("SELECT COUNT(*) FROM domain_events WHERE dispatched_at IS NULL").fetchone()
    return int(row[0]) if row else 0


def correos_sin_repartir(antes_de: str) -> ColaDeCorreo:
    """Eventos cuyo canal de correo sigue sin completarse; atrasados, los de antes de ``antes_de``.

    Se cuentan los eventos y no las filas abiertas de ``domain_event_dispatches``: una
    entrega que falla borra la suya (:func:`release_channel`) y no se vería.
    ``afectados`` son organizaciones: a qué personas va se decide al repartir.
    """
    tipos = [tipo for tipo, spec in CATALOGO.items() if "digest" in spec.canales]
    with connect_read() as c:
        fila = c.execute(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE e.created_at < %s), "
            "  COUNT(DISTINCT e.organization_id), MIN(e.created_at) "
            "FROM domain_events e "
            "WHERE e.dispatched_at IS NULL AND e.event_type = ANY(%s) "
            "AND NOT EXISTS (SELECT 1 FROM domain_event_dispatches d WHERE d.event_id = e.id "
            "  AND d.canal = 'digest' AND d.completed_at IS NOT NULL)",
            (antes_de, tipos),
        ).fetchone()
    return ColaDeCorreo(*fila)


def _pendientes_muestreados() -> int:
    """Conteo de la cola con TTL, para no pegarle a la BD en cada scrape."""
    global _pendientes_cache

    ahora = time.monotonic()
    sellado, valor = _pendientes_cache
    if ahora - sellado < _TTL_MUESTREO_PENDIENTES_S:
        return valor
    medido = count_pending_events()
    _pendientes_cache = (ahora, medido)
    return medido


def registrar_metrica_pendientes() -> None:
    """Publica ``domain_events_pending`` en el registro por defecto. Idempotente.

    Es un colector y no una gauge que alguien tenga que refrescar: la cola la
    llena la API y la vacía el scheduler, así que no hay un punto del proceso
    web donde «actualizar el número» tenga sentido. Se muestrea al servir
    ``/metrics``, con el TTL de :data:`_TTL_MUESTREO_PENDIENTES_S`.

    Best-effort de principio a fin: sin ``prometheus_client``, o si el registro
    ya lo tiene, no hace nada. La instrumentación nunca puede impedir que el
    proceso arranque.
    """
    global _metrica_pendientes_registrada

    if _metrica_pendientes_registrada:
        return
    try:
        from prometheus_client import REGISTRY
        from prometheus_client.core import GaugeMetricFamily
        from prometheus_client.registry import Collector
    except Exception:  # pragma: no cover - entorno sin prometheus_client
        log.debug("domain_events_pending_sin_prometheus")
        return

    class _ColectorPendientes(Collector):
        def collect(self) -> Any:
            gauge = GaugeMetricFamily(
                "domain_events_pending",
                "Eventos de dominio pendientes de despacho (outbox)",
            )
            try:
                gauge.add_metric([], float(_pendientes_muestreados()))
            except Exception:
                # Un /metrics que devuelve 500 deja ciego al scrape entero.
                log.debug("domain_events_pending_no_disponible", exc_info=True)
                return
            yield gauge

    try:
        REGISTRY.register(_ColectorPendientes())
    except Exception:  # pragma: no cover - doble registro en recargas
        log.debug("domain_events_pending_ya_registrado", exc_info=True)
    _metrica_pendientes_registrada = True


def seguidores_de_licitaciones(
    ids_externos: Collection[str], *, con_fallidas: bool = False
) -> dict[str, list[Seguidor]]:
    """Quién sigue cada expediente: favoritos y oportunidades abiertas.

    Los productores trabajan por lotes, así que se pregunta por todos sus
    expedientes en una consulta. Un expediente que no sigue nadie no aparece en
    el resultado.

    Por expediente, filas ``{organization_id, user_id, privado}``, una por persona
    y organización: el ``GROUP BY`` junta al que sigue el expediente como favorito
    y como responsable de la oportunidad. El favorito legado sin ``user_id`` se
    resuelve aquí por la clave que ``clave_legada_de_usuario`` da al correo
    actual de cada usuario (v181), como ``usuarios_con_favoritos``; el
    ``COALESCE`` solo evalúa la subconsulta en esas filas. El favorito de quien
    ya no está en la organización (o cuya clave no es de nadie) no sale: ni hay a
    quién avisar ni es del equipo, que lo recibiría por su webhook. La
    oportunidad sí es del equipo, siga o no su responsable.

    Vive en este módulo —y no en un repositorio de watchlist— porque sus
    consumidores son los productores del outbox (``services/contract_events``
    y ``services/avisos_outbox``): es «a quién va este evento», la
    pregunta que el despachador contesta con ``payload["seguidores"]``. El SQL
    está en ``db/`` como manda ADR-022.

    Una oportunidad **terminal** (ganada, perdida o retirada) no cuenta: su
    expediente ya no se sigue, y avisar de que cambió el plazo de algo que se
    perdió hace un mes es ruido. ``con_fallidas`` cuenta además las que se
    cerraron porque quedó desierto o lo anularon: a esas sí les importa que
    vuelva a salir.
    """
    ids = list(dict.fromkeys(ids_externos))
    if not ids:
        return {}
    with connect_read() as c:
        filas = c.execute(
            "WITH abiertas AS ("
            "  SELECT p.licitacion_id, p.organization_id, p.responsible_user_id FROM pursuits p "
            "   WHERE p.licitacion_id = ANY(%s) "
            "     AND (p.status NOT IN ('won', 'lost', 'withdrawn') "
            "          OR (%s AND p.outcome_reason_code = 'desierto_o_anulado'))) "
            "SELECT s.id_externo, s.organization_id, s.user_id, bool_and(s.privado) FROM ("
            "SELECT f.id_externo, f.organization_id, f.user_id, "
            "       f.visibility <> 'organization' AND NOT EXISTS ("
            "           SELECT 1 FROM abiertas a WHERE a.licitacion_id = f.id_externo "
            "              AND a.organization_id = f.organization_id) AS privado "
            "  FROM (SELECT w.id_externo, w.organization_id, w.visibility, COALESCE(w.user_id, ("
            "            SELECT u.id FROM users u "
            "             WHERE clave_legada_de_usuario(u.id) = w.user_key LIMIT 1)) AS user_id "
            "          FROM watchlist_items w WHERE w.id_externo = ANY(%s)) f "
            " WHERE EXISTS ("
            "       SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id "
            "        WHERE m.organization_id = f.organization_id AND m.user_id = f.user_id "
            "          AND m.status = 'active' AND u.deactivated_at IS NULL) "
            "UNION ALL "
            "SELECT a.licitacion_id, a.organization_id, a.responsible_user_id, FALSE "
            "  FROM abiertas a WHERE a.responsible_user_id IS NOT NULL"
            ") s GROUP BY s.id_externo, s.organization_id, s.user_id",
            (ids, con_fallidas, ids),
        ).fetchall()
    seguidores: dict[str, list[Seguidor]] = {}
    for id_externo, organization_id, user_id, privado in filas:
        seguidores.setdefault(str(id_externo), []).append(
            {"organization_id": organization_id, "user_id": user_id, "privado": privado}
        )
    return seguidores


def append_cache_invalidation_event() -> int:
    """Persiste una señal global de invalidación visible entre procesos.

    El scraper de GitHub Actions y el API de Render no comparten filesystem,
    pero sí la base Postgres. El event log append-only ya existente permite
    transportar la señal sin añadir schema ni infraestructura nueva.
    """
    return append_event(
        _CACHE_INVALIDATION_EVENT,
        _CACHE_INVALIDATION_AGGREGATE_ID,
        _CACHE_INVALIDATION_AGGREGATE_TYPE,
        {},
    )


def get_latest_cache_invalidation_timestamp() -> float:
    """Devuelve el instante de la última invalidación global, o ``0.0``."""
    with connect_read() as c:
        row = c.execute(
            "SELECT created_at FROM domain_events "
            "WHERE event_type = %s AND aggregate_type = %s AND aggregate_id = %s "
            "ORDER BY id DESC LIMIT 1",
            (
                _CACHE_INVALIDATION_EVENT,
                _CACHE_INVALIDATION_AGGREGATE_TYPE,
                _CACHE_INVALIDATION_AGGREGATE_ID,
            ),
        ).fetchone()
    if row is None or row[0] is None:
        return 0.0
    parsed = instante_utc(row[0])
    if parsed is None:
        log.warning("cache_invalidation_timestamp_invalid", value=str(row[0]))
        return 0.0
    return parsed.timestamp()
