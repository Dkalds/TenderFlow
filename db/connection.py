"""Gestión del pool de conexiones Postgres (psycopg3).

Este módulo centraliza toda la lógica de conexión: creación, pooling,
context managers ``connect()`` / ``connect_read()``, y helpers de diagnóstico.
No contiene lógica de dominio ni DDL; esos residen en ``db.schema`` y ``db.upsert``.

**Postgres es el único motor soportado** (ADR-021), en producción, CI y
desarrollo local, via ``DATABASE_URL`` (postgresql://...). Turso/libSQL se
retiró en ADR-020 y SQLite en ADR-021; el schema lo gestiona exclusivamente
Alembic.

Paramstyle:
  El SQL del proyecto se escribe directamente en el paramstyle de psycopg3
  (``%s``). Hasta 2026-08 se escribía en dialecto ``?`` (qmark) y un shim
  (``_translate_qmarks``) lo reescribía en cada ``execute``; era herencia de
  cuando convivían dos motores, retirado con ADR-021. Consecuencia práctica al
  escribir SQL nuevo: un ``%`` **literal** dentro de una sentencia con
  parámetros debe doblarse (``%%``), porque psycopg lo interpreta como inicio
  de placeholder también dentro de los literales.
"""

from __future__ import annotations

import atexit
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypedDict, cast

import psycopg
from pydantic import SecretStr

from config import settings
from observability.errores import ContadorDeErrores
from observability.logging import get_logger
from observability.ops_events import PgConnectKwargs, register_pg_config
from observability.runtime_metrics import (
    db_connection_errores_total,
    register_pool_stats_provider,
)
from shared.tenant_context import current_organization

if TYPE_CHECKING:
    from psycopg import Column, Connection, Cursor
    from psycopg.abc import Params
    from psycopg.rows import TupleRow
    from psycopg_pool import ConnectionPool

log = get_logger(__name__)

#: ``db_connection_errores_total{paso}``: los fallos que este módulo captura a
#: propósito (purga del pool, devolución de conexiones, ping…) para que uno
#: repetido alerte (``DbConnectionErroresCapturados`` en alert_rules.yml).
_contar_error = ContadorDeErrores("db_connection", db_connection_errores_total)


# ---------------------------------------------------------------------------
# Utilidades de tiempo
# ---------------------------------------------------------------------------


def now_utc() -> datetime:
    """Devuelve datetime actual en UTC (aware). Reemplaza datetime.utcnow()."""
    return datetime.now(UTC)


def now_utc_iso() -> str:
    """ISO 8601 del instante actual en UTC."""
    return now_utc().isoformat()


# ---------------------------------------------------------------------------
# Detección de backend (ADR-016)
# ---------------------------------------------------------------------------


# URL de Postgres inyectada por la suite de tests (ver tests/conftest.py).
# Tiene precedencia sobre _DB_PATH_OVERRIDE: cuando está puesta, los tests
# corren contra el mismo motor que producción en vez de contra SQLite local.
_PG_TEST_URL: str | None = None


def set_pg_test_url(url: str | None) -> None:
    """Fija (o limpia con None) la URL de Postgres para la suite de tests.

    Cada test recibe un schema aislado dentro del mismo Postgres (ver
    ``tests/conftest.py::_pg_schema``), por lo que la URL lleva un
    ``options=-csearch_path`` propio.
    """
    global _PG_TEST_URL, _db_initialized
    _PG_TEST_URL = url
    _db_initialized = False


def _database_url() -> str:
    """Devuelve DATABASE_URL del entorno o cadena vacía.

    ``settings.DATABASE_URL`` es un ``SecretStr`` en el caso normal, pero los
    tests hacen ``monkeypatch.setattr(settings, "DATABASE_URL", "")`` con un
    ``str`` plano — se soportan ambas formas.
    """
    if _PG_TEST_URL:
        return _PG_TEST_URL
    env_val = os.environ.get("DATABASE_URL", "")
    if env_val:
        return env_val
    attr_val = getattr(settings, "DATABASE_URL", "")
    if isinstance(attr_val, SecretStr):
        return attr_val.get_secret_value()
    return attr_val or ""


# ---------------------------------------------------------------------------
# Adaptador de interfaz sobre la conexión psycopg3
# ---------------------------------------------------------------------------


class _PgConnAdapter:
    """Expone una conexión psycopg3 con la interfaz que usan los call-sites.

    Une conexión y cursor en un solo objeto, de forma que ``execute`` devuelva
    algo encadenable con ``fetchone``/``fetchall``:
      - execute(sql, params) → self, con fetchone/fetchall/description/rowcount
      - executemany(sql, seq)
      - commit() / rollback()
      - close()

    No traduce el SQL: el paramstyle del proyecto es el nativo de psycopg3
    (``%s``). Hasta 2026-08 esta clase aplicaba un shim qmark→``%s``, retirado
    con ADR-021 junto al segundo motor que lo justificaba.
    """

    def __init__(
        self,
        pg_conn: Connection[TupleRow],
        pool: ConnectionPool[Connection[TupleRow]] | None = None,
    ) -> None:
        self._conn = pg_conn
        self._cur: Cursor[TupleRow] | None = None
        # Pool del que salió la conexión: hay uno de escritura y otro de
        # lectura, y devolverla al equivocado corrompería ambos.
        self._pool = pool

    def execute(self, sql: str, params: Params | None = None) -> _PgConnAdapter:
        self._cur = self._conn.cursor()
        if params is None:
            self._cur.execute(sql)
        else:
            self._cur.execute(sql, params)
        return self

    def executemany(self, sql: str, seq: Iterable[Params]) -> None:
        with self._conn.cursor() as cur:
            cur.executemany(sql, seq)

    def fetchone(self) -> TupleRow | None:
        if self._cur is None:
            return None
        return self._cur.fetchone()

    def fetchall(self) -> list[TupleRow]:
        if self._cur is None:
            return []
        return list(self._cur.fetchall())

    @property
    def description(self) -> list[Column] | None:
        return self._cur.description if self._cur else None

    @property
    def rowcount(self) -> int:
        """Filas afectadas por la última sentencia.

        24 call-sites de producción lo usan para saber si un UPDATE/DELETE tuvo
        efecto (``db/webhooks.py``, ``db/repositories/api_keys.py``,
        ``services/watchlist_rules.py``, ``db/job_locks.py``…). Faltaba en
        este adaptador, así que **todos** lanzaban ``AttributeError`` con backend
        Postgres. La suite no lo detectaba porque corría sobre SQLite (ADR-018).
        """
        if self._cur is None:
            return -1
        return int(self._cur.rowcount)

    # ``lastrowid`` NO se expone a propósito. psycopg3 no lo tiene, y emularlo
    # con ``SELECT lastval()`` era incorrecto: lastval() devuelve el último
    # valor generado por CUALQUIER secuencia de la sesión, en una sentencia
    # aparte. Con triggers en el schema (v61) basta que uno inserte en otra
    # tabla con identity para que el caller reciba un id ajeno sin error.
    # El equivalente correcto en Postgres es ``INSERT … RETURNING id``, que es
    # lo que usan hoy los call-sites (db/webhooks.py, db/events.py,
    # db/watchlist_empresas.py, services/watchlist_rules.py).

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if self._cur:
            try:
                self._cur.close()
            except psycopg.Error:
                # Cerrar el cursor de una conexión ya rota; la conexión se
                # cierra justo debajo y el pool la descarta.
                log.debug("pg_cursor_close_failed", exc_info=True)
        self._conn.close()

    def __enter__(self) -> _PgConnAdapter:
        return self

    def __exit__(self, *_: object) -> None:
        pass


