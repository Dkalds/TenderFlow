"""Servicio de extraction runs — historial del pipeline de scraping.

Centraliza las queries sobre ``extraction_runs`` usadas por las páginas
de calidad de datos y observabilidad, y ``record_run``, que envuelve un run
del pipeline y lo persiste al salir.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from db.repositories.extraction_runs import ExtractionRunRepository

_repo = ExtractionRunRepository()
load_runs = _repo.load_runs


@dataclass
class RunMetrics:
    run_id: str
    started_at: str
    ended_at: str | None = None
    duration_ms: int | None = None
    status: str = "running"  # running | ok | partial | error
    months_attempted: int = 0
    months_ok: int = 0
    months_failed: int = 0
    licitaciones_nuevas: int = 0
    licitaciones_actualizadas: int = 0
    adjudicaciones: int = 0
    errores_parseo: int = 0
    errores_descarga: int = 0
    notas: str = ""


@contextmanager
def record_run(run_id: str) -> Iterator[RunMetrics]:
    """Context manager que persiste el resultado del run al salir."""
    t0 = time.monotonic()
    m = RunMetrics(run_id=run_id, started_at=datetime.now(UTC).isoformat())
    try:
        yield m
        if m.status == "running":
            m.status = "ok" if m.months_failed == 0 else "partial"
    except Exception:
        m.status = "error"
        raise
    finally:
        m.ended_at = datetime.now(UTC).isoformat()
        m.duration_ms = int((time.monotonic() - t0) * 1000)
        _repo.persist_run(**asdict(m))
