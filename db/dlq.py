"""Dead Letter Queue para extracciones fallidas.

Cada fallo de scraping (descarga, parseo, persistencia) se registra en
``failed_extractions`` en vez de perderse en los logs. Así se pueden reintentar
manualmente o investigar patrones de fallo.

Columnas clave:
- ``created_at``     — timestamp de la primera ocurrencia (immutable).
- ``last_attempt_at``— timestamp del último intento (se actualiza en cada retry).
  Usado por el motor de backoff en ``dlq_retry.py``.
- ``exhausted_at``   — timestamp en que se marcó como agotada (retry_count >= max).
  NULL mientras sigue siendo candidata a retry.
- ``resolved_at``    — timestamp de resolución exitosa.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Literal, TypedDict, TypeVar

from db.database import connect, connect_read, now_utc_iso
from observability.logging import get_logger
from shared.identidad_placsp import PREFIJOS_ACOTADOS_POR_ORGANO

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

_FilaT = TypeVar("_FilaT", bound=Mapping[str, object])


def _filas(forma: type[_FilaT], cur: _PgConnAdapter) -> list[_FilaT]:
    """``typed_rows(forma, rows_to_dicts(cur))`` con el import diferido.

    ``db.database`` importa este módulo (vía ``db.upsert``) y el paquete
    ``db.repositories`` importa ``db.database``: subirlo arriba es un ciclo.
    """
    from db.repositories.base import rows_to_dicts, typed_rows

    return typed_rows(forma, rows_to_dicts(cur))


# Formas de las filas de ``failed_extractions`` (fechas en texto ISO;
# ``retry_count`` admite ``NULL`` en la tabla).


class FalloAbierto(TypedDict):
    """Una fila de :func:`list_unresolved`."""

    id: int
    run_id: str | None
    fuente: str
    scope: str | None
    error_type: str | None
    error_message: str | None
    retry_count: int | None
    created_at: str
    last_attempt_at: str | None


class FalloAgotado(FalloAbierto):
    """Una fila de :func:`list_exhausted`."""

    exhausted_at: str | None


class Fallo(FalloAgotado):
    """Una fila de :func:`get_failure`."""

    payload_ref: str | None
    resolved_at: str | None


class ResumenFuente(TypedDict):
    """Una fila de :func:`unresolved_summary`."""

    fuente: str
    scope: str
    n: int
    #: ``SUM`` de una columna que admite ``NULL``.
    retries: int | None
    first_seen: str
    last_attempt: str | None


class ResumenError(TypedDict):
    """Una fila de :func:`unresolved_error_summary`."""

    error_type: str
    n: int
    abiertas: int
    agotadas: int


class FalloRecienAgotado(TypedDict):
    """Una entrada que :func:`sweep_exhausted` acaba de marcar como agotada."""

    id: int
    fuente: str
    scope: str | None
    retry_count: int | None
    error_type: str | None
    error_message: str | None


class AgotadaPorCerrar(TypedDict):
    """Una fila de :func:`agotadas_por_cerrar`."""

    id: int
    fuente: str
    scope: str | None
    error_type: str | None
    payload_ref: str | None
    created_at: str
    last_attempt_at: str | None
    exhausted_at: str
    #: El mismo fallo (fuente, ámbito y aviso) volvió a registrarse después.
    repetida: bool


log = get_logger(__name__)


def _guardable(texto: str, tope: int) -> str:
    """Recortado y sin lo que Postgres rechaza: el fallo se apunta aunque lo cause ese texto."""
    return texto[:tope].replace("\x00", "").encode("utf-8", "replace").decode()


def record_failure(
    run_id: str | None,
    fuente: str,
    error: BaseException,
    *,
    scope: str | None = None,
    payload_ref: str | None = None,
) -> bool:
    """Persiste un fallo en la DLQ. No lanza excepciones — best-effort.

    Devuelve si quedó escrito, para quien no pueda seguir sin ese rastro.

    Si ya existe un fallo no resuelto con el mismo (fuente, scope, payload_ref),
    incrementa ``retry_count``, actualiza el mensaje y registra ``last_attempt_at``.
    ``created_at`` permanece immutable (timestamp de la primera ocurrencia).
    Apoyado por el índice parcial ``idx_fail_unique_unresolved`` (migración 11):
    ``payload_ref`` se recorta a lo que cabe en él.
    """
    error_type = type(error).__name__
    error_message = _guardable(str(error), 2000)
    if payload_ref is not None:
        payload_ref = _guardable(payload_ref, 500)
    now = now_utc_iso()
    try:
        with connect() as c:
            row = c.execute(
                "SELECT id FROM failed_extractions "
                "WHERE fuente = %s "
                "  AND COALESCE(scope, '') = COALESCE(%s, '') "
                "  AND COALESCE(payload_ref, '') = COALESCE(%s, '') "
                "  AND resolved_at IS NULL "
                "  AND exhausted_at IS NULL "
                "LIMIT 1",
                (fuente, scope, payload_ref),
            ).fetchone()
            if row is not None:
                c.execute(
                    "UPDATE failed_extractions SET "
                    "  retry_count = retry_count + 1, "
                    "  error_type = %s, "
                    "  error_message = %s, "
                    "  run_id = %s, "
                    "  last_attempt_at = %s "
                    "WHERE id = %s",
                    (error_type, error_message, run_id, now, row[0]),
                )
            else:
                c.execute(
                    "INSERT INTO failed_extractions "
                    "(run_id, fuente, scope, error_type, error_message, "
                    " payload_ref, retry_count, created_at, last_attempt_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s)",
                    (run_id, fuente, scope, error_type, error_message, payload_ref, now, now),
                )
    except Exception as e:
        log.warning("dlq_persist_failed", error=str(e), fuente=fuente)
        return False
    return True


def list_unresolved(
    limit: int = 100, *, exclude_fuente_prefixes: tuple[str, ...] = ()
) -> list[FalloAbierto]:
    """Devuelve fallos abiertos (no resueltos y no agotados).

    Args:
        limit: Máximo de filas a devolver.
        exclude_fuente_prefixes: Descarta las entradas cuya ``fuente`` empieza
            por alguno de estos prefijos. El filtro va en SQL, **no**
            sobre el resultado: filtrar en Python después del ``LIMIT`` deja
            sin candidatos al caller cuando el prefijo excluido copa las
            primeras filas del orden (exactamente el caso del carril diario,
            donde las entradas ``bulk_`` son las más numerosas).
    """
    where = "WHERE resolved_at IS NULL AND exhausted_at IS NULL"
    params: list[object] = []
    if exclude_fuente_prefixes:
        where += " AND NOT (fuente LIKE ANY(%s))"
        params.append([f"{prefijo}%" for prefijo in exclude_fuente_prefixes])
    params.append(limit)

    with connect() as c:
        cur = c.execute(
            "SELECT id, run_id, fuente, scope, error_type, error_message, "
            "retry_count, created_at, last_attempt_at "
            f"FROM failed_extractions {where} "
            "ORDER BY created_at DESC LIMIT %s",
            tuple(params),
        )
        return _filas(FalloAbierto, cur)


def count_unresolved() -> int:
    """Número de fallos abiertos (no resueltos y no agotados) en la DLQ.

    Misma condición que :func:`list_unresolved`, pero un ``COUNT(*)`` barato:
    lo usa el panel de Calidad de Datos para no infracontar la pérdida real.
    """
    with connect_read() as c:
        row = c.execute(
            "SELECT COUNT(*) FROM failed_extractions "
            "WHERE resolved_at IS NULL AND exhausted_at IS NULL"
        ).fetchone()
        return int(row[0]) if row else 0


def list_exhausted(limit: int = 100) -> list[FalloAgotado]:
    """Devuelve fallos agotados (retry_count >= max_retries, nunca resueltos)."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, run_id, fuente, scope, error_type, error_message, "
            "retry_count, created_at, last_attempt_at, exhausted_at "
            "FROM failed_extractions "
            "WHERE exhausted_at IS NOT NULL AND resolved_at IS NULL "
            "ORDER BY exhausted_at DESC LIMIT %s",
            (limit,),
        )
        return _filas(FalloAgotado, cur)


