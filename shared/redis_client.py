"""Cliente Redis compartido: pool acotado, reintentos acotados y cortacircuitos.

Centraliza la construcción de clientes ``redis-py`` que antes creaban por su
cuenta ``shared/cache.py`` (un pool por cada namespace), ``llm/budget.py`` (sin
``retry`` explícito y con degradación permanente) y ``services/rate_limit_redis.py``.

Invariantes:
- Pool compartido por ``(url, password, decode_responses, timeouts)`` con límite
  explícito de conexiones (``DEFAULT_MAX_CONNECTIONS``).
- Un solo reintento inmediato (``Retry(NoBackoff(), 1)``): redis-py ≥ 6 hace por
  defecto 3 reintentos con backoff exponencial (~10 s con Redis colgado).
- :class:`RedisCircuitBreaker` thread-safe con enfriamiento corto para que un
  microcorte de Redis no degrade un subsistema de forma permanente ni sume un
  timeout a cada petición.
"""

from __future__ import annotations

import threading
import time
from typing import Protocol

import redis
from pydantic import SecretStr
from redis.backoff import NoBackoff
from redis.retry import Retry

from observability.logging import get_logger

log = get_logger(__name__)

#: Timeout por operación contra Redis (segundos).
DEFAULT_SOCKET_TIMEOUT_S = 0.5
#: Timeout al abrir conexión TCP con Redis (segundos).
DEFAULT_CONNECT_TIMEOUT_S = 1.0
#: Conexiones máximas por pool compartido en un proceso.
DEFAULT_MAX_CONNECTIONS = 32
#: Enfriamiento por defecto tras un fallo de Redis (segundos).
DEFAULT_BREAKER_S = 15.0


class _RedisModule(Protocol):
    Redis: type[redis.Redis]


_shared_clients: dict[tuple[str, str | None, bool, float, float], redis.Redis] = {}
_shared_lock = threading.Lock()


def contrasena_redis(settings_obj: object) -> str | None:
    """Extrae ``REDIS_PASSWORD`` en claro desde settings (``SecretStr`` o ``str``)."""
    valor = getattr(settings_obj, "REDIS_PASSWORD", None)
    if isinstance(valor, SecretStr):
        valor = valor.get_secret_value()
    return valor if isinstance(valor, str) and valor else None


def crear_cliente_redis(
    url: str,
    *,
    password: str | None = None,
    decode_responses: bool = True,
    socket_timeout: float = DEFAULT_SOCKET_TIMEOUT_S,
    socket_connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
    redis_module: _RedisModule = redis,
) -> redis.Redis:
    """Construye un cliente ``redis.Redis`` con timeouts, pool acotado y 1 reintento."""
    return redis_module.Redis.from_url(
        url,
        password=password,
        decode_responses=decode_responses,
        socket_connect_timeout=socket_connect_timeout,
        socket_timeout=socket_timeout,
        retry=Retry(NoBackoff(), 1),
        max_connections=DEFAULT_MAX_CONNECTIONS,
    )


def get_shared_redis_client(
    url: str,
    *,
    password: str | None = None,
    decode_responses: bool = True,
    socket_timeout: float = DEFAULT_SOCKET_TIMEOUT_S,
    socket_connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
) -> redis.Redis:
    """Devuelve (creando una sola vez) el cliente Redis compartido para ``url``.

    ``redis.Redis`` es thread-safe sobre su ``ConnectionPool`` interno: compartir
    la instancia entre namespaces de caché y ``BudgetGuard`` evita abrir ~9
    pools independientes en el mismo proceso.
    """
    clave = (url, password, decode_responses, socket_timeout, socket_connect_timeout)
    with _shared_lock:
        if clave not in _shared_clients:
            _shared_clients[clave] = crear_cliente_redis(
                url,
                password=password,
                decode_responses=decode_responses,
                socket_timeout=socket_timeout,
                socket_connect_timeout=socket_connect_timeout,
            )
        return _shared_clients[clave]


def reset_shared_redis_clients() -> None:
    """Limpia y cierra los clientes compartidos (útil en tests y apagado)."""
    with _shared_lock:
        clientes = list(_shared_clients.values())
        _shared_clients.clear()
    for cliente in clientes:
        try:
            cliente.close()
        except Exception:
            log.debug("shared_redis_client_close_failed", exc_info=True)


class RedisCircuitBreaker:
    """Cortacircuitos thread-safe con enfriamiento temporal para operaciones Redis."""

    def __init__(self, cooldown_s: float = DEFAULT_BREAKER_S, *, componente: str = "redis") -> None:
        self._cooldown_s = cooldown_s
        self._componente = componente
        self._saltar_hasta: float = 0.0
        self._lock = threading.Lock()

    def esta_activo(self) -> bool:
        return time.monotonic() >= self._saltar_hasta

    def abrir(self, operacion: str, exc: BaseException) -> None:
        with self._lock:
            self._saltar_hasta = time.monotonic() + self._cooldown_s
        log.warning(
            "redis_circuit_breaker_abierto",
            componente=self._componente,
            operacion=operacion,
            error=str(exc),
            segundos=self._cooldown_s,
        )

    def registrar_exito(self) -> bool:
        """Cierra el circuito si estaba abierto. Devuelve ``True`` si hubo recuperación."""
        with self._lock:
            recuperado = self._saltar_hasta > 0.0
            self._saltar_hasta = 0.0
        if recuperado:
            log.info("redis_circuit_breaker_recuperado", componente=self._componente)
        return recuperado
