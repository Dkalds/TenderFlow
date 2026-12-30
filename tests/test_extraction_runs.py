"""``services/extraction_runs.py``: el historial de runs de `/ops`.

Lo que persiste ``persist_run`` es lo que lee ``load_runs``, y un fallo de BD al
escribir las métricas no tumba el run que ya terminó.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from db.repositories.extraction_runs import ExtractionRunRepository
from services.extraction_runs import load_runs

persist_run = ExtractionRunRepository().persist_run


def _run(**cambios: Any) -> dict[str, Any]:
    return {
        "run_id": "run-1",
        "started_at": "2026-09-18T06:00:00+00:00",
        "ended_at": "2026-09-18T06:05:00+00:00",
        "duration_ms": 300_000,
        "status": "error",
        # Un valor distinto por contador: dos columnas cruzadas se ven.
        "months_attempted": 3,
        "months_ok": 2,
        "months_failed": 1,
        "licitaciones_nuevas": 10,
        "licitaciones_actualizadas": 4,
        "adjudicaciones": 6,
        "errores_parseo": 7,
        "errores_descarga": 8,
        "notas": "daily|placsp",
        **cambios,
    }


def test_lo_que_se_persiste_vuelve_entero_del_mas_reciente_atras(tmp_db: object) -> None:
    viejo = _run(run_id="viejo", started_at="2026-09-16T06:00:00+00:00")
    medio = _run(run_id="medio", started_at="2026-09-17T06:00:00+00:00")
    sin_terminar = _run(ended_at=None, duration_ms=None)
    for run in (medio, sin_terminar, viejo):
        persist_run(**run)

    assert load_runs(limit=2) == [sin_terminar, medio]


def test_persist_run_no_propaga_un_fallo_de_bd() -> None:
    with (
        patch("db.repositories.extraction_runs.init_db") as init_db,
        patch(
            "db.repositories.extraction_runs.connect", side_effect=RuntimeError("BD caída")
        ) as connect,
    ):
        persist_run(**_run())  # no lanza

    init_db.assert_called_once_with()
    connect.assert_called_once_with()
