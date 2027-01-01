"""Repository para webhooks: CRUD de suscripciones, entregas, reintentos e idempotencia.

La entrega saliente firmada (``entregar_firmado``, ``reenviar``) vive en
``db/webhooks.py`` (ADR-022, «Entidades con las dos caras»).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, TypedDict, cast

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from observability.logging import get_logger
from shared.crypto import (
    DERIVED_SECRET_SENTINEL,
    derive_webhook_secret,
    is_derived_secret,
    nuevo_material_de_secreto,
    resolve_derived_secret,
    sentinel_rotado,
)
from shared.dates import instante_utc

log = get_logger(__name__)


def _split_event_types(raw: object) -> list[str]:
    """``event_types`` se guarda como TEXT (CSV) en la tabla; los consumidores
    de la API esperan una lista (contrato de ``WebhookCreateResponse``/UI)."""
    if not raw:
        return []
    return [e for e in str(raw).split(",") if e]


def _get_webhook_master_key() -> str:
    """Obtiene la clave maestra para derivar secretos de webhook."""
    from config.settings import settings

    key = settings.WEBHOOK_SIGNING_KEY.get_secret_value()
    if not key:
        key = settings.SIGNING_KEY.get_secret_value()
    return key


#: Columnas que proyectan lista y detalle. Una sola constante porque la
#: divergencia entre las dos ya produjo un contrato tipado y otro opaco para la
#: misma fila (ver el docstring de ``list_all``).
_COLUMNAS = (
    "id, name, url, event_types, active, created_at, "
    "last_triggered_at, last_status, failure_count, "
    "organization_id, created_by, formato"
)


class _WebhookEnDisco(TypedDict):
    """Fila de ``_COLUMNAS`` tal como sale de la tabla (``event_types`` en CSV)."""

    id: int
    name: str
    url: str
    event_types: str
    active: int
    created_at: str
    last_triggered_at: str | None
    last_status: int | None
    failure_count: int
    organization_id: int | None
    created_by: int | None
    formato: str


class Webhook(TypedDict):
    """Fila de ``_COLUMNAS`` con ``event_types`` ya troceado en lista."""

    id: int
    name: str
    url: str
    event_types: list[str]
    active: int
    created_at: str
    last_triggered_at: str | None
    last_status: int | None
    failure_count: int
    organization_id: int | None
    created_by: int | None
    formato: str


class _WebhookDeInstanciaEnDisco(_WebhookEnDisco):
    organization_name: str | None


class WebhookDeInstancia(Webhook):
    """Webhook con el nombre de su organización, para la vista global de ``/ops``."""

    organization_name: str | None


class _SuscriptorEnDisco(TypedDict):
    id: int
    url: str
    secret: str
    event_types: str
    formato: str
    organization_id: int | None


class Suscriptor(TypedDict):
    """Webhook activo candidato a un evento; ``secret`` es el valor guardado."""

    id: int
    url: str
    secret: str
    event_types: list[str]
    formato: str
    organization_id: int | None


class Entrega(TypedDict):
    """Fila de ``webhook_deliveries`` para el historial de un webhook."""

    id: int
    webhook_id: int
    event_type: str
    status_code: int
    success: int
    payload_size: int
    created_at: str
    #: NULL en las filas anteriores a v119.
    estado: str | None


class EntregaPendiente(TypedDict):
    """Entrega con ``proximo_intento`` vencido, tal como la lee el reintento."""

    id: int
    webhook_id: int
    event_type: str
    #: NULL solo en filas anteriores a v119 o en los ``ping``, que nunca quedan
    #: ``pending``; :func:`encolar_reintento` exige que no lo sea.
    payload_json: str | None
    delivery_uid: str | None
    intentos: int | None
    created_at: str


def _webhook(fila: _WebhookEnDisco) -> Webhook:
    return Webhook(
        id=fila["id"],
        name=fila["name"],
        url=fila["url"],
        event_types=_split_event_types(fila["event_types"]),
        active=fila["active"],
        created_at=fila["created_at"],
        last_triggered_at=fila["last_triggered_at"],
        last_status=fila["last_status"],
        failure_count=fila["failure_count"],
        organization_id=fila["organization_id"],
        created_by=fila["created_by"],
        formato=fila["formato"],
    )


class WebhookRepository:
    def create(
        self,
        *,
        name: str,
        url: str,
        event_types: list[str],
        organization_id: int | None = None,
        created_by: int | None = None,
        formato: str = "json",
    ) -> tuple[int, str]:
        now = now_utc_iso()
        master_key = _get_webhook_master_key()

        with connect() as c:
            # RETURNING y no lastval(): de este id se deriva el secret HMAC del
            # webhook, así que tiene que ser el de ESTA fila sin ambigüedad.
            row = c.execute(
                "INSERT INTO webhooks "
                "(name, url, secret, event_types, active, created_at, "
                " organization_id, created_by, formato) "
                "VALUES (%s, %s, %s, %s, 1, %s, %s, %s, %s) RETURNING id",
                (
                    name,
                    url,
                    DERIVED_SECRET_SENTINEL,
                    ",".join(event_types),
                    now,
                    organization_id,
                    created_by,
                    formato,
                ),
            ).fetchone()
            webhook_id = int(row[0]) if row else 0

        if master_key:
            secret = derive_webhook_secret(master_key, webhook_id)
        else:
            import secrets as _secrets

            secret = _secrets.token_urlsafe(32)
            with connect() as c:
                c.execute(
                    "UPDATE webhooks SET secret = %s WHERE id = %s",
                    (secret, webhook_id),
                )

        return webhook_id, secret

    def list_all(self) -> list[WebhookDeInstancia]:
        """Todos los webhooks de la instancia. Solo lo usa la vista global de ``/ops``.

        Para lo que ve un equipo está ``list_for_organization``: desde S4.2 un
        miembro gestiona los webhooks de SU organización, y esta consulta —sin
        predicado de ámbito— enseñaría también los de las demás.
        """
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {_COLUMNAS}, "
                "(SELECT o.name FROM organizations o WHERE o.id = webhooks.organization_id) "
                "AS organization_name FROM webhooks ORDER BY id"
            )
            rows = typed_rows(_WebhookDeInstanciaEnDisco, rows_to_dicts(cur))
        return [{**_webhook(row), "organization_name": row["organization_name"]} for row in rows]

    def list_for_organization(self, organization_id: int) -> list[Webhook]:
        """Webhooks de una organización. Nunca los de otra, ni los globales.

        Los globales (``organization_id IS NULL``) son las filas anteriores a
        la revisión ``v108``: no tienen dueño y quedan solo en la vista de
        ``/ops`` a propósito. Incluirlos aquí daría a cualquier miembro de
        cualquier organización acceso a la integración de la instancia.
        """
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {_COLUMNAS} FROM webhooks WHERE organization_id = %s ORDER BY id",
                (organization_id,),
            )
            rows = typed_rows(_WebhookEnDisco, rows_to_dicts(cur))
        return [_webhook(row) for row in rows]

    def get_by_id(self, webhook_id: int, *, organization_id: int | None = None) -> Webhook | None:
        """Detalle de un webhook, opcionalmente acotado a una organización.

        Con ``organization_id`` devuelve ``None`` si la fila es de otra
        organización: el aislamiento se resuelve en el predicado y no
        comparando en el handler, que es donde se olvida.
        """
        sql = f"SELECT {_COLUMNAS} FROM webhooks WHERE id = %s"
        params: list[object] = [webhook_id]
        if organization_id is not None:
            sql += " AND organization_id = %s"
            params.append(organization_id)
        with connect_read() as c:
            rows = typed_rows(_WebhookEnDisco, rows_to_dicts(c.execute(sql, params)))
        return _webhook(rows[0]) if rows else None

    def list_active_subscribers(self, *, organization_id: int | None = None) -> list[Suscriptor]:
        """Webhooks activos candidatos a recibir un evento.

        Devuelve la fila con ``event_types`` ya troceado y el ``secret``
        resuelto; el filtro por tipo lo aplica ``shared.events.suscripcion_cubre``
        (que entiende los comodines de familia) en vez de repetir aquí una
        comparación de cadenas que solo cubriría el tipo exacto.

        ``organization_id`` acota a los de esa organización **más** los
        globales sin dueño: un evento de la organización 7 sale por sus
        webhooks y por la integración de instancia, nunca por los de la 8.

        **Sin ``organization_id`` solo salen los globales.** Un evento sin
        dueño (la cola de solicitudes de acceso del operador) no es de ninguna
        organización, así que no puede salir por el webhook de ninguna: hasta
        2026-11 este caso omitía el filtro y devolvía los webhooks de todos los
        tenants.
        """
        sql = (
            "SELECT id, url, secret, event_types, formato, organization_id "
            "FROM webhooks WHERE active = 1"
        )
        params: list[object] = []
        if organization_id is not None:
            sql += " AND (organization_id = %s OR organization_id IS NULL)"
            params.append(organization_id)
        else:
            sql += " AND organization_id IS NULL"
        with connect_read() as c:
            rows = typed_rows(_SuscriptorEnDisco, rows_to_dicts(c.execute(sql, params)))
        return [
            Suscriptor(
                id=row["id"],
                url=row["url"],
                secret=row["secret"],
                event_types=_split_event_types(row["event_types"]),
                formato=row["formato"],
                organization_id=row["organization_id"],
            )
            for row in rows
        ]

    def delete(self, webhook_id: int, *, organization_id: int | None = None) -> bool:
        sql = "DELETE FROM webhooks WHERE id = %s"
        params: list[object] = [webhook_id]
        if organization_id is not None:
            sql += " AND organization_id = %s"
            params.append(organization_id)
        with connect() as c:
            cur = c.execute(sql, params)
            return cast(bool, cur.rowcount > 0)

    def update(
        self,
        webhook_id: int,
        *,
        name: str | None,
        url: str | None,
        event_types: list[str] | None,
        active: bool | None,
        formato: str | None = None,
        organization_id: int | None = None,
        actor_id: int | None = None,
    ) -> bool:
        """Actualiza campos opcionales. Devuelve True si encontró el registro.

        ``organization_id`` acota **a qué fila** se aplica el update, no la
        cambia: un webhook no se muda de organización, se borra y se crea.
        ``actor_id`` pasa a ser su autor si cambia la URL o lo reactiva: al dejar el
        equipo se apagan los webhooks de cuyo destino responde esa persona.
        """
        sets: list[str] = []
        params: list[object] = []
        if actor_id is not None and (url is not None or active):
            # Postgres compara con la fila de antes, y con NULL ninguna de las dos se cumple.
            sets.append(
                "created_by = CASE WHEN url <> %s OR (%s AND active = 0) THEN %s ELSE created_by END"
            )
            params.extend((url, bool(active), actor_id))
        if name is not None:
            sets.append("name = %s")
            params.append(name)
        if url is not None:
            sets.append("url = %s")
            params.append(url)
        if event_types is not None:
            sets.append("event_types = %s")
            params.append(",".join(event_types))
        if active is not None:
            sets.append("active = %s")
            params.append(1 if active else 0)
        if formato is not None:
            sets.append("formato = %s")
            params.append(formato)
        if not sets:
            return True
        params.append(webhook_id)
        sql = "UPDATE webhooks SET " + ", ".join(sets) + " WHERE id = %s"
        if organization_id is not None:
            sql += " AND organization_id = %s"
            params.append(organization_id)
        with connect() as c:
            cur = c.execute(sql, tuple(params))
            return cast(bool, cur.rowcount > 0)

    def get_secret(self, webhook_id: int) -> str | None:
        """Get the effective signing secret for a webhook.

        For derived secrets, re-derives from the master key (``None`` without it).
        For legacy secrets, returns the stored value.
        """
        with connect_read() as c:
            row = c.execute("SELECT secret FROM webhooks WHERE id = %s", (webhook_id,)).fetchone()
        if not row:
            return None
        stored = str(row[0])
        if is_derived_secret(stored):
            master_key = _get_webhook_master_key()
            return resolve_derived_secret(master_key, webhook_id, stored) if master_key else None
        return stored

    def rotate_secret(
        self, webhook_id: int, *, organization_id: int | None = None
    ) -> tuple[str, str] | None:
        """Sustituye el secreto de firma. Devuelve ``(secret, rotated_at)`` o ``None``.

        Con clave maestra se guarda un sentinel **con material nuevo**
        (``derived:v2:<material>``) y el secreto se deriva de él: la columna
        sigue sin contener nada firmable por sí solo, que es la garantía de
        RFC 049. Un webhook anterior a la derivación (secret en claro) sale de
        aquí ya derivado: es la «rotación manual» que aquel RFC dejaba pendiente.
        Sin clave maestra (dev) se genera un secreto aleatorio y se guarda tal
        cual, igual que hace ``create``.

        El secreto anterior deja de valer en el mismo ``UPDATE``: no hay
        periodo de gracia, y el llamante tiene que entregar el nuevo al receptor
        antes de la siguiente entrega. ``organization_id`` acota **qué fila**
        se rota, como en ``update`` y ``delete``; ``None`` es «no encontrado» en
        esa organización, no un error.
        """
        master_key = _get_webhook_master_key()
        if master_key:
            material = nuevo_material_de_secreto()
            stored = sentinel_rotado(material)
            secret = derive_webhook_secret(master_key, webhook_id, material)
        else:
            import secrets as _secrets

            secret = _secrets.token_urlsafe(32)
            stored = secret

        sql = "UPDATE webhooks SET secret = %s WHERE id = %s"
        params: list[object] = [stored, webhook_id]
        if organization_id is not None:
            sql += " AND organization_id = %s"
            params.append(organization_id)
        rotated_at = now_utc_iso()
        with connect() as c:
            cur = c.execute(sql, tuple(params))
            if not cur.rowcount:
                return None
        log.info("webhook_secret_rotated", webhook_id=webhook_id)
        return secret, rotated_at

    def record_delivery(
        self,
        webhook_id: int,
        *,
        status_code: int,
        success: bool,
        event_type: str,
        payload_size: int,
    ) -> None:
        """Registra una entrega en webhook_deliveries y actualiza stats."""
        now = now_utc_iso()
        with connect() as c:
            try:
                c.execute(
                    "INSERT INTO webhook_deliveries "
                    "(webhook_id, event_type, status_code, success, payload_size, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (webhook_id, event_type, status_code, 1 if success else 0, payload_size, now),
                )
            except Exception:
                log.debug("webhook_delivery_insert_failed", webhook_id=webhook_id, exc_info=True)
            if success:
                c.execute(
                    "UPDATE webhooks SET last_triggered_at = %s, last_status = %s, failure_count = 0 WHERE id = %s",
                    (now, status_code, webhook_id),
                )
            else:
                c.execute(
                    "UPDATE webhooks SET last_triggered_at = %s, last_status = %s, "
                    "failure_count = failure_count + 1, "
                    "active = CASE WHEN failure_count + 1 >= 10 THEN 0 ELSE active END "
                    "WHERE id = %s",
                    (now, status_code, webhook_id),
                )

    def list_deliveries(self, webhook_id: int, limit: int = 50) -> list[Entrega]:
        with connect_read() as c:
            try:
                cur = c.execute(
                    "SELECT id, webhook_id, event_type, status_code, success, payload_size, created_at, "
                    "       estado "
                    "FROM webhook_deliveries WHERE webhook_id = %s ORDER BY created_at DESC LIMIT %s",
                    (webhook_id, limit),
                )
                return typed_rows(Entrega, rows_to_dicts(cur))
            except Exception:
                log.warning("webhook_deliveries_list_failed", exc_info=True)
                return []

    @staticmethod
    def _idempotency_is_expired(created_at: object, max_age_seconds: int) -> bool:
        """Return whether an idempotency reservation is no longer usable."""
        if max_age_seconds <= 0 or not isinstance(created_at, str):
            return True
        created = instante_utc(created_at)
        if created is None:
            return True
        return (datetime.now(UTC) - created).total_seconds() > max_age_seconds

    def idempotency_reserve(
        self,
        key: str,
        endpoint: str,
        request_fingerprint: str,
        reservation_token: str,
        max_age_seconds: int,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically claim a scoped idempotency key.

        A pending reservation deliberately makes concurrent retries fail closed
        instead of creating a second webhook. The caller finalizes it only
        after the webhook has been created successfully.
        """
        import json

        pending = {
            "_pending": True,
            "_request_fingerprint": request_fingerprint,
            "_reservation_token": reservation_token,
        }
        with connect() as c:
            row = c.execute(
                "SELECT response_json, created_at FROM idempotency_keys WHERE idem_key = %s AND endpoint = %s",
                (key, endpoint),
            ).fetchone()
            if row is not None and self._idempotency_is_expired(row[1], max_age_seconds):
                c.execute(
                    "DELETE FROM idempotency_keys WHERE idem_key = %s AND endpoint = %s",
                    (key, endpoint),
                )
                row = None
            if row is None:
                inserted = c.execute(
                    "INSERT INTO idempotency_keys (idem_key, endpoint, response_json, created_at) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT(idem_key, endpoint) DO NOTHING",
                    (key, endpoint, json.dumps(pending, ensure_ascii=False), now_utc_iso()),
                )
                if inserted.rowcount > 0:
                    return True, pending
                # Otro proceso ganó la carrera entre nuestro SELECT e INSERT.
                # Releer la fila evita un 500 por violación de unicidad y deja
                # la petición concurrente en estado pendiente (fail closed).
                row = c.execute(
                    "SELECT response_json, created_at FROM idempotency_keys "
                    "WHERE idem_key = %s AND endpoint = %s",
                    (key, endpoint),
                ).fetchone()
                if row is None:
                    return False, {}
                try:
                    inserted_value = cast(dict[str, Any], json.loads(row[0]))
                except Exception:
                    log.warning("idempotency_inserted_value_unreadable", exc_info=True)
                    inserted_value = {}
                # Algunos adaptadores no informan rowcount de INSERT de forma
                # uniforme. El token aleatorio identifica inequívocamente
                # nuestra propia reserva también en ese caso.
                if inserted_value.get("_reservation_token") == reservation_token:
                    return True, pending
        try:
            return False, cast(dict[str, Any], json.loads(row[0]))
        except Exception:
            # A malformed legacy cache entry is not trusted and never returned.
            log.warning("idempotency_reserve_failed", exc_info=True)
            return False, {}

    def idempotency_finalize(
        self,
        key: str,
        endpoint: str,
        reservation_token: str,
        response: dict[str, Any],
    ) -> bool:
        """Replace our pending reservation with a secret-free response."""
        import json

        with connect() as c:
            row = c.execute(
                "SELECT response_json FROM idempotency_keys WHERE idem_key = %s AND endpoint = %s",
                (key, endpoint),
            ).fetchone()
            if row is None:
                return False
            try:
                pending = cast(dict[str, Any], json.loads(row[0]))
            except Exception:
                log.warning("idempotency_finalize_failed", exc_info=True)
                return False
            if pending.get("_reservation_token") != reservation_token:
                return False
            c.execute(
                "UPDATE idempotency_keys SET response_json = %s WHERE idem_key = %s AND endpoint = %s",
                (json.dumps(response, ensure_ascii=False), key, endpoint),
            )
        return True

    def idempotency_release(self, key: str, endpoint: str, reservation_token: str) -> None:
        """Release only our own pending reservation after a failed create."""
        import json

        with connect() as c:
            row = c.execute(
                "SELECT response_json FROM idempotency_keys WHERE idem_key = %s AND endpoint = %s",
                (key, endpoint),
            ).fetchone()
            if row is None:
                return
            try:
                pending = cast(dict[str, Any], json.loads(row[0]))
            except Exception:
                # Sin poder leer la reserva no se puede liberar: la key queda
                # ocupada hasta que expire, bloqueando reintentos legítimos.
                log.warning("idempotency_release_payload_ilegible", exc_info=True)
                return
            if pending.get("_pending") and pending.get("_reservation_token") == reservation_token:
                c.execute(
                    "DELETE FROM idempotency_keys WHERE idem_key = %s AND endpoint = %s",
                    (key, endpoint),
                )