# ---------------------------------------------------------------------------
# Pool Postgres (psycopg_pool.ConnectionPool)
# ---------------------------------------------------------------------------

_pg_pool: ConnectionPool[Connection[TupleRow]] | None = None
_pg_read_pool: ConnectionPool[Connection[TupleRow]] | None = None
_pg_pool_lock = threading.Lock()


def _url_options(url: str) -> str:
    """Devuelve el parámetro ``options`` embebido en la query string de ``url``.

    ``psycopg_pool`` pasa ``kwargs`` **por encima** de lo que traiga la URL, así
    que un ``options=...`` en la cadena de conexión se perdía en silencio al
    aplicarse los timeouts. Se extrae aquí para poder fusionarlo en vez de
    pisarlo (lo usa, por ejemplo, el ``search_path`` por test de la suite).
    """
    from urllib.parse import parse_qs, urlsplit

    if not url:
        return ""
    values = parse_qs(urlsplit(url).query).get("options")
    return values[-1] if values else ""


def _url_params(url: str) -> frozenset[str]:
    """Nombres de los parámetros libpq que trae la query string de ``url``."""
    from urllib.parse import parse_qs, urlsplit

    if not url:
        return frozenset()
    return frozenset(parse_qs(urlsplit(url).query))


#: TCP keepalives de libpq para las conexiones de los pools. Con los valores del
#: sistema (Linux: primera sonda a las **2 horas**) no protegían nada. Con
#: estos, una conexión ociosa manda una sonda cada 30 s: mantiene viva la
#: entrada de cualquier NAT o balanceador entre Render y Supabase —que tira un
#: flujo TCP ocioso sin avisar a ninguno de los dos extremos— y, si el otro
#: extremo desapareció, el kernel da la conexión por muerta en ~1 min en vez de
#: dejar que la siguiente consulta espere la retransmisión TCP (~15 min). No
#: sustituyen a la verificación por checkout (``_make_pg_check``): una sonda
#: TCP la contesta el kernel del pooler y no cuenta como actividad para su
#: timeout de inactividad. ``tcp_user_timeout`` no se fija a propósito: también
#: corta una conexión cuyo servidor tarda en leer (ventana TCP a cero), que es
#: justo lo que pasa en un upsert por lotes del scraper.
_KEEPALIVES: dict[str, int] = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}


def _pg_connect_kwargs(url: str = "", *, read_only: bool = False) -> PgConnectKwargs:
    """Parámetros libpq extra aplicados a cada conexión del pool Postgres.

    - ``options``: ``statement_timeout`` + ``idle_in_transaction_session_timeout``
      server-side. Evitan que una query descontrolada u hostil, o una transacción
      idle, claven una conexión del (pequeño) pool y lo saturen (DoS barato).
      Se **fusionan** con los que traiga la URL, que de otro modo se perderían.
    - ``connect_timeout``: no colgar indefinidamente si el pooler no responde.
    - ``sslrootcert``: CA raíz para ``sslmode=verify-full`` (si está configurada).
    - ``read_only``: añade ``default_transaction_read_only=on`` a nivel de sesión
      y abre la conexión en autocommit. Es lo que sustituye al
      ``SET TRANSACTION READ ONLY`` por bloque del camino de lectura: misma
      garantía (una escritura por esa vía lanza ``ReadOnlySqlTransaction``) sin
      gastar un round-trip por lectura.
    - TCP keepalives (:data:`_KEEPALIVES`), salvo los que ya fije la URL: un
      valor explícito en la cadena de conexión gana.
    """
    en_url = _url_params(url)
    kwargs = cast(
        PgConnectKwargs,
        {nombre: valor for nombre, valor in _KEEPALIVES.items() if nombre not in en_url},
    )
    stmt_ms = int(getattr(settings, "DB_STATEMENT_TIMEOUT_MS", 30_000))
    idle_ms = int(getattr(settings, "DB_IDLE_TX_TIMEOUT_MS", 60_000))
    opts: list[str] = []
    from_url = _url_options(url)
    if from_url:
        opts.append(from_url)
    if stmt_ms > 0:
        opts.append(f"-c statement_timeout={stmt_ms}")
    if idle_ms > 0:
        opts.append(f"-c idle_in_transaction_session_timeout={idle_ms}")
    if read_only:
        opts.append("-c default_transaction_read_only=on")
    if opts:
        kwargs["options"] = " ".join(opts)
    connect_timeout = int(getattr(settings, "DB_CONNECT_TIMEOUT", 10))
    if connect_timeout > 0:
        kwargs["connect_timeout"] = connect_timeout
    ca = getattr(settings, "DATABASE_SSL_ROOT_CERT", "") or ""
    if isinstance(ca, str) and ca.strip():
        kwargs["sslrootcert"] = ca.strip()
    if read_only:
        # En autocommit un SELECT no abre transacción, así que ``putconn`` no
        # tiene que emitir el ROLLBACK de cierre: el camino de lectura pasa de
        # 3 round-trips (SET + query + ROLLBACK) a 1.
        kwargs["autocommit"] = True
    return kwargs


class _PoolLifecycleKwargs(TypedDict, total=False):
    timeout: float
    max_idle: float
    max_lifetime: float


