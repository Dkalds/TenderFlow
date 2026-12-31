"""Registro de auditoría para acciones de usuario.

Las acciones se persisten en ``audit_log`` y permiten trazabilidad de
quién hizo qué sin almacenar PII directa (se usa ``user_key`` opaco y
``session_hash`` truncado).

Acciones estándar:
    ``login``              — autenticación exitosa
    ``login_failed``       — intento fallido de autenticación
    ``logout``             — cierre de sesión explícito
    ``watchlist_add``      — entrada añadida a la watchlist
    ``watchlist_delete``   — entrada eliminada de la watchlist
    ``export_excel``       — exportación a Excel
    ``export_pdf``         — exportación a PDF
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from db.database import connect, now_utc_iso
from observability.logging import get_logger
from shared.audit_events import AUDIT_CHAIN_ACKNOWLEDGED, es_evento_conocido

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: Lo que acepta ``detail``: texto, o un dict que se guarda en JSON.
_Detalle = str | dict[str, Any]

log = get_logger(__name__)


@dataclass(frozen=True)
class Cadena:
    """Una cadena de hashes: su tabla, sus filas de ``audit_chain_state`` y su candado.

    Son independientes: escribir en una no espera al candado de la otra, y una
    rotura en una no impide escribir en la otra. ``tabla`` se interpola en el SQL,
    así que solo existen las dos constantes de abajo.
    """

    tabla: str

    @property
    def purga(self) -> str:
        """Fila de ``audit_chain_state`` que ancla el extremo antiguo tras una purga.

        Guarda el ``this_hash`` de la última fila borrada y cuántas filas se han
        purgado en total.
        """
        return f"{self.tabla}.purge"

    @property
    def reconocida(self) -> str:
        """Fila de ``audit_chain_state`` con la última rotura reconocida.

        ``entry_count`` es el id de la fila hasta la que se investigó y
        ``head_hash`` su ``this_hash``. La verificación sigue desde ahí
        (:func:`reconocer_rotura`).
        """
        return f"{self.tabla}.reconocida"

    def firmar(self, valor: str) -> str:
        """HMAC de ``valor``, atado a esta cadena.

        La general firma sin prefijo, como desde el principio: sus filas y sus
        anclas siguen verificando. En cualquier otra, el nombre va en lo firmado,
        y una fila o una cabecera copiada de otra cadena no vale en esta.
        """
        return _audit_hmac(valor if self is CADENA_GENERAL else f"{self.tabla}|{valor}")


#: Las acciones de personas y procesos de la plataforma.
CADENA_GENERAL = Cadena("audit_log")
#: Las llamadas al MCP y su OAuth (v232). Eran el 85 % de las filas de la general:
#: cada consulta de un asistente esperaba el mismo candado que un login.
CADENA_MCP = Cadena("mcp_audit_log")
CADENAS: Final = (CADENA_GENERAL, CADENA_MCP)

#: Cuánto espera un escritor al candado que serializa la cadena antes de rendirse.
#: Sin techo, cada espera retiene un hilo y una conexión de escritura hasta el
#: ``statement_timeout`` (30 s), y unos pocos eventos concurrentes agotaban el
#: pool para todo lo demás. Al rendirse se pierde un evento de auditoría (que
#: ``log_action`` ya trata como best-effort y deja en el log), no la API.
_AUDIT_LOCK_TIMEOUT_MS = 2000

#: ``hash_version`` de las filas firmadas con ``AUDIT_HMAC_KEY``. Las anteriores a la
#: clave llevan SHA-256 a secas, y solo valen al principio de la cadena.
_VERSION_FIRMADA = "hmac-sha256-v1"

#: Filas por lote al verificar la cadena (paginación por clave dentro de un snapshot).
_VERIFY_BATCH = 2000


def puede_firmar() -> bool:
    """¿Tiene este proceso la clave de la cadena? La API sí; Actions, a propósito, no."""
    from config import settings

    return bool(settings.AUDIT_HMAC_KEY.get_secret_value()) or settings.ENV == "dev"


def _audit_hmac(value: str) -> str:
    """Firma la cadena con una clave fuera de la base de datos."""
    from config import settings

    key = settings.AUDIT_HMAC_KEY.get_secret_value()
    if not key and settings.ENV == "dev":
        key = "development-only-audit-key"
    if not key:
        raise RuntimeError("AUDIT_HMAC_KEY is not configured")
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def _state_hmac(cadena: Cadena, head_hash: str, entry_count: int) -> str:
    """Sign the independently persisted chain head and cardinality."""
    return cadena.firmar(f"audit-chain-state-v1:{head_hash}:{entry_count}")


def _serialize_audit_chain_write(connection: _PgConnAdapter, cadena: Cadena) -> None:
    """Serialize appends so concurrent writers cannot fork a chain.

    ``lock_timeout`` y el candado viajan en un solo viaje (protocolo simple, sin
    parámetros) y el ``SET LOCAL`` muere con la transacción.
    """
    connection.execute(
        f"SET LOCAL lock_timeout = {int(_AUDIT_LOCK_TIMEOUT_MS)}; "
        f"SELECT pg_advisory_xact_lock(hashtext('tenderflow.{cadena.tabla}.chain.v1'))"
    )


def _purge_hmac(cadena: Cadena, anchor_hash: str, purged_count: int) -> str:
    """Firma el ancla de purga (dominio propio, distinto del de la cabecera)."""
    return cadena.firmar(f"audit-chain-purge-v1:{anchor_hash}:{purged_count}")


def _leer_estado(
    connection: _PgConnAdapter, nombre: str, *, for_update: bool = False
) -> tuple[str, int, str] | None:
    """``(head_hash, entry_count, state_hmac)`` de una fila de ``audit_chain_state``, si existe."""
    row = connection.execute(
        "SELECT head_hash, entry_count, state_hmac FROM audit_chain_state WHERE chain_name = %s"
        + (" FOR UPDATE" if for_update else ""),
        (nombre,),
    ).fetchone()
    return None if row is None else (str(row[0]), int(row[1]), str(row[2]))


def _read_purge_anchor(
    connection: _PgConnAdapter, cadena: Cadena, *, for_update: bool = False
) -> tuple[str, int]:
    """``(hash, filas purgadas)`` del ancla de purga; ``("genesis", 0)`` si nunca se purgó.

    Raises:
        RuntimeError: si la firma no coincide (ancla alterada).
    """
    row = _leer_estado(connection, cadena.purga, for_update=for_update)
    if row is None:
        return "genesis", 0
    anchor_hash, purged, signature = row
    if not hmac.compare_digest(signature, _purge_hmac(cadena, anchor_hash, purged)):
        raise RuntimeError("audit purge anchor signature mismatch")
    return anchor_hash, purged


def _reconocida_hmac(cadena: Cadena, fila_hash: str, fila_id: int) -> str:
    """Firma el reconocimiento de una rotura (dominio propio)."""
    return cadena.firmar(f"audit-chain-ack-v1:{fila_hash}:{fila_id}")


def _leer_reconocida(connection: _PgConnAdapter, cadena: Cadena) -> tuple[int, str] | None:
    """``(id, hash)`` de la fila hasta la que se reconoció la última rotura, si la hubo.

    Raises:
        RuntimeError: si la firma no coincide (reconocimiento falsificado).
    """
    row = _leer_estado(connection, cadena.reconocida)
    if row is None:
        return None
    fila_hash, fila_id, firma = row
    if not hmac.compare_digest(firma, _reconocida_hmac(cadena, fila_hash, fila_id)):
        raise RuntimeError("audit acknowledgement signature mismatch")
    return fila_id, fila_hash


def _guardar_estado(
    connection: _PgConnAdapter, nombre: str, hash_: str, numero: int, firma: str
) -> None:
    """Escribe una fila firmada de ``audit_chain_state``, exista o no."""
    connection.execute(
        "INSERT INTO audit_chain_state (chain_name, head_hash, entry_count, state_hmac, "
        "updated_at) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (chain_name) DO UPDATE SET "
        "head_hash = EXCLUDED.head_hash, entry_count = EXCLUDED.entry_count, "
        "state_hmac = EXCLUDED.state_hmac, updated_at = EXCLUDED.updated_at",
        (nombre, hash_, numero, firma, now_utc_iso()),
    )


def _sin_estrenar(connection: _PgConnAdapter, cadena: Cadena) -> bool:
    """¿Nunca se ha escrito en ``cadena``? Solo entonces puede faltar su cabecera firmada."""
    row = connection.execute(
        f"SELECT NOT EXISTS (SELECT 1 FROM {cadena.tabla}) AND NOT EXISTS "
        "(SELECT 1 FROM audit_chain_state WHERE chain_name IN (%s, %s))",
        (cadena.purga, cadena.reconocida),
    ).fetchone()
    return bool(row and row[0])


def _assert_or_bootstrap_chain_state(connection: _PgConnAdapter, cadena: Cadena) -> tuple[str, int]:
    """Return a verified ``(head_hash, count)`` tuple.

    Sin cabecera firmada solo se empieza de cero si la cadena está por estrenar; si
    no, es una rotura, y de ahí se sale con :func:`reconocer_rotura`.

    Camino caliente (estado ya presente): **no** recuenta ``audit_log``. La
    cardinalidad vive firmada con HMAC en ``audit_chain_state.entry_count``, así
    que se confía en ella tras verificar la firma; el ancla de integridad del
    append es que el ``head_hash`` firmado coincida con el ``this_hash`` de la
    cola (``ORDER BY id DESC LIMIT 1``, índice por PK → O(log n)). El
    ``COUNT(*)`` que se hacía por evento era un seq-scan O(n) de una tabla
    append-only que crece sin límite, ejecutado además bajo el advisory lock
    global que serializa toda la auditoría: cada login/export lo pagaba, y el
    día que cruzara ``statement_timeout`` la auditoría entera empezaría a
    cancelarse. La verificación completa de la cadena (recorrido total) sigue
    disponible en :func:`verify_hash_chain`.
    """
    state_row = _leer_estado(connection, cadena.tabla)
    if state_row is None:
        if not _sin_estrenar(connection, cadena):
            raise RuntimeError(f"audit chain signed header is missing for {cadena.tabla}")
        return "genesis", 0

    tail_row = connection.execute(
        f"SELECT this_hash FROM {cadena.tabla} ORDER BY id DESC LIMIT 1"
    ).fetchone()
    current_head = str(tail_row[0]) if tail_row and tail_row[0] else "genesis"

    stored_head, stored_count, stored_signature = state_row
    if not hmac.compare_digest(stored_signature, _state_hmac(cadena, stored_head, stored_count)):
        raise RuntimeError("audit chain state signature mismatch")
    if stored_head != current_head:
        raise RuntimeError(f"audit chain head/state does not match {cadena.tabla}")
    return stored_head, stored_count


def _eslabon(
    prev_hash: str, user_key: str, session_hash: str, action: str, detail: str, created_at: str
) -> str:
    """Lo que firma cada fila: el hash de la anterior y su propio contenido en JSON."""
    fila = {
        "user_key": user_key,
        "session_hash": session_hash,
        "action": action,
        "detail": detail,
        "created_at": created_at,
    }
    return prev_hash + json.dumps(fila, ensure_ascii=False, sort_keys=True)


def _escribir(
    c: _PgConnAdapter,
    user_key: str,
    session_hash: str,
    action: str,
    detail: str,
    user_id: int | None,
    cadena: Cadena = CADENA_GENERAL,
) -> None:
    """Añade la fila a la tabla de ``cadena`` (y la avanza) en la conexión ``c``.

    Lanza si no puede: quien la llama decide si eso tumba la operación
    (:func:`registrar_evento`) o solo se registra (:func:`log_action`).
    """
    now = now_utc_iso()
    _serialize_audit_chain_write(c, cadena)
    prev_hash, entry_count = _assert_or_bootstrap_chain_state(c, cadena)
    this_hash = cadena.firmar(_eslabon(prev_hash, user_key, session_hash, action, detail, now))
    c.execute(
        f"INSERT INTO {cadena.tabla} "
        "(user_key, session_hash, action, detail, created_at, prev_hash, "
        " this_hash, hash_version, user_id) "
        f"VALUES (%s, %s, %s, %s, %s, %s, %s, '{_VERSION_FIRMADA}', %s)",
        (user_key, session_hash, action, detail, now, prev_hash, this_hash, user_id),
    )
    total = entry_count + 1
    _guardar_estado(c, cadena.tabla, this_hash, total, _state_hmac(cadena, this_hash, total))


def log_action(
    user_key: str,
    session_hash: str,
    action: str,
    detail: str = "",
    *,
    user_id: int | None = None,
) -> None:
    """Persiste una acción de usuario en ``audit_log``. No lanza excepciones.

    Calcula un hash chain (SHA-256 del prev_hash + contenido de la fila)
    para permitir verificación de integridad post-hoc.

    Args:
        user_key: Clave opaca del usuario (hash).
        session_hash: Hash truncado de la sesión de usuario.
        action: Nombre de la acción (ver módulo docstring).
        detail: Información adicional en texto libre (sin PII).
        user_id: Identidad interna del actor (v129, ADR-030 §D: la auditoría
            guarda ids). Va en su columna y **fuera del hash**: la cadena
            firma exactamente lo que firmaba antes, así que las filas
            anteriores siguen verificando.
    """
    try:
        with connect() as c:
            _escribir(c, user_key, session_hash, action, detail, user_id)
    except Exception as exc:
        log.warning("audit_log_persist_failed", action=action, error=str(exc))


def registrar_mcp(user_key: str, action: str, detail: str, *, user_id: int | None) -> None:
    """Escribe ``action`` en la cadena del MCP. **Lanza** si no puede.

    Quien llama decide qué hace sin rastro: el MCP de administración no entrega
    la respuesta (``mcp_server/envoltura.py``).
    """
    with connect() as c:
        _escribir(c, user_key, "mcp", action, detail, user_id, CADENA_MCP)


# ───────────────── E8: Audit trail expansion ─────────────────────────────

#: Claves de cabecera de ``detail`` (el lector, ``db.repositories.audit``, las
#: reconoce por el mismo nombre). Un payload que empezara por una de ellas se
#: leería como cabecera.
_CLAVES_CABECERA = ("event=", "outcome=", "ip=", "resource=")


def _sin_separador(valor: str) -> str:
    """Quita el separador de campos (``|``) de un valor de cabecera.

    El nombre de una API key o de un webhook, o el expediente de un feedback,
    acaban en ``resource``/``detail``; con un `` | resource=org:7 | `` dentro
    plantaban un evento en el rastro de otra organización. ``¦`` (U+00A6) se
    lee igual y no separa nada.
    """
    return valor.replace("|", "¦")


def componer_detalle(event_type: str, outcome: str, resource: str | None, detail_str: str) -> str:
    """``detail`` persistido: cabecera ``event | outcome | [resource |]`` y payload.

    Las filas antiguas pueden llevar además ``ip=`` en la cabecera: el lector la reconoce.

    Los valores de cabecera salen sin ``|`` y un payload que empiece como una
    cabecera se marca con ``detail=``, de modo que la cabecera es inequívoca:
    el filtro por organización (``db.repositories.audit``) solo mira ahí.
    """
    parts: list[str] = [f"event={_sin_separador(event_type)}", f"outcome={_sin_separador(outcome)}"]
    if resource:
        parts.append(f"resource={_sin_separador(resource)}")
    if detail_str:
        parts.append(
            f"detail={detail_str}" if detail_str.startswith(_CLAVES_CABECERA) else detail_str
        )
    return " | ".join(parts)


def _actor(actor: str, user_id: int | None) -> str:
    """La columna ``user_key`` del evento.

    Quien ya tiene ``user_id`` no tiene por qué repetirlo como clave: la columna
    queda con el id en texto, que es la forma que el backfill de v129 resuelve.
    """
    if not actor and user_id is not None:
        return str(user_id)
    return actor or "system"


def _detalle(event_type: str, outcome: str, resource: str | None, detail: _Detalle) -> str:
    """El ``detail`` del evento: cabecera más el texto o el dict en JSON."""
    if not es_evento_conocido(event_type):
        log.warning("audit_event_type_unknown", event_type=event_type)
    if isinstance(detail, dict):
        try:
            detail_str = json.dumps(detail, ensure_ascii=False, default=str)[:2000]
        except Exception:
            # El detalle degradado a repr() sigue siendo mejor que perder el
            # evento, pero un detalle no serializable es un bug del llamante.
            log.warning("audit_detail_not_serializable", event_type=event_type, exc_info=True)
            detail_str = str(detail)[:2000]
    else:
        detail_str = str(detail)[:2000]
    return componer_detalle(event_type, outcome, resource, detail_str)


def registrar_evento(
    connection: _PgConnAdapter,
    *,
    event_type: str,
    user_id: int | None,
    actor: str = "",
    resource: str | None = None,
    detail: _Detalle = "",
    outcome: str = "success",
) -> None:
    """Escribe un evento de auditoría **en la transacción de quien llama**.

    ``actor`` solo hace falta cuando no actúa una persona (p. ej. una regla).

    Para las operaciones cuya auditoría es condición de la operación (ADR-039:
    conceder y revocar acceso). A diferencia de :func:`log_event`, no se traga
    el error: si la fila no se puede escribir, la excepción deshace la
    transacción entera y la operación no ocurre sin rastro. Toma el advisory
    lock de la cadena hasta el commit de quien llama.
    """
    _escribir(
        connection,
        _actor(actor, user_id),
        "-",
        event_type,
        _detalle(event_type, outcome, resource, detail),
        user_id,
    )


def contar_en_24h(
    connection: _PgConnAdapter, *, event_type: str, actor: str, detail: dict[str, object]
) -> int:
    """Cuántas veces registró ``actor`` ese evento en un día con esos valores en ``detail``.

    Para eventos con ``resource`` y ``detail`` en dict: su JSON es el cuarto trozo de
    :func:`componer_detalle`. Se convierte en el ``FILTER``, que solo ve esas filas.
    """
    fila = connection.execute(
        "SELECT count(*) FILTER (WHERE split_part(detail, ' | ', 4)::jsonb @> %s::jsonb) "
        "FROM audit_log WHERE user_key = %s AND action = %s AND created_at >= %s",
        (
            json.dumps(detail),
            actor,
            event_type,
            (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        ),
    ).fetchone()
    if fila is None:
        raise RuntimeError("No se pudieron contar los eventos de auditoría")
    return int(fila[0])


def log_event(
    *,
    event_type: str,
    actor: str = "",
    outcome: str = "success",
    resource: str | None = None,
    detail: _Detalle = "",
    user_id: int | None = None,
) -> None:
    """Variante extendida de :func:`log_action` con outcome + resource (E8).

    Args:
        event_type: Categoría del evento (e.g. ``api_key.created``,
            ``webhook.delivery``, ``model.activated``).
        actor: Quién actúa, tal y como se guarda en la columna ``user_key``
            de ``audit_log``: el id del principal en texto, un prefijo de hash
            o ``"system"``.
        outcome: ``success`` | ``failure`` | ``denied``.
        resource: Identificador del recurso afectado (e.g. ``webhook:42``).
        detail: Texto libre o dict serializable. Se persiste como JSON si dict.
        user_id: Identidad interna del actor, si hay principal (v129).

    Diseñado para no lanzar excepciones — auditoría no debe romper la app.
    También incrementa el counter Prometheus ``audit_events_total``.

    El tipo se contrasta con ``shared.audit_events`` de forma **blanda**: un
    tipo fuera del catálogo se registra igual y deja un aviso en el log. Es
    un bug del llamante, no un motivo para perder el rastro.
    """
    log_action(
        user_key=_actor(actor, user_id),
        session_hash="-",
        action=event_type,
        detail=_detalle(event_type, outcome, resource, detail),
        user_id=user_id,
    )

    # Métrica Prometheus (no rompe si runtime_metrics no está disponible)
    try:
        from observability.runtime_metrics import audit_events_total

        audit_events_total.labels(event_type=event_type, outcome=outcome).inc()
    except Exception:
        # La métrica es accesoria (el evento ya está persistido), pero perderla
        # en silencio deja los paneles de auditoría mintiendo por omisión.
        log.debug("audit_metric_unavailable", event_type=event_type, exc_info=True)


def _resultado(
    error: str | None, checked: int = 0, first_tampered_id: object = None
) -> dict[str, object]:
    """El veredicto de :func:`verify_hash_chain`: íntegra si no hay ``error``."""
    return {
        "valid": error is None,
        "checked": checked,
        "first_tampered_id": first_tampered_id,
        "error": error,
    }


def verify_hash_chain(cadena: Cadena = CADENA_GENERAL) -> dict[str, object]:
    """Verifica la integridad de ``cadena`` recalculando el hash chain.

    Todo se lee dentro de **una** transacción ``REPEATABLE READ``: las filas, el
    recuento, la cabecera firmada y el ancla de purga salen de un mismo
    snapshot, así que una escritura intercalada ya no da un falso
    «manipulación». Las filas se paginan por ``id`` (``_VERIFY_BATCH``) en vez
    de traer la tabla entera a memoria.

    Tras una purga de retención la cadena no arranca en ``genesis`` sino en el
    ancla firmada (:attr:`Cadena.purga`), y la cardinalidad firmada es
    ``filas vivas + filas purgadas``. Tras una rotura reconocida arranca en la
    fila hasta la que se investigó (:func:`reconocer_rotura`).

    Que falte la cabecera firmada es una rotura salvo que la cadena esté por
    estrenar, y tras la primera fila firmada no vale ninguna de otra versión ni
    sin hash.

    Returns:
        dict con ``valid`` (bool), ``checked`` (int filas), ``first_tampered_id``
        (int o None) y ``error`` (str o None); íntegra a partir de una rotura
        reconocida, además ``reconocida_hasta`` (int).
    """
    from db.database import connect_read

    try:
        with connect_read() as c:
            c.execute("BEGIN ISOLATION LEVEL REPEATABLE READ")
            try:
                state_row = _leer_estado(c, cadena.tabla)
                try:
                    expected_prev, purged_count = _read_purge_anchor(c, cadena)
                except RuntimeError:
                    return _resultado("Firma del ancla de purga de la cadena no coincide")
                try:
                    reconocida = _leer_reconocida(c, cadena)
                except RuntimeError:
                    return _resultado("Firma del reconocimiento de una rotura no coincide")
                sin_cabecera = state_row is None and not _sin_estrenar(c, cadena)
                total_row = c.execute(
                    f"SELECT COUNT(*), MIN(id) FILTER (WHERE hash_version = %s) FROM {cadena.tabla}",
                    (_VERSION_FIRMADA,),
                ).fetchone()
                total_count, primera_firmada = total_row or (0, None)

                checked = 0
                last_id = 0
                if reconocida is not None:
                    # Si la retención ya se llevó ese tramo manda el ancla de
                    # purga, que es posterior.
                    if c.execute(
                        f"SELECT 1 FROM {cadena.tabla} WHERE id <= %s LIMIT 1", (reconocida[0],)
                    ).fetchone():
                        last_id, expected_prev = reconocida
                    else:
                        reconocida = None
                while True:
                    rows = c.execute(
                        "SELECT id, user_key, session_hash, action, detail, created_at, "
                        f"prev_hash, this_hash, hash_version FROM {cadena.tabla} "
                        "WHERE id > %s ORDER BY id ASC LIMIT %s",
                        (last_id, _VERIFY_BATCH),
                    ).fetchall()
                    if not rows:
                        break
                    last_id = int(rows[-1][0])
                    for row_id, *contenido, prev_hash, stored, hash_version in rows:
                        firmada = hash_version == _VERSION_FIRMADA and stored is not None
                        if not firmada and primera_firmada and row_id > primera_firmada:
                            return _resultado(f"Fila sin firmar id={row_id}", checked, row_id)
                        if stored is None:
                            continue  # Filas anteriores a migración 26 — skip

                        actual_prev = str(prev_hash or "genesis")
                        if actual_prev != expected_prev:
                            return _resultado(
                                f"Cadena interrumpida en fila id={row_id}", checked, row_id
                            )
                        chain_data = _eslabon(actual_prev, *(campo or "" for campo in contenido))
                        if firmada:
                            expected = cadena.firmar(chain_data)
                        else:
                            expected = hashlib.sha256(chain_data.encode()).hexdigest()
                        if expected != stored:
                            return _resultado(
                                f"Hash no coincide en fila id={row_id}", checked, row_id
                            )
                        expected_prev = str(stored)
                        checked += 1
            finally:
                try:
                    c.rollback()
                except Exception:
                    # Sin ROLLBACK la conexión vuelve al pool con la transacción
                    # abierta; el pool la revierte (y avisa) o la descarta.
                    log.debug("audit_verify_rollback_failed", exc_info=True)

        if sin_cabecera:
            return _resultado(f"Falta la cabecera firmada de {cadena.tabla}", checked)
        if state_row is not None:
            state_head, state_count, state_signature = state_row
            firma = _state_hmac(cadena, state_head, state_count)
            if not hmac.compare_digest(state_signature, firma):
                return _resultado("Firma del estado de la cadena de auditoría no coincide", checked)
            # Sin filas ``expected_prev`` es la raíz («genesis» o el ancla de purga),
            # que la cabecera solo iguala si la tabla estaba vacía de verdad.
            if state_head != expected_prev or state_count != total_count + purged_count:
                return _resultado(f"La cabecera anclada no coincide con {cadena.tabla}", checked)

        integra = _resultado(None, checked)
        if reconocida is not None:
            integra["reconocida_hasta"] = reconocida[0]
        return integra

    except Exception as exc:
        # `valid: None` viaja hasta /security/audit/verify como "no se pudo
        # comprobar". Sin log no se distingue una cadena rota de un fallo al
        # leerla, que es justo la diferencia que importa en una auditoría.
        log.warning("audit_hash_chain_verify_failed", exc_info=True)
        return {"valid": None, "checked": 0, "first_tampered_id": None, "error": str(exc)}


def purgar_extremo_antiguo(cutoff: str, *, apply: bool, cadena: Cadena = CADENA_GENERAL) -> int:
    """Purga las filas de ``cadena`` anteriores a ``cutoff`` sin romperla.

    Un ``DELETE ... WHERE created_at < cutoff`` a secas dejaba la verificación en
    ``valid=false`` para siempre: la cadena ya no arrancaba en ``genesis`` y la
    cardinalidad firmada ya no cuadraba con ``COUNT(*)``. Aquí se borra solo el
    **prefijo** por ``id`` (nunca el medio, y siempre se conserva la última fila,
    de la que cuelga la cabecera firmada) y, en la misma transacción, se firma un
    ancla (:attr:`Cadena.purga`): el ``this_hash`` de la última fila borrada y
    cuántas filas se han purgado. ``verify_hash_chain`` arranca desde ella.

    Se niega (``RuntimeError``) a purgar si la cadena no es continua en la
    frontera o si la cabecera firmada no cuadra con la cola: reanclar encima de
    una rotura la blanquearía. El total purgado se calcula contra la cabecera
    firmada (``total histórico - filas vivas``), así que también cura una BD
    cuyas filas viejas ya se borraron con el ``DELETE`` anterior.

    Returns:
        Filas que se borran (``apply=True``) o se borrarían (dry-run).
    """
    tabla = cadena.tabla
    with connect() as c:
        anchor_hash = _read_purge_anchor(c, cadena, for_update=apply)[0]
        newer = c.execute(
            f"SELECT MIN(id) FROM {tabla} WHERE created_at >= %s", (cutoff,)
        ).fetchone()
        if newer and newer[0] is not None:
            cut_id = int(newer[0])
        else:  # todo es anterior al plazo: se conserva la cola
            tail = c.execute(f"SELECT MAX(id) FROM {tabla}").fetchone()
            cut_id = int(tail[0]) if tail and tail[0] is not None else 0
        count_row = c.execute(f"SELECT COUNT(*) FROM {tabla} WHERE id < %s", (cut_id,)).fetchone()
        count = int(count_row[0]) if count_row else 0
        if not apply or count == 0:
            return count

        last_deleted = c.execute(
            f"SELECT this_hash FROM {tabla} WHERE id < %s AND this_hash IS NOT NULL "
            "ORDER BY id DESC LIMIT 1",
            (cut_id,),
        ).fetchone()
        new_anchor = str(last_deleted[0]) if last_deleted else anchor_hash
        survivor = c.execute(
            f"SELECT prev_hash FROM {tabla} WHERE id >= %s AND this_hash IS NOT NULL "
            "ORDER BY id ASC LIMIT 1",
            (cut_id,),
        ).fetchone()
        reconocida = _leer_reconocida(c, cadena)
        # Dentro de un tramo reconocido la cadena ya consta como rota: la
        # verificación no arranca en este ancla sino al final de ese tramo.
        en_reconocida = reconocida is not None and cut_id <= reconocida[0]
        if not en_reconocida and (survivor is None or str(survivor[0] or "genesis") != new_anchor):
            raise RuntimeError("audit chain is not continuous at the purge boundary")

        c.execute(f"DELETE FROM {tabla} WHERE id < %s", (cut_id,))
        # Bajo el mismo candado que los escritores: la cabecera y el recuento
        # tienen que ser del mismo instante. El candado cae con el commit, justo
        # después (esta conexión es solo de la purga de esta cadena).
        _serialize_audit_chain_write(c, cadena)
        total_ever = _assert_or_bootstrap_chain_state(c, cadena)[1]
        live_row = c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()
        purged_total = total_ever - (int(live_row[0]) if live_row else 0)
        firma = _purge_hmac(cadena, new_anchor, purged_total)
        _guardar_estado(c, cadena.purga, new_anchor, purged_total, firma)
        return count


def reconocer_rotura(hasta: int, motivo: str, cadena: Cadena = CADENA_GENERAL) -> dict[str, object]:
    """Da por investigada una rotura de la cadena: se sigue verificando desde ``hasta``.

    Una fila alterada no vuelve a casar nunca y corregirla borraría la prueba, así
    que sin esto la alerta, el healthcheck en crítico y la retención parada serían
    para siempre. No toca ninguna fila: firma hasta cuál se investigó, vuelve a
    firmar la cabecera con lo que hay y deja el evento en la propia cadena, todo
    en una transacción. Las filas hasta ``hasta`` dejan de verificarse; una rotura
    posterior vuelve a avisar.

    ``hasta`` es el id de una fila viva, igual o posterior a la rota; ``0`` solo
    si la tabla está vacía. Necesita ``AUDIT_HMAC_KEY``: sin ella nadie puede
    tapar una rotura desde la base de datos.

    Raises:
        ValueError: si la cadena no está rota, falta el motivo o ``hasta`` no vale.
    """
    if not motivo.strip():
        raise ValueError("hace falta el motivo: qué se investigó y qué se concluyó")
    tabla = cadena.tabla
    previa = verify_hash_chain(cadena)
    if previa["valid"] is not False:
        raise ValueError("la cadena no consta como rota: no hay nada que reconocer")
    rota = previa["first_tampered_id"]
    if isinstance(rota, int) and hasta < rota:
        raise ValueError(f"la rotura está en la fila {rota}: hay que reconocer hasta ella o más")

    with connect() as c:
        _serialize_audit_chain_write(c, cadena)
        fila = c.execute(f"SELECT this_hash FROM {tabla} WHERE id = %s", (hasta,)).fetchone()
        cola = c.execute(f"SELECT this_hash FROM {tabla} ORDER BY id DESC LIMIT 1").fetchone()
        if fila is None and (cola is not None or hasta != 0):
            raise ValueError(f"no hay ninguna fila con id={hasta}")
        vivas = c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()
        try:
            purgadas = _read_purge_anchor(c, cadena)[1] if cola is not None else 0
        except RuntimeError:
            purgadas = 0  # ancla alterada: lo que decía haber purgado ya no se sabe
        if purgadas == 0:
            c.execute("DELETE FROM audit_chain_state WHERE chain_name = %s", (cadena.purga,))
        if fila is not None:
            fila_hash = str(fila[0] or "genesis")
            firma = _reconocida_hmac(cadena, fila_hash, hasta)
            _guardar_estado(c, cadena.reconocida, fila_hash, hasta, firma)
        cabeza = str(cola[0] or "genesis") if cola is not None else "genesis"
        total = (int(vivas[0]) if vivas else 0) + purgadas
        _guardar_estado(c, tabla, cabeza, total, _state_hmac(cadena, cabeza, total))
        # El evento va a la cadena reconocida: es parte de su historia.
        _escribir(
            c,
            _actor("", None),
            "-",
            AUDIT_CHAIN_ACKNOWLEDGED,
            _detalle(
                AUDIT_CHAIN_ACKNOWLEDGED,
                "success",
                f"{tabla}:{rota if rota is not None else 'cabecera'}",
                {"hasta": hasta, "rotura": str(previa["error"]), "motivo": motivo.strip()},
            ),
            None,
            cadena,
        )
    log.warning("auditoria_rotura_reconocida", cadena=tabla, rota=rota, hasta=hasta)
    return verify_hash_chain(cadena)
