"""El plano de cron dentro del worker (ADR-033).

Asume los jobs de Actions que le tocan, no se activa solo, el lock manda y todo
job se reprograma pase lo que pase. ``run_forever`` no se prueba: lo único suyo
es el ``wait`` del evento de parada, y la sustancia está en ``tick()``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock, patch

import pytest

from scheduler.cron_plane import (
    PLANO,
    SE_QUEDAN_EN_ACTIONS,
    CronPlane,
    arrancar_en_hilo,
    jobs_del_plano,
    plano_activo,
)
from scheduler.jobs import ScheduledJob, build_default_registry

AHORA = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)


def _job(fn: Callable[[], Any] = Mock(), name: str = "tarea", **campos: Any) -> ScheduledJob:
    valores: dict[str, Any] = {
        "interval_env": "TEST_TAREA_INTERVAL_MINUTES",
        "default_interval_minutes": 60,
        "plane": "actions",
        "module": "tests.tarea",
        **campos,
    }
    return ScheduledJob(name=name, fn=fn, **valores)


def _planificado(fn: Callable[[], Any], **campos: Any) -> CronPlane:
    plano = CronPlane([_job(fn, **campos)], poll_segundos=1)
    plano.planificar(AHORA)
    return plano


@pytest.fixture(autouse=True)
def acquire():
    """Por defecto el lock se concede: cada test que quiera otra cosa lo dice."""
    with patch("db.job_locks.acquire", return_value=True) as doble:
        yield doble


@pytest.fixture(autouse=True)
def release():
    with patch("db.job_locks.release", return_value=True) as doble:
        yield doble


def test_asume_los_jobs_de_actions_menos_los_que_se_quedan_alli():
    registry = [
        _job(name="uno"),
        _job(name="dos", plane="pipeline"),
        _job(name="tres", plane="manual"),
        _job(name="cuatro", plane="loop"),
        _job(name="ml_retrain_baja"),
        _job(name="cinco"),
    ]
    assert [j.name for j in jobs_del_plano(registry)] == ["uno", "cinco"]


def test_el_worker_asume_la_ingesta_y_el_scoring():
    """Los dos jobs que el cutover mueve. Si cambia, cambia el runbook."""
    asumidos = jobs_del_plano(build_default_registry())
    assert {j.name for j in asumidos} == {"daily_atom", "ml_scoring_baja"}
    # `module` es lo que el checker de paridad busca en los workflows.
    assert all(j.module for j in asumidos)


@pytest.mark.parametrize(("nombre", "motivo"), SE_QUEDAN_EN_ACTIONS.items())
def test_las_exclusiones_nombran_jobs_reales_de_actions(nombre: str, motivo: str):
    """Siguen siendo ``actions``: los ejecuta su workflow (``check_job_parity.py``)."""
    planos = {j.name: j.plane for j in build_default_registry()}
    assert planos.get(nombre) == "actions"
    assert motivo.strip()


@pytest.mark.parametrize("plano", [None, "actions"])
def test_no_arranca_con_otro_plano(monkeypatch, plano):
    """Desplegar el worker sin tocar la variable no crea un segundo plano."""
    monkeypatch.delenv("SCHEDULER_PLANE", raising=False)
    if plano:
        monkeypatch.setenv("SCHEDULER_PLANE", plano)
    assert plano_activo() is False
    assert arrancar_en_hilo() is None


def test_reconoce_su_propio_plano(monkeypatch):
    monkeypatch.setenv("SCHEDULER_PLANE", PLANO)
    assert plano_activo() is True


def test_si_otro_tiene_el_lock_no_ejecuta_pero_reprograma(acquire):
    """Si no se reprogramara, pediría turno en cada vuelta del bucle."""
    acquire.return_value = False
    fn = Mock()
    plano = _planificado(fn)

    assert plano.tick(AHORA) == ["tarea"]  # tocaba, y se dio por atendido
    fn.assert_not_called()
    assert acquire.call_args.args[0] == "cron:tarea"
    assert plano.proxima["tarea"] > AHORA


def test_ejecuta_igual_si_la_tabla_de_locks_no_responde(acquire, release):
    """Decisión explícita: ruido antes que silencio (ver ``_con_lock``)."""
    acquire.side_effect = RuntimeError("no such table")
    fn = Mock()
    _planificado(fn).tick(AHORA)

    fn.assert_called_once()
    # Soltar un lock que no se tomó dejaría correr a un tercero en paralelo.
    release.assert_not_called()


def test_el_ttl_del_lock_es_el_presupuesto_del_job(acquire):
    """Con un TTL más corto que el job, el lock caducaba a media pasada."""
    plano = _planificado(Mock(), timeout_seconds=7200)
    with patch("scheduler.cron_plane._run_job", return_value=True) as run_job:
        plano.tick(AHORA)

    assert acquire.call_args.kwargs["ttl_seconds"] == 7200
    assert run_job.call_args.kwargs["timeout_s"] == 7200


def test_sin_presupuesto_propio_usa_el_global(monkeypatch, acquire):
    monkeypatch.setenv("SCHEDULER_JOB_TIMEOUT_SECONDS", "900")
    _planificado(Mock()).tick(AHORA)

    assert acquire.call_args.kwargs["ttl_seconds"] == 900


@pytest.mark.parametrize("fallo", [None, RuntimeError("boom")])
def test_libera_el_lock_al_terminar_aunque_el_job_falle(release, fallo):
    _planificado(Mock(side_effect=fallo)).tick(AHORA)

    release.assert_called_once()
    assert release.call_args.args[0] == "cron:tarea"
    assert release.call_args.kwargs["holder"].startswith(f"{PLANO}:")


def test_no_suelta_el_lock_si_el_job_sigue_vivo_tras_el_timeout(release):
    """Un hilo no se puede matar: soltar el lock dejaría correr otro en paralelo."""
    liberar = threading.Event()
    # El test espera de verdad este tiempo; join() admite fracciones. Nombre propio:
    # con el hilo aún vivo, el siguiente test vería «tarea» en curso y la saltaría.
    plano = _planificado(lambda: liberar.wait(10), name="colgado", timeout_seconds=0.1)

    try:
        with patch("db.job_locks.renew", return_value=True) as renew:
            plano.tick(AHORA)
    finally:
        liberar.set()  # que el hilo daemon no sobreviva al test

    release.assert_not_called()
    assert renew.call_args.args[0] == "cron:colgado"
    assert renew.call_args.kwargs["ttl_seconds"] == 0.1


def test_no_ejecuta_antes_de_tiempo():
    fn = Mock()
    plano = _planificado(fn)

    plano.tick(AHORA)
    assert fn.call_count == 1
    plano.tick(AHORA + timedelta(minutes=10))
    assert fn.call_count == 1
    plano.tick(AHORA + timedelta(minutes=61))
    assert fn.call_count == 2


def test_respeta_el_offset_inicial():
    plano = _planificado(Mock(), initial_offset_minutes=30)

    assert plano.tick(AHORA) == []
    assert plano.tick(AHORA + timedelta(minutes=31)) == ["tarea"]


def test_el_intervalo_sale_del_entorno_si_esta(monkeypatch):
    monkeypatch.setenv("TEST_TAREA_INTERVAL_MINUTES", "15")
    assert _planificado(Mock()).intervalos["tarea"] == timedelta(minutes=15)