def _pool_lifecycle_kwargs() -> _PoolLifecycleKwargs:
    """``timeout``/``max_idle``/``max_lifetime`` del pool (lado cliente).

    Sin ``timeout`` una petición espera indefinidamente cuando el pool está
    agotado; sin reciclado, una conexión que el pooler de Supabase cortó por
    inactividad se entrega rota al siguiente que la pida. ``max_idle`` mantiene
    las conexiones ociosas por debajo de cualquier idle-timeout razonable del
    pooler, y ``max_lifetime`` recicla también la que sostiene ``min_size``.
    """
    kwargs: _PoolLifecycleKwargs = {}
    acquire_timeout = float(getattr(settings, "DB_POOL_TIMEOUT", 10.0))
    if acquire_timeout > 0:
        kwargs["timeout"] = acquire_timeout
    max_idle = float(getattr(settings, "DB_POOL_MAX_IDLE_SECONDS", 120.0))
    if max_idle > 0:
        kwargs["max_idle"] = max_idle
    max_lifetime = float(getattr(settings, "DB_POOL_MAX_LIFETIME_SECONDS", 1800.0))
    if max_lifetime > 0:
        kwargs["max_lifetime"] = max_lifetime
    return kwargs


#: ``extra_float_digits`` de cada sesión. Supabase fija ``0`` en su fichero de
#: configuración y, con ``0``, Postgres envía los ``real`` (float4) en texto con
#: 6 cifras significativas: psycopg, que lee en texto, recibía ``1.17822e+07``
#: por un ``importe_adjudicado`` de 11 782 155. ``3`` es el máximo y, desde
#: Postgres 12, cualquier valor positivo da la representación exacta más corta.
EXTRA_FLOAT_DIGITS = "3"

#: ``hnsw.iterative_scan`` de cada sesión: el índice de ``documento_vectores`` sigue
#: buscando hasta llenar el ``LIMIT``. Producción (pgvector 0.8.2) sirve ``off`` y
#: el filtro se aplica sobre 40 vecinos: con un rango de importes, la búsqueda por
#: significado devolvía entre 11 y 34 fragmentos de los 50 pedidos.
#: ``strict_order`` conserva el orden por distancia y es el defecto desde la 1.0.
HNSW_ITERATIVE_SCAN = "strict_order"

#: ``hnsw.max_scan_tuples``: hasta dónde sigue esa búsqueda. Medido en producción
#: el 2026-12-30 (docs/sli-slo.md §8): con 400 el rango de importes llega a 50; con
#: el defecto, 20000, un filtro que casi nada cumple pasaba de 25 s.
#: shortcut: un ámbito muy estrecho sigue saliendo corto, subirlo si la tabla cabe en memoria.
HNSW_MAX_SCAN_TUPLES = "400"


def _make_pg_configure(*, read_only: bool) -> Callable[[Connection[TupleRow]], None]:
    """Callback ``configure`` del pool: fija los ajustes de sesión con ``SET``.

    ``extra_float_digits`` (:data:`EXTRA_FLOAT_DIGITS`) y los dos de HNSW
    (:data:`HNSW_ITERATIVE_SCAN`, :data:`HNSW_MAX_SCAN_TUPLES`) van siempre: no
    dependen de ningún ajuste.

    Duplica a propósito lo que ``_pg_connect_kwargs`` ya pide por ``options``,
    porque **ese camino no está llegando a las conexiones de la API**. Con
    ``DB_STATEMENT_TIMEOUT_MS`` a 30 s, ``pg_stat_statements`` registra
    consultas que solo ejecuta la API con picos de 110 s y 116 s
    (``get_filter_options``, ``overview_para_hoy``): con el timeout aplicado no
    habrían pasado de 30. Se pierden los tres ajustes, incluido el
    ``default_transaction_read_only`` del pool de lectura, que es una garantía
    de seguridad y no solo una optimización.

    La causa probable es que ``options`` es un parámetro de *arranque* de libpq
    y el pooler de Supabase no lo propaga. No está cerrado del todo: el
    comentario de ``db/upsert.py`` documenta un ``QueryCanceled`` a los 30 s en
    el healthcheck del scraper, así que por ese camino sí llegó alguna vez. Sea
    cual sea el motivo, un ``SET`` explícito quita la duda — y que atraviesa el
    pooler está verificado (se probó subiendo el timeout para una migración).

    ``set_config(..., false)`` en vez de ``SET`` a secas: viaja como una
    sentencia normal, acepta el valor como parámetro en lugar de interpolarlo,
    y ``false`` lo hace de sesión y no de transacción, que es lo que necesita
    una conexión reutilizada por el pool.

    Se conserva además el ``options`` de ``_pg_connect_kwargs``: cuando sí
    aplica lo hace desde el primer byte de la sesión, antes incluso de este
    callback.

    Los ajustes se leen en cada conexión y no al construir el pool, para que un
    cambio de configuración surta efecto en las conexiones nuevas sin recrear
    el pool entero.
    """

    def _configure(conn: Connection[TupleRow]) -> None:
        # Recién abierta: cuenta como actividad para `_make_pg_check`.
        _marcar_actividad(conn)
        stmt_ms = int(getattr(settings, "DB_STATEMENT_TIMEOUT_MS", 30_000))
        idle_ms = int(getattr(settings, "DB_IDLE_TX_TIMEOUT_MS", 60_000))
        ajustes: list[tuple[str, str]] = [
            ("extra_float_digits", EXTRA_FLOAT_DIGITS),
            ("hnsw.iterative_scan", HNSW_ITERATIVE_SCAN),
            ("hnsw.max_scan_tuples", HNSW_MAX_SCAN_TUPLES),
        ]
        if stmt_ms > 0:
            ajustes.append(("statement_timeout", str(stmt_ms)))
        if idle_ms > 0:
            ajustes.append(("idle_in_transaction_session_timeout", str(idle_ms)))
        if read_only:
            ajustes.append(("default_transaction_read_only", "on"))
        with conn.cursor() as cur:
            for nombre, valor in ajustes:
                cur.execute("SELECT set_config(%s, %s, false)", (nombre, valor))
        # En el pool de escritura la conexión no está en autocommit, así que el
        # `set_config` abrió transacción: sin commit, el reset del pool haría
        # rollback y se perderían los ajustes (son transaccionales).
        if not getattr(conn, "autocommit", False):
            conn.commit()

    return _configure


# ---------------------------------------------------------------------------
# Verificación de conexiones ociosas (``check`` del pool)
# ---------------------------------------------------------------------------

#: Atributo con el instante (``time.monotonic``) de la última actividad
#: conocida de una conexión: su apertura o su última devolución al pool.
#: ``psycopg_pool`` guarda sus propias marcas en la conexión igual
#: (``_created_at``, ``_expire_at``), y así la marca muere con ella.
_ATRIBUTO_ACTIVIDAD = "_tenderflow_ultima_actividad"

#: Una conexión que lleva más que esto sin usarse se verifica antes de
#: entregarla (segundos). Por debajo de cualquier timeout de inactividad
#: razonable del pooler —``DB_POOL_MAX_IDLE_SECONDS`` ya asume que ese timeout
#: pasa de 120 s— y por encima de lo que tarda una conexión en volver a salir con
#: tráfico normal, que es cuando la verificación sobraría.
_VERIFICAR_OCIOSA_TRAS_S = 60.0