def agotadas_por_cerrar(limit: int) -> list[AgotadaPorCerrar]:
    """Las agotadas sin resolver, de la más vieja a la más nueva."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT f.id, f.fuente, f.scope, f.error_type, f.payload_ref, "
            "f.created_at, f.last_attempt_at, f.exhausted_at, "
            "EXISTS (SELECT 1 FROM failed_extractions g "
            "  WHERE g.id > f.id AND g.fuente = f.fuente "
            "  AND COALESCE(g.scope, '') = COALESCE(f.scope, '') "
            "  AND COALESCE(g.payload_ref, '') = COALESCE(f.payload_ref, '')) AS repetida "
            "FROM failed_extractions f "
            "WHERE f.exhausted_at IS NOT NULL AND f.resolved_at IS NULL "
            "ORDER BY f.id LIMIT %s",
            (limit,),
        )
        return _filas(AgotadaPorCerrar, cur)


def expediente_de_fallo(fallo: Fallo | AgotadaPorCerrar) -> str | None:
    """``id_externo`` del aviso que falló, si ``payload_ref`` lo da."""
    ref = str(fallo.get("payload_ref") or "")
    if fallo.get("scope") == "adjudicacion":
        # licitacion_id:nif:importe (db.upsert)
        partes = ref.rsplit(":", 2)
        return partes[0] if len(partes) == 3 else None
    if fallo.get("scope") == "licitacion":
        return ref or None
    if fallo.get("scope") == "parse" and ref:
        # PLACSP deja la clave entera (``clave_de_aviso`` del conector), o el
        # ``<updated>`` o el fichero si no la pudo leer: esos no casan con ninguna
        # licitación. PSCP y TED dejan el id sin prefijo.
        es_clave = ref.split(":", 1)[0] in PREFIJOS_ACOTADOS_POR_ORGANO
        return ref if es_clave else f"{fallo['fuente']}:{ref}"
    return None


def sin_resolver_de_expediente(id_externo: str) -> list[Fallo]:
    """Los fallos sin resolver de un aviso concreto, abiertos o agotados, el más nuevo delante."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, run_id, fuente, scope, error_type, error_message, "
            "payload_ref, retry_count, resolved_at, exhausted_at, "
            "created_at, last_attempt_at "
            "FROM failed_extractions "
            "WHERE resolved_at IS NULL AND payload_ref <> '' "
            # Solo acota: decide expediente_de_fallo.
            "  AND (strpos(payload_ref, %s) > 0 OR strpos(%s, payload_ref) > 0) "
            "ORDER BY id DESC",
            (id_externo, id_externo),
        )
        return [f for f in _filas(Fallo, cur) if expediente_de_fallo(f) == id_externo]


