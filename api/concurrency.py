"""Helpers de concurrencia para la API REST.

El driver de Postgres (psycopg3) es síncrono. Para no bloquear el event loop
de FastAPI (async), toda query lanzada desde un handler ``async`` debe
ejecutarse en el threadpool de anyio con ``run_db``.
``tests/test_async_handlers_no_blocking_io.py`` lo verifica de forma
estructural sobre ``api/routes/``.

Bulkhead pattern
----------------
La inferencia ML (``/feedback/queue``) puede tardar varios
segundos y bloquear hilos del pool general. ``run_ml`` usa un
:class:`~anyio.CapacityLimiter` dedicado (``API_ML_TOKENS``) para aislar esa
carga del resto de handlers. ``run_cpu`` hace lo propio con la analítica
pandas (``API_CPU_BOUND_TOKENS``): sin ese carril, un puñado de peticiones a
``/analytics/competitors`` satura el pool general y tumba la API entera —
que es el incidente que en 2026-08 llevó a fijar el límite global en 4.
"""

from __future__ import annotations

from collections.abc import Callable

from anyio import CapacityLimiter, fail_after, to_thread
from fastapi import HTTPException, status

# Los presupuestos viven en ``shared`` para que ``shared.cache`` pueda usarlos
# sin importar ``api`` (inversión de capas) y para que ambos caminos compartan
# el mismo limiter.
from shared.concurrency import (
    cpu_limiter,
    kdf_limiter,
    llm_limiter,
    ml_limiter,
    pdf_limiter,
    publico_limiter,
)

# Los bulkheads de ML y CPU viven en ``shared.concurrency`` porque los comparte
# ``shared.cache``. El de sondeos se queda aquí: solo lo usa ``/health``, su
# tamaño es fijo (no sale de settings) y nada fuera de ``api`` lo necesita.
_PROBE_LIMITER: CapacityLimiter | None = None


def _get_probe_limiter() -> CapacityLimiter:
    """Lazy singleton del CapacityLimiter para sondeos de salud."""
    global _PROBE_LIMITER
    if _PROBE_LIMITER is None:
        _PROBE_LIMITER = CapacityLimiter(4)
    return _PROBE_LIMITER


