"""``scripts/check_job_parity.py`` y los pasos periódicos de la pipeline.

El valor de un checker está en que **falle** cuando debe: registries sintéticos
con huecos deliberados, además de la cadencia de ``_run_periodic``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from scheduler import pipeline_pasos_impl
from scheduler.jobs import build_default_registry
from scheduler.jobs._base import ScheduledJob
from scheduler.pipeline_pasos_impl import _run_periodic
from scheduler.pipeline_runs import CANONICAL_STEPS
from scripts import check_job_parity


def _check(
    job: dict[str, str], programados: set[str], a_mano: set[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """El checker sobre un registry de un solo job y unos workflows inventados."""
    registry = [
        ScheduledJob(
            name="sintetico",
            fn=lambda: None,
            interval_env="SCHEDULER_SINTETICO_INTERVAL",
            default_interval_minutes=60.0,
            **job,
        )
    ]
    with (
        patch.object(
            check_job_parity, "_modules_invoked_by_workflows", return_value=(programados, a_mano)
        ),
        patch("scheduler.jobs.build_default_registry", return_value=registry),
    ):
        return check_job_parity.check()


_MODULO = "scheduler.run_update"


@pytest.mark.parametrize(
    ("job", "programados", "a_mano", "problema"),
    [
        ({"plane": "actions", "module": _MODULO}, set(), set(), "job muerto en producción"),
        ({"plane": "actions"}, set(), set(), "sin `module`"),
        ({"plane": "pipeline"}, set(), set(), "no está en CANONICAL_STEPS"),
        ({"plane": "manual"}, set(), set(), "sin `module`"),
        # Solo aparece en workflows programados: no hay disparo manual.
        ({"plane": "manual", "module": _MODULO}, {_MODULO}, set(), "ni a mano"),
        # El mensaje dice cuál es la salida, no solo que está mal.
        ({"plane": "actions", "module": _MODULO}, set(), {_MODULO}, "plane='manual'"),
    ],
    ids=[
        "actions-sin-workflow",
        "actions-sin-modulo",
        "pipeline-sin-paso",
        "manual-sin-modulo",
        "manual-solo-programado",
        "actions-solo-a-mano",
    ],
)
def test_detecta_el_job_sin_plano_real(
    job: dict[str, str], programados: set[str], a_mano: set[str], problema: str
) -> None:
    _rows, problems = _check(job, programados, a_mano)
    assert len(problems) == 1
    assert problema in problems[0]


@pytest.mark.parametrize(
    ("job", "a_mano", "cubierto_por"),
    [
        ({"plane": "loop"}, set(), "docker-compose"),
        ({"plane": "manual", "module": _MODULO}, {_MODULO}, "workflow_dispatch"),
    ],
    ids=["loop", "manual"],
)
def test_acepta_no_correr_solo_como_decision_explicita(
    job: dict[str, str], a_mano: set[str], cubierto_por: str
) -> None:
    rows, problems = _check(job, set(), a_mano)
    assert problems == []
    assert cubierto_por in rows[0]["cubierto_por"]


def test_el_registry_real_no_tiene_jobs_huerfanos() -> None:
    _rows, problems = check_job_parity.check()
    assert problems == [], "Jobs sin plano de ejecución:\n" + "\n".join(problems)


def test_el_bulk_por_meses_es_manual_y_no_hay_checkpoint_de_sqlite() -> None:
    """Re-declarar el bulk ``actions`` pasaría el checker: ``daily_atom`` comparte ``module``."""
    planos = {j.name: j.plane for j in build_default_registry()}
    assert planos["recent_bulk"] == "manual"
    assert "wal_checkpoint" not in planos


# ── _run_periodic: cadencia propia dentro de la pipeline de 4 h ──────────────

_SEMANA_S = 7 * 24 * 3600


def _caduca_en_s(nombre: str) -> float:
    with connect() as c:
        fila = c.execute("SELECT expires_at FROM job_locks WHERE name = %s", (nombre,)).fetchone()
    return (datetime.fromisoformat(fila[0]) - datetime.now(UTC)).total_seconds()


def test_periodic_runs_once_then_skips_within_window(tmp_db):
    llamadas = []

    assert _run_periodic("t_periodic", 3600, lambda: llamadas.append(1)) == "ok"
    assert _run_periodic("t_periodic", 3600, lambda: llamadas.append(1)) == "skipped"
    assert llamadas == [1]


def test_periodic_releases_lock_on_failure(tmp_db):
    """Si falla, la siguiente pasada reintenta en vez de perder la ventana."""

    def _boom():
        raise RuntimeError("fallo transitorio")

    with pytest.raises(RuntimeError):
        _run_periodic("t_retry", 3600, _boom)

    llamadas = []
    assert _run_periodic("t_retry", 3600, lambda: llamadas.append(1)) == "ok"
    assert llamadas == [1]


def test_periodic_un_corte_a_mitad_no_bloquea_el_periodo(tmp_db):
    """Un proceso matado no suelta el lock: sin acabar, la ventana no se gasta.

    ``KeyboardInterrupt`` no es ``Exception``, así que el lock se queda puesto,
    como cuando Actions mata el step.
    """

    def _corte():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _run_periodic("t_corte", _SEMANA_S, _corte)

    # La pasada siguiente llega a las 4 h; el margen cubre un cron adelantado.
    assert 0 < _caduca_en_s("t_corte") < 3 * 3600


def test_periodic_la_ventana_cuenta_desde_el_inicio(tmp_db, monkeypatch):
    """Lo que tarda el paso no corre la ventana: a la semana siguiente, a la misma hora."""
    reloj = iter([1000.0, 1000.0 + 1800])
    monkeypatch.setattr(pipeline_pasos_impl, "time", SimpleNamespace(monotonic=lambda: next(reloj)))

    assert _run_periodic("t_inicio", _SEMANA_S, lambda: None) == "ok"

    assert _caduca_en_s("t_inicio") == pytest.approx(_SEMANA_S - 1800, abs=60)


def test_periodic_quien_perdio_el_lock_no_toca_el_de_la_otra_pasada(tmp_db):
    """Un paso que excede su TTL y luego falla no suelta el lock de quien lo relevó."""
    otra: list[str] = []

    def _lento():
        with connect() as c:
            c.execute("UPDATE job_locks SET expires_at = '2020-01-01' WHERE name = 't_relevo'")
        otra.append(_run_periodic("t_relevo", _SEMANA_S, lambda: None))
        raise RuntimeError("falla tarde")

    with pytest.raises(RuntimeError):
        _run_periodic("t_relevo", _SEMANA_S, _lento)

    assert otra == ["ok"]
    assert _run_periodic("t_relevo", _SEMANA_S, lambda: None) == "skipped"


# ── Digests ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("por_la_manana", "drenadas"),
    [(True, {"immediate", "daily", "weekly"}), (False, {"immediate"})],
    ids=["ventana-matinal", "fuera-de-la-ventana"],
)
def test_digests_step_drena_las_frecuencias_de_su_hora(tmp_db, por_la_manana, drenadas):
    """A las tres de la tarde no sale «el correo de la mañana»; las inmediatas, siempre."""
    with (
        patch("scheduler.watchlist_alerts.send_pending_digests", return_value=0) as send,
        patch("scheduler.pipeline_pasos_impl._es_ventana_matinal", return_value=por_la_manana),
    ):
        resultado = pipeline_pasos_impl._run_digests()

    assert resultado == {
        f: "ok" if f in drenadas else "skipped" for f in ("immediate", "daily", "weekly")
    }
    assert {c.args[0] for c in send.call_args_list} == drenadas


def test_digests_is_in_canonical_steps_after_watchlist_notify():
    """El orden importa: notify acumula en pending_digests, digests las drena."""
    assert CANONICAL_STEPS.index("digests") > CANONICAL_STEPS.index("watchlist_notify")