def ultimas_extracciones(ids: Collection[str]) -> dict[str, str]:
    """``fecha_extraccion`` (la de la última pasada que la escribió) de cada licitación."""
    if not ids:
        return {}
    with connect_read() as c:
        filas = c.execute(
            "SELECT id_externo, fecha_extraccion FROM licitaciones WHERE id_externo = ANY(%s)",
            (list(ids),),
        ).fetchall()
    return {str(i): str(f) for i, f in filas if f}


def get_failure(failure_id: int) -> Fallo | None:
    """Devuelve un fallo por ID, incluyendo resueltos y agotados."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, run_id, fuente, scope, error_type, error_message, "
            "payload_ref, retry_count, resolved_at, exhausted_at, "
            "created_at, last_attempt_at "
            "FROM failed_extractions WHERE id = %s",
            (failure_id,),
        )
        filas = _filas(Fallo, cur)
        return filas[0] if filas else None


def unresolved_summary() -> list[ResumenFuente]:
    """Agrupa fallos abiertos por fuente/scope para priorizar acciones."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT fuente, COALESCE(scope, '') AS scope, COUNT(*) AS n, "
            "SUM(retry_count) AS retries, MIN(created_at) AS first_seen, "
            "MAX(last_attempt_at) AS last_attempt "
            "FROM failed_extractions "
            "WHERE resolved_at IS NULL AND exhausted_at IS NULL "
            "GROUP BY fuente, COALESCE(scope, '') "
            "ORDER BY n DESC, last_attempt DESC"
        )
        return _filas(ResumenFuente, cur)