async def run_db[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta ``fn(*args, **kwargs)`` en el threadpool general de anyio.

    ``fn`` se ejecuta exactamente una vez: si lanza, la excepción se propaga
    sin reintento.

    Uso::

        items, total = await run_db(repo.list_paginated, filtros, limit=limit)
    """
    return await to_thread.run_sync(lambda: fn(*args, **kwargs))


async def run_probe[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta un sondeo de salud en un threadpool propio, **abandonable**.

    Diferencia esencial con ``run_db``: ``abandon_on_cancel=True``. Por defecto,
    ``to_thread.run_sync`` NO devuelve el control al cancelarse — espera a que
    el hilo termine —, así que envolverlo en ``anyio.fail_after`` no acota nada:
    con la BD colgada, ``/health`` seguía tardando lo que tardase el sondeo. Con
    esta bandera el timeout sí devuelve y el endpoint puede responder
    ``degraded`` mientras el hilo huérfano se apaga solo (lo hará: la conexión
    lleva ``connect_timeout`` y ``statement_timeout`` propios).

    El limiter dedicado es la contrapartida: un hilo abandonado retiene su slot
    hasta morir, y sin bulkhead una racha de probes con la BD caída se comería
    el threadpool general que sirve al resto de la API. Mismo patrón que
    ``run_ml``.
    """
    limiter = _get_probe_limiter()
    return await to_thread.run_sync(
        lambda: fn(*args, **kwargs), limiter=limiter, abandon_on_cancel=True
    )


async def run_io[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta I/O de red **síncrona** (SMTP, HTTP saliente) en el threadpool.

    Mismo mecanismo que ``run_db`` y misma razón —no bloquear el event loop—
    pero con su propio nombre, para que en el handler se lea que lo que espera
    es la red y no una consulta.

    Sin bulkhead propio a propósito: hoy el único uso es un correo puntual
    disparado a mano por un administrador, no un camino de tráfico. Si aparece
    I/O de red en un endpoint caliente, merecerá su ``CapacityLimiter`` como
    lo tienen ``run_ml`` y ``run_cpu``.
    """
    return await to_thread.run_sync(lambda: fn(*args, **kwargs))


async def run_llm[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta una llamada **síncrona** a la IA en su propio threadpool (bulkhead)."""
    return await to_thread.run_sync(lambda: fn(*args, **kwargs), limiter=llm_limiter())


async def run_pdf[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Lee un PDF que acaba de subir alguien, en su propio threadpool (bulkhead)."""
    return await to_thread.run_sync(lambda: fn(*args, **kwargs), limiter=pdf_limiter())


async def run_ml[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta ``fn(*args, **kwargs)`` en el threadpool ML dedicado (bulkhead).

    Usa un :class:`~anyio.CapacityLimiter` para evitar que la inferencia ML
    sature el pool general. Las requests que excedan el límite esperan
    (back-pressure natural). ``fn`` se ejecuta exactamente una vez.

    Uso::

        probs = await run_ml(classifier.predict_proba, texts)
    """
    return await to_thread.run_sync(lambda: fn(*args, **kwargs), limiter=ml_limiter())


#: Cuánto espera un login (o una recuperación) a que quede un hueco de KDF antes
#: de recibir un 503. Un login legítimo dura ~100 ms: si en cinco segundos no ha
#: salido ninguno de los que van delante, la cola es de abuso y esperar más solo
#: retiene la conexión.
_KDF_ESPERA_S = 5.0

#: Lo mismo para una lectura anónima. Es lo que ya esperaba por una conexión del
#: pool (``DB_POOL_TIMEOUT``): el build de la web pide los doce tramos del sitemap
#: a la vez y los últimos hacen cola.
_PUBLICO_ESPERA_S = 10.0


async def run_kdf[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta ``fn`` (que hashea o verifica una contraseña) tras un bulkhead de 3.

    Sin él, el login corría en el pool general (24 hilos) y cada hilo reservaba
    los 64 MiB de argon2: una ráfaga de logins con correos inexistentes bastaba
    para saturar CPU y memoria de un proceso de 2 GB y dejar a toda la API sin
    hilos.
    """
    return await _tras_cupo(kdf_limiter(), _KDF_ESPERA_S, fn, *args, **kwargs)


async def run_publico[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Como ``run_db``, para lo que se sirve sin sesión: tras un bulkhead de 4.

    Lo anónimo comparte las conexiones de lectura con las organizaciones y usa como
    mucho una parte (:data:`shared.concurrency.PUBLICO_TOKENS`).
    """
    return await _tras_cupo(publico_limiter(), _PUBLICO_ESPERA_S, fn, *args, **kwargs)


async def _tras_cupo[**P, T](
    limiter: CapacityLimiter,
    espera_s: float,
    fn: Callable[P, T],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Ejecuta ``fn`` en un hilo cuando hay hueco en ``limiter``.

    Las peticiones de más esperan **como corrutinas** (no retienen hilo) hasta
    ``espera_s``; pasado ese plazo, 503 con ``Retry-After``. ``fn`` se ejecuta
    exactamente una vez.
    """
    try:
        with fail_after(espera_s):
            await limiter.acquire()
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Servicio ocupado. Inténtalo de nuevo en unos segundos.",
            headers={"Retry-After": "5"},
        ) from None
    try:
        return await to_thread.run_sync(lambda: fn(*args, **kwargs))
    finally:
        limiter.release()


async def run_cpu[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Ejecuta ``fn`` en el carril CPU-bound (analítica pandas).

    Mismo bulkhead que ``run_ml`` pero con su propio presupuesto: la analítica
    y la inferencia compiten por CPU, no por conexiones, y saturar el pool
    general con ellas deja sin hilos a las lecturas baratas.
    """
    return await to_thread.run_sync(lambda: fn(*args, **kwargs), limiter=cpu_limiter())
