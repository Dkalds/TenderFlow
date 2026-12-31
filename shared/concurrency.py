"""Presupuestos de concurrencia compartidos (bulkheads).

Viven en ``shared/`` y no en ``api/`` porque los consumen los dos lados:
``api.concurrency`` (que envuelve el despacho al threadpool) y ``shared.cache``
(que ya ejecuta el handler en un thread dentro de su lock anti-estampida y solo
necesita el presupuesto). Tenerlos aquí evita que ``shared`` importe ``api``,
que sería una inversión de capas, y garantiza que ambos caminos comparten el
mismo limiter en vez de tener uno cada uno — dos presupuestos de 2 slots no
acotan a 2, acotan a 4.
"""

from __future__ import annotations

from anyio import CapacityLimiter

_ML_LIMITER: CapacityLimiter | None = None
_CPU_LIMITER: CapacityLimiter | None = None
_KDF_LIMITER: CapacityLimiter | None = None
_LLM_LIMITER: CapacityLimiter | None = None
_PDF_LIMITER: CapacityLimiter | None = None
_PUBLICO_LIMITER: CapacityLimiter | None = None

#: Contraseñas que se pueden estar hasheando o verificando a la vez. Argon2id con
#: los parámetros por defecto reserva 64 MiB por operación y mantiene 4 carriles
#: de CPU: con los 24 hilos del pool general serían 1,5 GiB sobre una instancia
#: de 2 GB. Tres bastan para cualquier login legítimo (~100 ms cada uno).
KDF_TOKENS = 3

#: Preguntas a la IA a la vez. Cada una retiene un hilo hasta 20 s si el proveedor se
#: cuelga: en el pool general (24), dos docenas dejarían a la API sin hilos. El
#: Investigador abre además hilos propios, que pueden durar más que la pregunta.
LLM_TOKENS = 8

#: PDF que se leen a la vez. Cada uno arranca un proceso y retiene su hilo hasta
#: 15 s si PDFium se cuelga (``shared/texto_pdf.py``).
PDF_TOKENS = 2

#: Lecturas anónimas (``/publico``) a la vez: usan como mucho 4 de las 12 conexiones
#: de lectura de producción (``render.yaml``); el resto queda para las organizaciones.
PUBLICO_TOKENS = 4


def _limiter_tokens(setting_name: str, default: int) -> int:
    """Lee un tamaño de bulkhead de settings, con default si no está definido."""
    try:
        from config.settings import settings

        value = int(getattr(settings, setting_name, default))
    except Exception:
        return default
    return max(1, value)


def ml_limiter() -> CapacityLimiter:
    """Bulkhead de inferencia ML (``API_ML_TOKENS``)."""
    global _ML_LIMITER
    if _ML_LIMITER is None:
        _ML_LIMITER = CapacityLimiter(_limiter_tokens("API_ML_TOKENS", 2))
    return _ML_LIMITER


def cpu_limiter() -> CapacityLimiter:
    """Bulkhead de trabajo CPU-bound: agregación pandas (``API_CPU_BOUND_TOKENS``)."""
    global _CPU_LIMITER
    if _CPU_LIMITER is None:
        _CPU_LIMITER = CapacityLimiter(_limiter_tokens("API_CPU_BOUND_TOKENS", 2))
    return _CPU_LIMITER


def kdf_limiter() -> CapacityLimiter:
    """Bulkhead del KDF de contraseñas (:data:`KDF_TOKENS`): login y recuperación."""
    global _KDF_LIMITER
    if _KDF_LIMITER is None:
        _KDF_LIMITER = CapacityLimiter(KDF_TOKENS)
    return _KDF_LIMITER


def llm_limiter() -> CapacityLimiter:
    """Bulkhead de las llamadas síncronas a la IA (:data:`LLM_TOKENS`)."""
    global _LLM_LIMITER
    if _LLM_LIMITER is None:
        _LLM_LIMITER = CapacityLimiter(LLM_TOKENS)
    return _LLM_LIMITER


def pdf_limiter() -> CapacityLimiter:
    """Bulkhead de la lectura de un PDF subido (:data:`PDF_TOKENS`)."""
    global _PDF_LIMITER
    if _PDF_LIMITER is None:
        _PDF_LIMITER = CapacityLimiter(PDF_TOKENS)
    return _PDF_LIMITER


def publico_limiter() -> CapacityLimiter:
    """Bulkhead de las lecturas anónimas (:data:`PUBLICO_TOKENS`)."""
    global _PUBLICO_LIMITER
    if _PUBLICO_LIMITER is None:
        _PUBLICO_LIMITER = CapacityLimiter(PUBLICO_TOKENS)
    return _PUBLICO_LIMITER


def reset_limiters() -> None:
    """Descarta los limiters cacheados (tests que cambian settings)."""
    global _ML_LIMITER, _CPU_LIMITER, _KDF_LIMITER, _LLM_LIMITER, _PDF_LIMITER, _PUBLICO_LIMITER
    _PDF_LIMITER = None
    _ML_LIMITER = None
    _CPU_LIMITER = None
    _KDF_LIMITER = None
    _LLM_LIMITER = None
    _PUBLICO_LIMITER = None