def marcar_para_reintento(
    delivery_id: int, *, estado: str, proximo_intento: str | None, error: str | None
) -> bool:
    """Actualiza el estado de una entrega tras un intento (C2.4).

    Devuelve `False` si la entrega no existe. El `intentos + 1` va aquí y no en
    el llamante para que dos procesos no puedan contar el mismo intento dos
    veces con un `SELECT` de por medio.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE webhook_deliveries "
            "SET estado = %s, proximo_intento = %s, error_detail = %s, "
            "    intentos = COALESCE(intentos, 0) + 1 "
            "WHERE id = %s",
            (estado, proximo_intento, error, delivery_id),
        )
        return bool(getattr(cur, "rowcount", 0))


#: Resultado de :func:`encolar_reintento`. Tres y no un booleano porque la ruta
#: responde distinto a cada uno: 202, 404 y 409.
ResultadoReintento = Literal["encolada", "no_existe", "no_reenviable"]


def encolar_reintento(delivery_id: int, *, webhook_id: int, ahora: str) -> ResultadoReintento:
    """Pone una entrega en cola para reenviarla **ya** (C2.4, re-entrega manual).

    Es lo que hace `POST /webhooks/{id}/deliveries/{delivery_id}/redeliver`: no
    reenvía en la request —eso bloquearía al operador mientras se abre una
    conexión HTTP a un endpoint que puede estar caído— sino que la marca
    `pending` con `proximo_intento` en el pasado, y el job la recoge.

    **La entrega tiene que ser de `webhook_id`.** Hasta 2026-10 se filtraba
    solo por `id`, y la ruta comprobaba el webhook pero no el par: con el id de
    una entrega ajena y un webhook propio se reencolaba la entrega de otra
    organización. El llamante comprueba que el webhook es de su organización;
    aquí se cierra que la entrega sea de ese webhook.

    **No reinicia `intentos`.** Reiniciarlo convertiría el botón de re-entrega
    en una forma de reintentar indefinidamente un endpoint muerto, que es justo
    lo que el tope de `MAX_INTENTOS` evita.

    `no_reenviable` cubre lo ya entregado y las entregas sin cuerpo guardado
    (los `ping`, que escribe `WebhookRepository.record_delivery`): reenviar un
    cuerpo reconstruido no sería la misma entrega que el receptor rechazó.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE webhook_deliveries SET estado = 'pending', proximo_intento = %s "
            "WHERE id = %s AND webhook_id = %s AND estado <> 'delivered' "
            "  AND payload_json IS NOT NULL",
            (ahora, delivery_id, webhook_id),
        )
        if getattr(cur, "rowcount", 0):
            return "encolada"
        existe = c.execute(
            "SELECT 1 FROM webhook_deliveries WHERE id = %s AND webhook_id = %s",
            (delivery_id, webhook_id),
        ).fetchone()
        return "no_reenviable" if existe is not None else "no_existe"