def _marcar_actividad(conn: object) -> None:
    try:
        setattr(conn, _ATRIBUTO_ACTIVIDAD, time.monotonic())
    except (AttributeError, TypeError):
        # Un doble de test con `__slots__`: sin marca, la siguiente entrega la
        # verifica, que es el lado seguro.
        log.debug("pg_conexion_sin_marca_de_actividad", exc_info=True)


def _make_pg_check(*, read_only: bool) -> Callable[[Connection[TupleRow]], None]:
    """Callback ``check`` del pool: nunca entrega una conexión ociosa sin verificarla.

    ``psycopg_pool`` llama a ``check`` en **cada** checkout
    (``ConnectionPool._getconn_with_check_loop``) y, si lanza, descarta la
    conexión —``_return_connection`` la ve rota, suma ``connections_lost`` y
    pide otra con ``AddConnection``— y prueba con la siguiente. Sin ``check``
    (lo que había), una conexión que el pooler cerró por inactividad se
    entregaba igual y la consulta fallaba.

    Verificar siempre cuesta un viaje por checkout, así que solo se verifica lo
    que lleva más de :data:`_VERIFICAR_OCIOSA_TRAS_S` sin actividad; con
    tráfico, una conexión vuelve a salir mucho antes. La verificación es la de
    ``ConnectionPool.check_connection``: una consulta vacía, en autocommit.

    **Si una ociosa está muerta, se purgan todas**: la causa habitual (el
    pooler, o una red que cortó flujos ociosos) no se lleva una sola conexión.
    Dejar que las descubra el bucle de reintentos de ``psycopg_pool`` las
    encontraría de una en una con espera exponencial entre intentos (0 s, 1 s,
    2 s, 4 s…); ``pool.check()`` las prueba todas de una vez, descarta las
    rotas y pide sus reemplazos.

    Esto es lo que permite tener un ``min_size`` mayor que 1: las conexiones que
    sostiene ``min_size`` no las recicla ``max_idle``, solo ``max_lifetime``, y
    pueden pasar mucho tiempo ociosas.
    """

    def _check(conn: Connection[TupleRow]) -> None:
        ultima = getattr(conn, _ATRIBUTO_ACTIVIDAD, None)
        if isinstance(ultima, float) and time.monotonic() - ultima < _VERIFICAR_OCIOSA_TRAS_S:
            return
        from psycopg_pool import ConnectionPool

        try:
            ConnectionPool.check_connection(conn)
        except Exception:
            log.warning("pg_pool_conexion_ociosa_muerta", pool="read" if read_only else "write")
            _purgar_ociosas(read_only=read_only)
            raise
        _marcar_actividad(conn)

    return _check


def _purgar_ociosas(*, read_only: bool) -> None:
    """``pool.check()`` del pool dado: descarta las ociosas rotas y las repone."""
    pool = _pg_read_pool if read_only else _pg_pool
    if pool is None:
        return
    try:
        pool.check()
    except Exception:
        _contar_error("purgar_ociosas")
        log.warning("pg_pool_purga_fallida", pool="read" if read_only else "write", exc_info=True)


def _min_size(*, read_only: bool, max_size: int) -> int:
    """``min_size`` del pool, entre 1 y ``max_size``.

    Cuántas conexiones se mantienen abiertas aunque no haya tráfico. Con 1, tras
    un rato sin peticiones una ráfaga tenía que abrir el resto (TLS + SCRAM +
    los ``set_config`` de ``_make_pg_configure``), y ``psycopg_pool`` crece **de
    una en una** (su flag ``_growing``): la última petición de la ráfaga
    esperaba todas las aperturas anteriores. El valor sale de settings
    (``DB_POOL_MIN_SIZE`` / ``DB_READ_POOL_MIN_SIZE``).
    """
    nombre = "DB_READ_POOL_MIN_SIZE" if read_only else "DB_POOL_MIN_SIZE"
    pedido = int(getattr(settings, nombre, 1) or 1)
    return max(1, min(pedido, max_size))


def _build_pool(*, read_only: bool) -> ConnectionPool[Connection[TupleRow]]:
    """Crea un ``ConnectionPool`` de escritura o de lectura."""
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise RuntimeError(
            "psycopg-pool no instalado. Ejecuta: pip install psycopg-pool>=3.2,<4"
        ) from exc

    default_size = getattr(settings, "DB_POOL_SIZE", 5)
    if read_only:
        pool_size = getattr(settings, "DB_READ_POOL_SIZE", 0) or default_size
    else:
        pool_size = default_size
    max_size = max(pool_size, 2)
    min_size = _min_size(read_only=read_only, max_size=max_size)
    url = _database_url()
    conn_kwargs = _pg_connect_kwargs(url, read_only=read_only)
    lifecycle = _pool_lifecycle_kwargs()
    name = "read" if read_only else "write"
    # `num_workers` se deja en el valor de psycopg_pool (3) a propósito: subirlo
    # no acelera el crecimiento bajo una ráfaga, que el pool serializa de una
    # en una conexión (`_growing`). Los workers solo paralelizan el llenado
    # inicial hasta `min_size` y la reposición de conexiones descartadas.
    try:
        pool: ConnectionPool[Connection[TupleRow]] = ConnectionPool(
            conninfo=url,
            min_size=min_size,
            max_size=max_size,
            kwargs=dict(conn_kwargs),
            configure=_make_pg_configure(read_only=read_only),
            check=_make_pg_check(read_only=read_only),
            open=True,
            name=f"tenderflow-{name}",
            **lifecycle,
        )
    except Exception as exc:
        # No filtrar el DSN (con password) en el mensaje de error propagado.
        from observability.logging import redact_dsn

        raise RuntimeError(f"No se pudo crear el pool Postgres: {redact_dsn(str(exc))}") from None
    log.info(
        "pg_pool_created",
        pool=name,
        min=min_size,
        max=max_size,
        timeouts=conn_kwargs.get("options", "none"),
        ssl_ca=bool(conn_kwargs.get("sslrootcert")),
        acquire_timeout=lifecycle.get("timeout"),
        max_lifetime=lifecycle.get("max_lifetime"),
    )
    return pool


def _get_pg_pool() -> ConnectionPool[Connection[TupleRow]]:
    """Devuelve (creando si es necesario) el pool de escritura."""
    global _pg_pool
    if _pg_pool is not None:
        return _pg_pool
    with _pg_pool_lock:
        if _pg_pool is None:
            _pg_pool = _build_pool(read_only=False)
    return _pg_pool