def mark_resolved(failure_id: int) -> None:
    with connect() as c:
        c.execute(
            "UPDATE failed_extractions SET resolved_at = %s WHERE id = %s",
            (now_utc_iso(), failure_id),
        )


def mark_exhausted(failure_id: int) -> None:
    """Marca una entrada como agotada (no se reintentará más)."""
    with connect() as c:
        c.execute(
            "UPDATE failed_extractions SET exhausted_at = %s WHERE id = %s",
            (now_utc_iso(), failure_id),
        )


def mark_matching_resolved(fuente: str, scope: str | None = None) -> int:
    """Marca como resueltos todos los fallos abiertos de una fuente/scope."""
    with connect() as c:
        cur = c.execute(
            "UPDATE failed_extractions SET resolved_at = %s "
            "WHERE fuente = %s AND COALESCE(scope, '') = COALESCE(%s, '') "
            "AND resolved_at IS NULL",
            (now_utc_iso(), fuente, scope),
        )
        return int(cur.rowcount or 0)


EstadoReencolado = Literal["abierta", "agotada", "duplicada", "resuelta", "inexistente"]


def requeue(failure_id: int) -> EstadoReencolado:
    """Devuelve una entrada a la cola de reintentos, lista para el próximo ciclo.

    No reintenta aquí: reintentar es correr un conector entero (minutos, u
    horas para un mes bulk), trabajo que no cabe en una petición HTTP. Lo que
    hace es dejar la entrada **vencida** para ``scheduler.dlq_retry``:
    ``retry_count = 0`` y ``last_attempt_at = NULL``, con lo que el backoff se
    mide desde ``created_at`` con el tramo base y ya ha expirado. Una entrada
    agotada vuelve a ser candidata (se limpia ``exhausted_at``).

    Devuelve el estado previo: ``"abierta"``, ``"agotada"``, ``"resuelta"``
    (no se toca: ya no hay nada que reintentar), ``"duplicada"`` (agotada, pero
    ya hay otra entrada abierta para la misma fuente/scope/payload, que es la
    que se reintentará: reabrir ésta violaría ``idx_fail_unique_unresolved``) o
    ``"inexistente"``. El ``UPDATE`` lleva la condición en el ``WHERE`` para que
    una resolución concurrente no se deshaga.
    """
    with connect() as c:
        row = c.execute(
            "SELECT resolved_at, exhausted_at, fuente, scope, payload_ref "
            "FROM failed_extractions WHERE id = %s",
            (failure_id,),
        ).fetchone()
        if row is None:
            return "inexistente"
        resolved_at, exhausted_at, fuente, scope, payload_ref = row
        if resolved_at is not None:
            return "resuelta"
        if exhausted_at is not None:
            gemela = c.execute(
                "SELECT 1 FROM failed_extractions "
                "WHERE fuente = %s "
                "  AND COALESCE(scope, '') = COALESCE(%s, '') "
                "  AND COALESCE(payload_ref, '') = COALESCE(%s, '') "
                "  AND resolved_at IS NULL AND exhausted_at IS NULL "
                "  AND id != %s LIMIT 1",
                (fuente, scope, payload_ref, failure_id),
            ).fetchone()
            if gemela is not None:
                return "duplicada"
        c.execute(
            "UPDATE failed_extractions "
            "SET retry_count = 0, last_attempt_at = NULL, exhausted_at = NULL "
            "WHERE id = %s AND resolved_at IS NULL",
            (failure_id,),
        )
    return "agotada" if exhausted_at is not None else "abierta"