def pendientes_de_reintento(*, ahora: str, limit: int = 100) -> list[EntregaPendiente]:
    """Entregas cuyo `proximo_intento` ya venció, por turnos de organización.

    Las lee el job de reintento, y el receptor caído de una no agota su lote.

    ``created_at`` viaja en la fila porque es el sello de la entrega original:
    el reintento lo pone en ``X-Webhook-Timestamp`` en vez de regenerarlo, y
    con él la firma v2 sigue siendo la misma que vio el receptor la primera vez.
    """
    with connect_read() as c:
        return typed_rows(
            EntregaPendiente,
            rows_to_dicts(
                c.execute(
                    "SELECT d.id, d.webhook_id, d.event_type, d.payload_json, d.delivery_uid, "
                    "       d.intentos, d.created_at "
                    "FROM webhook_deliveries d LEFT JOIN webhooks w ON w.id = d.webhook_id "
                    "WHERE d.estado = 'pending' AND d.proximo_intento IS NOT NULL "
                    "  AND d.proximo_intento <= %s "
                    "ORDER BY row_number() OVER ("
                    "  PARTITION BY w.organization_id ORDER BY d.proximo_intento, d.id"
                    "), d.proximo_intento, d.id LIMIT %s",
                    (ahora, limit),
                )
            ),
        )