def _get_pg_read_pool() -> ConnectionPool[Connection[TupleRow]]:
    """Devuelve (creando si es necesario) el pool de lectura.

    Es un pool aparte porque el modo solo-lectura se fija **en la sesión**
    (``default_transaction_read_only``), no por transacción: mezclarlo con las
    conexiones de escritura en un pool común haría que un writer heredase el
    modo de la conexión que le tocara.
    """
    global _pg_read_pool
    if _pg_read_pool is not None:
        return _pg_read_pool
    with _pg_pool_lock:
        if _pg_read_pool is None:
            _pg_read_pool = _build_pool(read_only=True)
    return _pg_read_pool


def pool_stats() -> dict[str, dict[str, int]]:
    """Estadísticas de ambos pools para métricas y diagnóstico.

    Devuelve ``{}`` para el pool que aún no se haya creado (lazy), sin forzar
    su creación: exponer la métrica no debe abrir conexiones por sí mismo.
    """
    stats: dict[str, dict[str, int]] = {}
    for name, pool in (("write", _pg_pool), ("read", _pg_read_pool)):
        if pool is None:
            continue
        try:
            stats[name] = dict(pool.get_stats())
        except Exception:
            _contar_error("pool_stats")
            log.warning("pg_pool_stats_unavailable", pool=name, exc_info=True)
    return stats


def _close_pg_pool() -> None:
    """Cierra ambos pools Postgres si están abiertos."""
    global _pg_pool, _pg_read_pool
    with _pg_pool_lock:
        pools = [_pg_pool, _pg_read_pool]
        _pg_pool = None
        _pg_read_pool = None
    for pool in pools:
        if pool is not None:
            try:
                pool.close()
            except Exception:
                # El proceso suele estar terminando (lifespan de la API, fin de
                # un job), así que no se propaga; pero un cierre que falla
                # siempre es un pool que no suelta sus conexiones.
                _contar_error("cerrar_pool")
                log.warning("pg_pool_close_failed", pool=pool.name, exc_info=True)


# Un pool sin cerrar retiene la salida del intérprete: psycopg_pool espera 5 s a
# cada uno de sus 4 hilos, 40 s con los dos pools abiertos.
atexit.register(_close_pg_pool)


# ---------------------------------------------------------------------------
# Estado global
# ---------------------------------------------------------------------------

# Bandera de inicialización: evita ejecutar init_db() más de una vez por proceso.
# db.schema.init_db() la pone a True; set_pg_test_url() la resetea.
_db_initialized = False


# Whitelist de identificadores SQL válidos: solo alfanuméricos y guiones bajos.
_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(name: str) -> str:
    """Valida que ``name`` sea un identificador SQL seguro (previene inyección)."""
    if not _SAFE_IDENTIFIER_RE.match(name):
        raise ValueError(f"Identificador SQL no válido: {name!r}")
    return name


def get_table_columns(conn: _PgConnAdapter, table: str) -> set[str]:
    """Devuelve el conjunto de nombres de columna de ``table``.

    Consulta ``information_schema``, con fallback a ``SELECT * … LIMIT 0`` +
    ``cursor.description``. Devuelve conjunto vacío si la tabla no existe o no
    se puede inspeccionar.

    Raises:
        ValueError: si ``table`` contiene caracteres no válidos.
    """
    _validate_identifier(table)

    try:
        cur = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
            (table,),
        )
        rows = cur.fetchall()
        if rows:
            return {r[0] for r in rows}
    except psycopg.Error:
        # El contrato de la función: si no se puede inspeccionar, se prueba el
        # fallback y, si tampoco, conjunto vacío. Un error de programación (no
        # de la base) sí se propaga.
        log.debug("table_columns_information_schema_failed", table=table, exc_info=True)
    # Fallback: SELECT * LIMIT 0
    try:
        cur = conn.execute(f"SELECT * FROM {table} LIMIT 0")
        if cur.description:
            return {d[0] for d in cur.description}
    except psycopg.Error:
        log.debug("table_columns_select_failed", table=table, exc_info=True)
    return set()


# ---------------------------------------------------------------------------
# Creación y ciclo de vida de conexiones
# ---------------------------------------------------------------------------


def _create_pg_connection(*, read_only: bool = False) -> _PgConnAdapter:
    """Toma una conexión del pool correspondiente (lectura o escritura).

    Un agotamiento del pool se contabiliza en ``db_pool_acquire_timeout_total``
    antes de propagarse: es el modo de fallo más probable bajo carga y sin esta
    métrica era invisible.
    """
    pool = _get_pg_read_pool() if read_only else _get_pg_pool()
    try:
        raw_conn = pool.getconn()
    except Exception as exc:
        if type(exc).__name__ == "PoolTimeout":
            from observability.runtime_metrics import db_pool_acquire_timeout_total

            db_pool_acquire_timeout_total.inc()
            log.warning("pg_pool_acquire_timeout", pool="read" if read_only else "write")
        raise
    return _PgConnAdapter(raw_conn, pool=pool)


def _return_pg_connection(adapter: _PgConnAdapter) -> None:
    """Devuelve la conexión subyacente a su pool de origen."""
    pool = adapter._pool if adapter._pool is not None else _pg_pool
    if pool is not None:
        # Aquí y no en un `reset` del pool: con `reset` configurado,
        # psycopg_pool devuelve cada conexión a través de un worker en vez de en
        # el hilo que la suelta, y la conexión tarda más en estar disponible.
        _marcar_actividad(adapter._conn)
        try:
            pool.putconn(adapter._conn)
        except Exception:
            # `putconn` no falla por una conexión rota (la descarta él); falla si
            # la conexión no es de ese pool o el pool ya está cerrado. Raro, y
            # por eso mismo tiene que verse.
            _contar_error("devolver_conexion")
            log.warning("pg_pool_putconn_failed", exc_info=True)
            try:
                adapter._conn.close()
            except psycopg.Error:
                log.debug("pg_conn_close_failed", exc_info=True)


def _get_conn(*, read_only: bool = False) -> _PgConnAdapter:
    """Devuelve una conexión del pool Postgres gestionado (psycopg_pool)."""
    if not _database_url():
        raise RuntimeError(
            "DATABASE_URL no está configurada. Postgres es el único motor "
            "soportado desde ADR-021: levantá el servicio con "
            "`docker compose up -d postgres` o apuntá DATABASE_URL a tu "
            "instancia."
        )
    return _create_pg_connection(read_only=read_only)


def _return_conn(conn: object) -> None:
    """Devuelve la conexión al pool Postgres."""
    if isinstance(conn, _PgConnAdapter):
        _return_pg_connection(conn)


def fila_obligatoria(cursor: _PgConnAdapter) -> TupleRow:
    """Lee la fila de una consulta que siempre devuelve una, como un agregado."""
    fila = cursor.fetchone()
    if fila is None:
        raise RuntimeError("La consulta debía devolver una fila")
    return fila