EstadoDescarte = Literal["abierta", "agotada", "resuelta", "inexistente"]


def discard(failure_id: int) -> EstadoDescarte:
    """Cierra una entrada sin reintentarla. Devuelve su estado previo.

    Es la salida de lo que reencolar no puede arreglar: un ``UndefinedColumn``
    de una versión del esquema que ya no existe fallará igual en cada pasada, y
    sin esto la entrada se quedaba en la cola para siempre —y con ella, el
    aviso en rojo que nadie podía apagar.

    Se cierra con ``resolved_at``, igual que una resolución con éxito: la tabla
    no distingue los dos cierres y la retención purga ambos por la misma regla.
    Lo que sí los distingue es ``audit_log`` (``dlq.discarded``), que es donde
    queda quién decidió no reintentar. Una entrada ya resuelta no se toca.
    """
    with connect() as c:
        row = c.execute(
            "SELECT resolved_at, exhausted_at FROM failed_extractions WHERE id = %s",
            (failure_id,),
        ).fetchone()
        if row is None:
            return "inexistente"
        resolved_at, exhausted_at = row
        if resolved_at is not None:
            return "resuelta"
        c.execute(
            "UPDATE failed_extractions SET resolved_at = %s WHERE id = %s AND resolved_at IS NULL",
            (now_utc_iso(), failure_id),
        )
    return "agotada" if exhausted_at is not None else "abierta"


def unresolved_error_summary() -> list[ResumenError]:
    """Fallos sin resolver —abiertos **y** agotados— agrupados por tipo de error.

    A diferencia de :func:`unresolved_summary` incluye las agotadas: la pregunta
    aquí no es «qué se va a reintentar» sino «de qué está hecha la cola», y una
    entrada agotada sigue en ella hasta que alguien la reencola o la descarta.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT COALESCE(error_type, '') AS error_type, COUNT(*) AS n, "
            "COUNT(*) FILTER (WHERE exhausted_at IS NULL) AS abiertas, "
            "COUNT(*) FILTER (WHERE exhausted_at IS NOT NULL) AS agotadas "
            "FROM failed_extractions WHERE resolved_at IS NULL "
            "GROUP BY COALESCE(error_type, '') "
            "ORDER BY n DESC, error_type"
        )
        return _filas(ResumenError, cur)


def increment_retry(failure_id: int) -> None:
    """Incrementa retry_count y actualiza last_attempt_at para resetear el backoff."""
    with connect() as c:
        c.execute(
            "UPDATE failed_extractions "
            "SET retry_count = retry_count + 1, last_attempt_at = %s "
            "WHERE id = %s",
            (now_utc_iso(), failure_id),
        )


def sweep_exhausted(max_retries: int) -> list[FalloRecienAgotado]:
    """Marca como agotadas las entradas que han alcanzado max_retries.

    Returns:
        Lista de las entradas recién marcadas como agotadas (para alertas).
    """
    with connect() as c:
        cur = c.execute(
            "SELECT id, fuente, scope, retry_count, error_type, error_message "
            "FROM failed_extractions "
            "WHERE resolved_at IS NULL AND exhausted_at IS NULL "
            "  AND retry_count >= %s",
            (max_retries,),
        )
        newly_exhausted = _filas(FalloRecienAgotado, cur)

    if not newly_exhausted:
        return []

    now = now_utc_iso()
    ids = [r["id"] for r in newly_exhausted]
    placeholders = ",".join(["%s"] * len(ids))
    with connect() as c:
        c.execute(
            "UPDATE failed_extractions SET exhausted_at = %s WHERE id IN (" + placeholders + ")",
            [now, *ids],
        )

    log.warning(
        "dlq_entries_exhausted",
        count=len(newly_exhausted),
        fuentes=[r["fuente"] for r in newly_exhausted],
    )
    return newly_exhausted
