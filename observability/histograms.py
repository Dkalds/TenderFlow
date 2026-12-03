"""Histogramas de rendimiento para queries de BD.

Expone helpers para medir tiempos de queries de BD, usables como decoradores o
context managers.

Métricas añadidas:
  - db_query_seconds{query}          — Tiempo de consultas a la BD

Los valores se registran en structlog (siempre) y opcionalmente en
prometheus_client si está disponible.

Uso::

    from observability.histograms import timed_query

    with timed_query("load_licitaciones"):
        df = _load_raw()
"""

from __future__ import annotations

import time
from collections.abc import Generator
from contextlib import contextmanager

from observability.logging import get_logger

log = get_logger(__name__)

# ── Prometheus opcional ──────────────────────────────────────────────────
try:
    from prometheus_client import Histogram

    _QUERY_HIST = Histogram(
        "db_query_seconds",
        "Tiempo de ejecución de queries SQLite (segundos)",
        ["query"],
        buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0),
    )
    _PROM_AVAILABLE = True
except Exception:
    _PROM_AVAILABLE = False


@contextmanager
def timed_query(query: str) -> Generator[None]:
    """Mide y registra el tiempo de una query de BD.

    Args:
        query: Identificador legible de la query (ej. "load_licitaciones").

    Example::

        with timed_query("load_licitaciones"):
            cursor = c.execute(sql)
    """
    t0 = time.monotonic()
    try:
        yield
    finally:
        elapsed = time.monotonic() - t0
        log.debug("db_query_seconds", query=query, seconds=round(elapsed, 4))
        if _PROM_AVAILABLE:
            try:
                _QUERY_HIST.labels(query=query).observe(elapsed)
            except Exception:
                log.debug("prometheus_query_observe_failed", exc_info=True)