def close_pool() -> None:
    """Cierra el pool Postgres compartido."""
    _close_pg_pool()


# ---------------------------------------------------------------------------
# Ámbito de organización (RLS por tenant, ADR-034)
# ---------------------------------------------------------------------------

# Variable que leen las políticas ``tenant_scope_*`` de ``v128``. Es un GUC
# «placeholder» (nombre con punto, sin registrar): Postgres lo acepta en
# cualquier sesión sin configuración previa.
_TENANT_GUC = "app.organization_id"


def _tenant_scope_sql(organization_id: int) -> str:
    """``SET LOCAL`` que acota la transacción en curso a ``organization_id``.

    Va como literal y no como parámetro a propósito: ``SET`` no admite
    placeholders, y el camino de lectura necesita enviarlo en la misma
    sentencia que su ``BEGIN`` (protocolo simple, sin parámetros) para no
    pagar un viaje más. Es seguro porque el valor es un ``int`` validado por
    ``shared.tenant_context`` y se vuelve a coaccionar aquí.
    """
    return f"SET LOCAL {_TENANT_GUC} = '{int(organization_id)}'"


def _apply_tenant_scope_write(conn: _PgConnAdapter) -> None:
    """Primera sentencia de un bloque ``connect()`` con ámbito fijado.

    psycopg abre la transacción implícita con el primer ``execute`` (la
    conexión de escritura no está en autocommit), así que el ``SET LOCAL``
    vive exactamente hasta el ``commit``/``rollback`` de cierre y nunca se
    queda en la conexión al devolverla al pool. Sin ámbito no emite nada: el
    scheduler, los scripts y los tests sin scope no pagan ningún viaje.

    Límite conocido: un ``conn.commit()`` a mitad de bloque (hoy solo lo hace
    ``db/repositories/predicciones.py``, camino del scheduler) cierra la
    transacción y con ella el ámbito; lo que venga después corre sin
    respaldo RLS, no roto.
    """
    organization_id = current_organization()
    if organization_id is None:
        return
    conn._conn.execute(_tenant_scope_sql(organization_id))


def _sentencias_de_lectura(organization_id: int | None, statement_timeout_ms: int | None) -> str:
    """``BEGIN`` + los ``SET LOCAL`` de una lectura, en una sola cadena; ``""`` si no hay."""
    ajustes: list[str] = []
    if organization_id is not None:
        ajustes.append(_tenant_scope_sql(organization_id))
    if statement_timeout_ms is not None:
        # Literal por lo mismo que `_tenant_scope_sql`: `SET` no admite
        # parámetros y va en el mismo viaje que el `BEGIN`. Es un `int`.
        ajustes.append(f"SET LOCAL statement_timeout = {int(statement_timeout_ms)}")
    if not ajustes:
        return ""
    return "BEGIN; " + "; ".join(ajustes)


def _begin_tenant_scope_read(
    conn: _PgConnAdapter, *, statement_timeout_ms: int | None = None
) -> bool:
    """Abre la transacción con ámbito en el camino de lectura. True si lo hizo.

    La conexión de lectura está en **autocommit** (ver ``connect_read``), y
    fuera de una transacción ``SET LOCAL`` es un no-op con WARNING. Por eso,
    solo cuando hay ámbito, se abre una explícita y se fija la variable en la
    **misma sentencia** — dos comandos, un viaje, gracias al protocolo simple
    que psycopg usa cuando no hay parámetros. La transacción hereda el
    ``default_transaction_read_only=on`` de la sesión, así que la garantía de
    solo lectura se mantiene. El cierre (``_end_tenant_scope_read``) cuesta el
    otro viaje: una lectura con ámbito pasa de 1 a 3 round-trips; una sin
    ámbito sigue en 1.

    ``statement_timeout_ms`` viaja en esa misma sentencia como ``SET LOCAL``, y
    por eso también abre transacción cuando no hay ámbito: es la única forma de
    que el ajuste muera con el ``ROLLBACK`` de cierre en vez de quedarse en la
    conexión que vuelve al pool. Con ámbito no cuesta ningún viaje más.
    """
    sentencias = _sentencias_de_lectura(current_organization(), statement_timeout_ms)
    if not sentencias:
        return False
    conn._conn.execute(sentencias)
    return True


def _end_tenant_scope_read(conn: _PgConnAdapter) -> None:
    """Cierra la transacción de lectura con ámbito antes de devolver la conexión.

    ``ROLLBACK`` y no ``COMMIT``: no hay nada que persistir, y funciona igual
    si una query del bloque dejó la transacción en error. Se hace aquí y no se
    delega en el pool porque ``psycopg_pool`` sí revierte una transacción
    abierta al recibir la conexión, pero lo registra como WARNING en cada
    devolución. Si ni siquiera el ``ROLLBACK`` llega (conexión rota), se
    cierra la conexión para que el pool la descarte en vez de reutilizarla con
    el ``SET LOCAL`` de otra organización a medio deshacer.
    """
    try:
        conn.rollback()
    except Exception:
        _contar_error("rollback_lectura")
        log.warning("tenant_scope_rollback_failed", exc_info=True)
        try:
            conn._conn.close()
        except psycopg.Error:
            # Cerrar una conexión ya rota puede fallar a su vez; el pool la
            # descartará igual. Queda constancia por si el patrón se repite.
            log.debug("tenant_scope_close_failed", exc_info=True)


# ---------------------------------------------------------------------------
# Context managers públicos
# ---------------------------------------------------------------------------


@contextmanager
def connect() -> Iterator[Any]:
    """Context manager de escritura. Hace commit al salir, rollback en error.

    Instrumenta latencia de commit; los eventos se persisten en ops_events via
    buffer en memoria + flush best-effort (ver observability/ops_events.py).

    Toma la conexión del pool de escritura; para lecturas usá ``connect_read``,
    que además impide escribir por esa vía.

    Si la petición fijó organización (``shared.tenant_context``), la primera
    sentencia de la transacción es ``SET LOCAL app.organization_id`` y las
    políticas RLS de ``v128`` hacen invisibles las filas de otras
    organizaciones y rechazan insertarlas (ADR-034).
    """
    import time as _time

    from observability.ops_events import (
        _piggyback_flush,
        dec_writers,
        inc_writers,
        record_event,
        record_writers_high_if_needed,
    )
    from observability.runtime_metrics import (
        db_concurrent_writers,
        db_write_duration_seconds,
    )

    conn = _get_conn()
    db_concurrent_writers.inc()
    n_writers = inc_writers()
    record_writers_high_if_needed(n_writers)
    committed = False
    try:
        _apply_tenant_scope_write(conn)
        yield conn
        t0 = _time.monotonic()
        conn.commit()
        committed = True
        dur = _time.monotonic() - t0
        db_write_duration_seconds.observe(dur)
        if dur > 0.5:
            record_event("write_slow", value=round(dur, 3))
    except Exception:
        conn.rollback()
        raise
    finally:
        db_concurrent_writers.inc(-1)
        dec_writers()
        _return_conn(conn)
    if committed:
        # Flush best-effort tras devolver la conexión al pool para no retener
        # dos conexiones a la vez mientras dura el flush de ops_events.
        _piggyback_flush()


