"""Interfaz unificada de rate limiting.

Centraliza la elección de backend (base de datos o Redis) mediante una
factory. Las implementaciones concretas delegan en los módulos existentes:

* :class:`DbRateLimiter`     — ventana deslizante en la tabla ``rate_limits``.
* :class:`RedisRateLimiter`  — sorted set en Redis, con la BD de respaldo.

Uso::

    from services.rate_limiting import get_rate_limiter

    limiter = get_rate_limiter()
    allowed = limiter.check("ak:abc123", max_calls=120, window_seconds=60)

**Elección de backend** — variable de entorno ``RATE_LIMIT_BACKEND``:

* ``auto`` (**por defecto** desde 2026-09): Redis si hay ``REDIS_URL`` (y el
  paquete ``redis``); si no, la BD. Que Redis sea *alcanzable* se decide en cada
  comprobación, no al arrancar: si no responde, esa comprobación la resuelve la
  BD y Redis queda en enfriamiento (``services.rate_limit_redis.ENFRIAMIENTO_S``)
  sin reintentar la conexión en cada petición. Así ni un Redis caído durante el
  arranque condena el proceso a la BD para siempre, ni uno que cae después deja
  la API sin límite. Hasta 2026-09 el default era ``db`` aunque producción
  tuviera ``REDIS_URL``: cada petición hacía ~5 viajes a Postgres solo para
  contarse.
* ``redis``: lo mismo que ``auto``, pero avisa en el log si falta ``REDIS_URL``,
  porque se pidió explícitamente y no se puede cumplir.
* ``db``: siempre la tabla ``rate_limits``, aunque haya Redis. Es el
  interruptor para volver al comportamiento anterior sin desplegar. ``sqlite``
  se sigue aceptando como alias histórico: el motor es Postgres desde ADR-021,
  pero el valor pudo quedar fijado en despliegues anteriores.

Un valor desconocido se trata como ``auto`` y se avisa en el log.

**Ante fallos no se abre el límite** (salvo quien pase ``abierto_si_falla=True``,
que hoy es solo el aviso al operador de ``services/solicitudes_acceso.py``):

* Error de BD → se deniega (fail-closed, ``db.rate_limits.check_rate_limit_db``).
* Error de Redis → esa comprobación cae a la BD (y, si la BD también falla, se
  deniega). Los contadores de Redis y de la BD no se coordinan, así que en la
  transición un cliente puede estrenar cuota en el otro almacén: es el precio de
  degradar sin quedarse sin límite.

**Bloqueo.** ``check()`` es síncrono y hace E/S de red: un viaje a Redis o
varios a Postgres. Desde código ``async`` hay que despacharlo a un hilo; el
``RateLimitMiddleware`` lo hace con su propio ``CapacityLimiter`` y el resto de
consumidores async (``api/routes/security.py``, ``api/routes/auth.py``) con
``run_db``.
"""

from __future__ import annotations

import ipaddress
import os
from typing import Protocol

from observability.logging import get_logger

log = get_logger(__name__)


def ip_de_cuota(ip: str) -> str:
    """La IP con la que se cuenta una cuota: una IPv6 se agrupa por su /64.

    Un cliente con un prefijo IPv6 elige entre 2^64 direcciones, y cada una
    estrenaría cuota y lockout. Una IPv4 (también la ``::ffff:a.b.c.d`` que la
    representa) y lo que no sea una IP (``unknown``) salen tal cual.
    """
    try:
        direccion = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(direccion, ipaddress.IPv4Address):
        return str(direccion)
    if direccion.ipv4_mapped is not None:
        return str(direccion.ipv4_mapped)
    prefijo = ipaddress.IPv6Address((int(direccion) >> 64) << 64)
    return f"{prefijo}/64"


# ── Protocolo ────────────────────────────────────────────────────────────────