def crear_entrega(
    *,
    webhook_id: int,
    event_type: str,
    payload_json: str,
    delivery_uid: str,
    estado: str,
    status_code: int,
    success: bool,
    proximo_intento: str | None,
    error: str | None,
    created_at: str | None = None,
) -> int | None:
    """Registra el **primer** intento de una entrega y devuelve su id (C2.4).

    Separada de `WebhookRepository.record_delivery` porque son dos cosas
    distintas: aquella escribe el histórico de una entrega que ya terminó
    (`ping`), y esta abre una entrega que puede tener vida por delante. Guarda
    el cuerpo (`payload_json`) porque sin él un reintento tendría que
    reconstruirlo, y un cuerpo reconstruido no es el mismo cuerpo: la firma que
    el receptor validó dejaría de cuadrar.

    ``created_at`` lo pasa el despachador con el **mismo instante** que puso en
    el cuerpo y en ``X-Webhook-Timestamp``: así la fila guarda el sello que se
    firmó y el reintento lo reutiliza tal cual. Sin él se toma el instante del
    INSERT, que es lo que hacía antes.

    Devuelve `None` si el INSERT falla (tabla sin migrar, por ejemplo): la
    entrega ya salió, y no poder anotarla no puede tumbar el disparo del evento.
    """
    with connect() as c:
        try:
            cur = c.execute(
                "INSERT INTO webhook_deliveries "
                "(webhook_id, event_type, status_code, success, payload_size, created_at, "
                " payload_json, delivery_uid, estado, proximo_intento, error_detail, intentos) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1) "
                "RETURNING id",
                (
                    webhook_id,
                    event_type,
                    status_code,
                    1 if success else 0,
                    len(payload_json.encode("utf-8")),
                    created_at or now_utc_iso(),
                    payload_json,
                    delivery_uid,
                    estado,
                    proximo_intento,
                    error,
                ),
            )
            fila = cur.fetchone()
            return int(fila[0]) if fila else None
        except Exception:
            log.warning("webhook_delivery_insert_failed", webhook_id=webhook_id, exc_info=True)
            return None


def marcar_webhook_tras_intento(webhook_id: int, *, status_code: int, exito: bool) -> None:
    """Actualiza `webhooks` tras un intento, **sin** desactivar por un fallo suelto.

    El comportamiento anterior sumaba `failure_count` en cada fallo y
    desactivaba al décimo. Con reintentos eso cuenta el mismo evento hasta seis
    veces: un receptor caído media hora desactivaba el webhook aunque el
    reintento fuese a entregarlo. La desactivación la decide
    `db.webhooks._aplicar_decision`, que sabe si quedan intentos.
    """
    ahora = now_utc_iso()
    with connect() as c:
        if exito:
            c.execute(
                "UPDATE webhooks SET last_triggered_at = %s, last_status = %s, "
                "failure_count = 0 WHERE id = %s",
                (ahora, status_code, webhook_id),
            )
        else:
            c.execute(
                "UPDATE webhooks SET last_triggered_at = %s, last_status = %s WHERE id = %s",
                (ahora, status_code, webhook_id),
            )