#: Techo de ``statement_timeout`` que heredan las lecturas que no fijan el suyo.
#: Lo pone el camino HTTP de la analítica con :func:`techo_de_sentencia` y nunca
#: los jobs: el precálculo de agregados necesita precisamente las consultas
#: largas que este techo cortaría, y llama a las mismas funciones de
#: ``db/repositories/aggregates/``. Por eso el techo va en el contexto de la
#: petición y no en esas funciones.
_techo_sentencia: ContextVar[int | None] = ContextVar("techo_sentencia_lectura", default=None)


@contextmanager
def techo_de_sentencia(statement_timeout_ms: int | None) -> Iterator[None]:
    """Aplica ``statement_timeout_ms`` a las lecturas del bloque que no fijen el suyo.

    ``None`` o ``0`` no ponen techo. Llega a los hilos del threadpool (anyio
    copia el contexto al despachar) y a los ayudantes del overview, que corren
    con ``copy_context()``. Se valida al entrar para que un valor imposible
    falle aquí y no en la primera lectura.
    """
    valor = statement_timeout_ms or None
    _timeout_de_lectura(valor)
    token = _techo_sentencia.set(valor)
    try:
        yield
    finally:
        _techo_sentencia.reset(token)


def fijar_techo_de_sentencia(statement_timeout_ms: int | None) -> None:
    """Como :func:`techo_de_sentencia`, pero para el resto del contexto actual.

    Es la forma que necesita una dependencia de FastAPI: cada petición corre en
    su propia tarea, con su copia del contexto, así que el valor muere con ella
    y no hace falta deshacerlo — ni arriesgarse a deshacerlo desde un contexto
    que no es el que lo fijó, que es un ``ValueError`` de ``ContextVar.reset``.
    """
    valor = statement_timeout_ms or None
    _timeout_de_lectura(valor)
    _techo_sentencia.set(valor)


def _timeout_de_lectura(statement_timeout_ms: int | None) -> int | None:
    """``statement_timeout`` que hay que fijar para una lectura, o ``None``.

    Solo sirve para **bajar** el techo de la sesión (``DB_STATEMENT_TIMEOUT_MS``,
    que ya fija ``_make_pg_configure``): pedir uno igual o mayor no cambia nada,
    así que no se paga la transacción que haría falta para fijarlo.
    """
    if statement_timeout_ms is None:
        return None
    if (
        isinstance(statement_timeout_ms, bool)
        or not isinstance(statement_timeout_ms, int)
        or statement_timeout_ms < 1
    ):
        raise ValueError(
            f"statement_timeout_ms debe ser un entero positivo: {statement_timeout_ms!r}"
        )
    techo = int(getattr(settings, "DB_STATEMENT_TIMEOUT_MS", 30_000))
    if techo > 0 and statement_timeout_ms >= techo:
        return None
    return statement_timeout_ms


@contextmanager
def connect_read(*, statement_timeout_ms: int | None = None) -> Iterator[Any]:
    """Context manager de SOLO LECTURA.

    La garantía es la misma de siempre —cualquier INSERT/UPDATE/DELETE/DDL mal
    dirigido por esta vía lanza ``ReadOnlySqlTransaction`` en vez de ejecutarse
    y ser revertido en silencio— pero ahora la impone la **sesión**: el pool de
    lectura abre sus conexiones con ``default_transaction_read_only=on`` y en
    autocommit (ver ``_pg_connect_kwargs``).

    El motivo es de latencia. Hasta 2026-08 cada bloque emitía
    ``SET TRANSACTION READ ONLY`` y un ``ROLLBACK`` de cierre alrededor de la
    query: tres round-trips por lectura, que a los ~80 ms de RTT contra Supabase
    ponían el suelo de cualquier lectura en ~240 ms, con 209 bloques de lectura
    en producción. Es la misma clase de defecto que ya se corrigió en el camino
    de escritura (2201 → 6 viajes por lote), que nunca se auditó en lectura.
    En autocommit un SELECT no abre transacción, así que ``putconn`` tampoco
    tiene nada que revertir al devolver la conexión.

    La excepción es una lectura **con organización fijada** (ADR-034): ahí sí
    se abre una transacción explícita para que el ``SET LOCAL
    app.organization_id`` tenga efecto, y se cierra con ``ROLLBACK`` antes de
    devolver la conexión — ver ``_begin_tenant_scope_read``. Cuesta dos viajes
    más por lectura acotada; la lectura sin ámbito no cambia.

    ``statement_timeout_ms`` baja el ``statement_timeout`` **solo para este
    bloque** (la analítica lo usa con ``API_ANALYTICS_STATEMENT_TIMEOUT_MS``):
    va como ``SET LOCAL`` dentro de la transacción de la lectura, que se abre
    para eso aunque no haya ámbito, y el ``ROLLBACK`` de cierre lo deshace. La
    conexión vuelve al pool con el techo de la sesión intacto; si ni siquiera
    el ``ROLLBACK`` llega, ``_end_tenant_scope_read`` la cierra. Un valor igual
    o mayor que el techo no hace nada (ver ``_timeout_de_lectura``). Sin valor
    propio se hereda el de :func:`techo_de_sentencia`, si el contexto lo fijó.

    Dentro de :func:`lecturas_agrupadas` el bloque reutiliza la conexión y el
    ámbito del grupo en vez de pedir otra al pool, salvo que pida su propio
    ``statement_timeout_ms`` o corra con otra organización.
    """
    from observability.runtime_metrics import db_read_duration_seconds

    timeout_ms = _timeout_de_lectura(
        statement_timeout_ms if statement_timeout_ms is not None else _techo_sentencia.get()
    )

    grupo = _lectura_agrupada.get()
    if grupo is not None and grupo.admite(current_organization(), timeout_ms):
        adaptador = grupo.prestar()
        t0 = time.monotonic()
        try:
            yield adaptador
        finally:
            db_read_duration_seconds.observe(time.monotonic() - t0)
        return

    conn = _get_conn(read_only=True)
    t0 = time.monotonic()
    scoped = False
    try:
        scoped = _begin_tenant_scope_read(conn, statement_timeout_ms=timeout_ms)
        yield conn
    finally:
        if scoped:
            _end_tenant_scope_read(conn)
        db_read_duration_seconds.observe(time.monotonic() - t0)
        _return_conn(conn)