class RateLimiter(Protocol):
    """Interfaz mínima que todo backend de rate limiting debe cumplir."""

    def check(
        self,
        key: str,
        *,
        max_calls: int = 120,
        window_seconds: float = 60.0,
        abierto_si_falla: bool = False,
    ) -> bool:
        """Devuelve ``True`` si el request está dentro del límite; ``False`` si lo excede.

        Si ningún almacén puede comprobarlo devuelve ``abierto_si_falla``.
        """
        ...

    def espera(self, key: str, *, max_calls: int, window_seconds: float) -> float | None:
        """Segundos hasta que vuelva a caber una llamada; ``None`` si no se pudo mirar."""
        ...


# ── Implementaciones ─────────────────────────────────────────────────────────


class DbRateLimiter:
    """Backend de base de datos — ventana deslizante en ``rate_limits``."""

    def check(
        self,
        key: str,
        *,
        max_calls: int = 120,
        window_seconds: float = 60.0,
        abierto_si_falla: bool = False,
    ) -> bool:
        from db.rate_limits import check_rate_limit_db

        return check_rate_limit_db(
            key,
            max_calls=max_calls,
            window_seconds=window_seconds,
            abierto_si_falla=abierto_si_falla,
        )

    def espera(self, key: str, *, max_calls: int, window_seconds: float) -> float | None:
        from db.rate_limits import segundos_hasta_hueco

        return segundos_hasta_hueco(key, max_calls=max_calls, window_seconds=window_seconds)


class RedisRateLimiter:
    """Backend Redis — ventana deslizante en sorted set.

    Cae automáticamente al backend de BD si Redis no está disponible.
    """

    def check(
        self,
        key: str,
        *,
        max_calls: int = 120,
        window_seconds: float = 60.0,
        abierto_si_falla: bool = False,
    ) -> bool:
        from services.rate_limit_redis import check_rate_limit_redis

        result = check_rate_limit_redis(key, max_calls=max_calls, window_seconds=window_seconds)
        if result is not None:
            return result
        # Redis no disponible — fallback al backend de BD
        log.debug("rate_limiting_redis_fallback_db", key=key)
        return DbRateLimiter().check(
            key,
            max_calls=max_calls,
            window_seconds=window_seconds,
            abierto_si_falla=abierto_si_falla,
        )

    def espera(self, key: str, *, max_calls: int, window_seconds: float) -> float | None:
        from services.rate_limit_redis import segundos_hasta_hueco_redis

        segundos = segundos_hasta_hueco_redis(
            key, max_calls=max_calls, window_seconds=window_seconds
        )
        if segundos is not None:
            return segundos
        return DbRateLimiter().espera(key, max_calls=max_calls, window_seconds=window_seconds)


# ── Factory ──────────────────────────────────────────────────────────────────

#: Valores de ``RATE_LIMIT_BACKEND`` que fuerzan la base de datos.
_BACKENDS_BD = frozenset({"db", "sqlite"})
_BACKENDS_VALIDOS = _BACKENDS_BD | {"auto", "redis"}

_instance: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    """Devuelve el limiter singleton según ``RATE_LIMIT_BACKEND`` / disponibilidad.

    El singleton se inicializa en el primer acceso. Para forzar re-inicialización
    (útil en tests), llamar a :func:`reset_rate_limiter`.
    """
    global _instance
    if _instance is None:
        _instance = _create_limiter()
    return _instance


def reset_rate_limiter() -> None:
    """Descarta el singleton (útil en tests para cambiar el backend)."""
    global _instance
    _instance = None


def _create_limiter() -> RateLimiter:
    backend = os.getenv("RATE_LIMIT_BACKEND", "auto").strip().lower()
    if backend not in _BACKENDS_VALIDOS:
        log.warning("rate_limiting_backend_desconocido", valor=backend, usando="auto")
        backend = "auto"

    if backend in _BACKENDS_BD:
        log.info("rate_limiting_backend_db", modo=backend)
        return DbRateLimiter()

    from services.rate_limit_redis import has_redis

    if has_redis():
        log.info("rate_limiting_backend_redis", modo=backend)
        return RedisRateLimiter()
    if backend == "redis":
        log.warning("rate_limiting_redis_requested_but_unavailable_using_db")
    log.info("rate_limiting_backend_db", modo=backend)
    return DbRateLimiter()