# ---------------------------------------------------------------------------
# Lecturas agrupadas: varias lecturas, una conexión y un ámbito
# ---------------------------------------------------------------------------


@dataclass
class _GrupoDeLecturas:
    """Estado de un bloque :func:`lecturas_agrupadas` en curso."""

    conn: _PgConnAdapter
    organization_id: int | None
    hilo: int
    en_transaccion: bool
    statement_timeout_ms: int | None = None

    def admite(self, organization_id: int | None, statement_timeout_ms: int | None = None) -> bool:
        """¿Puede una lectura anidada usar la conexión del grupo?

        Solo desde el mismo hilo —una conexión psycopg no se comparte entre
        hilos a la vez—, con la misma organización y el mismo techo de
        sentencia: la transacción del grupo lleva los ``SET LOCAL`` con que se
        abrió, y una lectura con otra organización u otro timeout necesita los
        suyos propios.

        Si la conexión se cortó a mitad del grupo, tampoco: cada lectura que
        queda pide la suya, y el corte se lleva una y no todas las siguientes.
        """
        return (
            not self.conn._conn.closed
            and self.hilo == threading.get_ident()
            and self.organization_id == organization_id
            and self.statement_timeout_ms == statement_timeout_ms
        )

    def prestar(self) -> _PgConnAdapter:
        """Un adaptador propio sobre la conexión del grupo, con la transacción sana.

        Adaptador nuevo por bloque porque ``_PgConnAdapter`` guarda el último
        cursor: si dos bloques anidados compartieran uno, el ``fetchall`` del
        exterior leería el resultado de la consulta del interior. Los cursores
        de psycopg traen el resultado entero al ejecutar, así que dos
        adaptadores sobre la misma conexión no se estorban.

        Si una lectura anterior del grupo falló dentro de la transacción (un
        loader que captura su error y devuelve un neutro, como
        ``read_overview_snapshot_for``), Postgres rechazaría todo lo que venga
        detrás hasta el ``ROLLBACK``. Hasta ahora cada lectura tenía su propia
        conexión y ese fallo no contagiaba a la siguiente; para que siga sin
        contagiar, se reabre la transacción con el mismo ámbito (un viaje, solo
        en ese caso). Lo mismo si algo la cerró por su cuenta.
        """
        if self.en_transaccion:
            from psycopg.pq import TransactionStatus

            estado = self.conn._conn.info.transaction_status
            if estado != TransactionStatus.INTRANS:
                sentencias = _sentencias_de_lectura(self.organization_id, self.statement_timeout_ms)
                prefijo = "ROLLBACK; " if estado == TransactionStatus.INERROR else ""
                self.conn._conn.execute(prefijo + sentencias)
        return _PgConnAdapter(self.conn._conn, pool=None)


_lectura_agrupada: ContextVar[_GrupoDeLecturas | None] = ContextVar(
    "db_lectura_agrupada", default=None
)


@contextmanager
def lecturas_agrupadas() -> Iterator[None]:
    """Hace que todas las lecturas del bloque compartan una conexión y un ámbito.

    Cada ``connect_read`` pide su conexión al pool y, con organización fijada o
    con :func:`techo_de_sentencia` activo, abre y cierra su propia transacción:
    ``BEGIN; SET LOCAL`` + consulta + ``ROLLBACK``, tres viajes por lectura. Un
    handler que hace cinco lecturas seguidas —``GET /notifications`` o
    ``ficha_licitacion``— pagaba quince viajes y cinco checkouts. Dentro de este
    bloque las lecturas usan **una** conexión de lectura y **una** transacción:
    ``BEGIN; SET LOCAL`` al entrar, una consulta por lectura y un ``ROLLBACK``
    al salir. Sin organización ni techo no hay transacción y cada consulta va en
    autocommit, como siempre.

    No expone la conexión: quien lo usa sigue leyendo a través de las funciones
    de ``db/``, sin SQL fuera de su sitio (ADR-022). Agrupa lecturas, no
    escrituras: ``connect()`` sigue yendo al pool de escritura. Anidarlo no
    abre un segundo grupo.

    La contrapartida es que la conexión se retiene lo que dure el bloque, así
    que el bloque debe ser solo lecturas seguidas y el trabajo de CPU que las
    une, no una espera larga.
    """
    if _lectura_agrupada.get() is not None:
        yield
        return
    organization_id = current_organization()
    timeout_ms = _timeout_de_lectura(_techo_sentencia.get())
    conn = _get_conn(read_only=True)
    en_transaccion = False
    token = None
    try:
        en_transaccion = _begin_tenant_scope_read(conn, statement_timeout_ms=timeout_ms)
        token = _lectura_agrupada.set(
            _GrupoDeLecturas(
                conn=conn,
                organization_id=organization_id,
                hilo=threading.get_ident(),
                en_transaccion=en_transaccion,
                statement_timeout_ms=timeout_ms,
            )
        )
        yield
    finally:
        if token is not None:
            _lectura_agrupada.reset(token)
        if en_transaccion:
            _end_tenant_scope_read(conn)
        _return_conn(conn)


def ping() -> bool:
    """``SELECT 1`` contra el camino de lectura. True si la BD responde.

    Es el chequeo de conectividad que consume ``services/health.py``; vive aquí
    para que el SQL no salga de ``db/`` (ADR-022).
    """
    try:
        with connect_read() as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        _contar_error("ping")
        log.warning("db_ping_failed", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Registro de colaboradores en observability (inversión de capas)
# ---------------------------------------------------------------------------


def _database_url_dinamico() -> str:
    return _database_url()


def _pg_connect_kwargs_dinamico(url: str) -> PgConnectKwargs:
    return _pg_connect_kwargs(url)


def _pool_stats_dinamico() -> dict[str, dict[str, int]]:
    return pool_stats()


def _registrar_colaboradores_observability() -> None:
    """Inyecta en ``observability`` los colaboradores de ``db`` y ``shared``.

    Wrappers con lookup dinámico sobre los símbolos de este módulo para que los
    monkeypatches de tests sobre ``_database_url``, ``_pg_connect_kwargs`` o
    ``pool_stats`` sigan teniendo efecto tras el registro. Importar aquí
    ``db.job_locks`` y ``shared.outbound_http`` asegura además que los jobs
    efímeros que abren BD registren cooldown locks y transporte HTTPS aunque no
    pasen por ``api/app.py``.
    """
    import db.job_locks  # noqa: F401
    import shared.outbound_http  # noqa: F401

    register_pg_config(_database_url_dinamico, _pg_connect_kwargs_dinamico)
    register_pool_stats_provider(_pool_stats_dinamico)


_registrar_colaboradores_observability()
