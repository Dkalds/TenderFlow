"""Cierre post-ingesta por pasos independientes.

Sin BD: se parchean los ``_run_<paso>`` y se ejercita el ejecutor en línea, que
es donde vive la lógica de dependencias que comparten los dos caminos del cierre
(en línea y por cola). El camino por cola se prueba en ``test_s5_worker.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from config.settings import jobs_cierre_por_cola
from llm.budget import IAApagada, LLMBudgetExceeded
from scheduler import pipeline_cierre, pipeline_pasos_impl
from scheduler.pipeline_cierre import _run_post_ingestion_steps
from scheduler.pipeline_pasos import STEP_ERROR_CORREO, EnvioDeCorreoFallido
from scheduler.pipeline_runs import (
    CANONICAL_STEPS,
    STEP_DEPS,
    STEP_ERROR,
    STEP_OK,
    STEP_SKIPPED,
    STEP_SKIPPED_DEP,
    dependencias_incumplidas,
    ejecutar_paso,
    pasos_bloqueantes_fallidos,
    run_post_ingestion_only,
)


@contextmanager
def _pasos(*rotos: str) -> Iterator[tuple[dict[str, MagicMock], MagicMock]]:
    """Sustituye los pasos canónicos (los ``rotos`` lanzan) y el aviso de fallo."""
    dobles = {
        f"_run_{paso}": MagicMock(side_effect=RuntimeError("boom") if paso in rotos else None)
        for paso in CANONICAL_STEPS
    }
    with (
        patch.multiple("scheduler.pipeline_pasos_impl", **dobles),
        patch("scheduler.pipeline_cierre._notify_step_failure") as notificar,
    ):
        yield dobles, notificar


@pytest.mark.parametrize(("paso", "deps"), STEP_DEPS.items(), ids=STEP_DEPS)
def test_toda_dependencia_es_canonica_y_va_antes_que_su_paso(paso: str, deps) -> None:
    """El ejecutor no reordena: declarada después de su paso, no frenaría nada."""
    for dep in deps:
        assert CANONICAL_STEPS.index(dep) < CANONICAL_STEPS.index(paso), f"{dep} → {paso}"


@pytest.mark.parametrize(
    ("estado", "incumplidas"),
    [
        (STEP_OK, []),
        # Ventana de cadencia o flag apagado son estados correctos del sistema.
        (STEP_SKIPPED, []),
        (STEP_ERROR, ["watchlist_notify"]),
        # Transitivo: un paso saltado por dependencia tampoco dejó su insumo.
        (STEP_SKIPPED_DEP, ["watchlist_notify"]),
        # El insumo está escrito; lo que no salió fueron sus correos.
        (STEP_ERROR_CORREO, []),
    ],
)
def test_que_estado_de_la_dependencia_arrastra(estado: str, incumplidas: list[str]) -> None:
    assert dependencias_incumplidas("digests", {"watchlist_notify": estado}) == incumplidas


def test_un_bloqueante_roto_no_arrastra_a_los_ajenos() -> None:
    with _pasos("kpi_precompute"):
        results = _run_post_ingestion_steps()

    assert results["kpi_precompute"] == STEP_ERROR
    assert results["watchlist_notify"] == STEP_OK
    assert set(results) == set(CANONICAL_STEPS)


def test_una_dependencia_rota_frena_a_quien_depende_con_un_solo_aviso() -> None:
    """``watchlist_notify`` acumula en ``pending_digests`` y ``digests`` envía."""
    with _pasos("watchlist_notify") as (pasos, notificar):
        results = _run_post_ingestion_steps()

    assert results["watchlist_notify"] == STEP_ERROR
    assert results["digests"] == STEP_SKIPPED_DEP
    pasos["_run_digests"].assert_not_called()
    # El paso saltado no cuenta como fallo ni manda correo: no llegó a intentarse.
    assert pasos_bloqueantes_fallidos(results) == ["watchlist_notify"]
    assert [c.args[0] for c in notificar.call_args_list] == ["watchlist_notify"]


def test_sin_despacho_el_resumen_espera_y_la_pasada_no_sale_en_rojo() -> None:
    """Las coincidencias llegan a ``pending_digests`` por ``event_dispatch``."""
    with _pasos("event_dispatch"):
        results = _run_post_ingestion_steps()

    assert results["digests"] == STEP_SKIPPED_DEP
    assert pasos_bloqueantes_fallidos(results) == []


def test_con_los_avisos_repartidos_y_el_correo_roto_el_resumen_se_intenta() -> None:
    """Una dirección que rechaza el correo no puede dejar sin resumen a los demás."""
    with _pasos() as (pasos, notificar):
        pasos["_run_event_dispatch"].side_effect = EnvioDeCorreoFallido(1, "avisos")
        results = _run_post_ingestion_steps()

    assert (results["event_dispatch"], results["digests"]) == (STEP_ERROR_CORREO, STEP_OK)
    assert [c.args[0] for c in notificar.call_args_list] == ["event_dispatch"]


def test_si_no_sale_ningun_resumen_se_avisa_sin_poner_la_ingesta_en_rojo() -> None:
    """``digests`` es bloqueante, pero con un solo resumen en la cola basta una dirección mala."""
    with _pasos() as (pasos, notificar):
        pasos["_run_digests"].side_effect = EnvioDeCorreoFallido(1, "resúmenes")
        resumen = run_post_ingestion_only(via_cola=False)

    assert (resumen["status"], resumen["advisory_failed"]) == ("ok", ["digests"])
    assert [c.args[0] for c in notificar.call_args_list] == ["digests"]


@pytest.mark.parametrize("paso", ["llm_tech_labeling", "llm_consenso"])
@pytest.mark.parametrize(
    "motivo", [IAApagada(), LLMBudgetExceeded("daily", 5.0, 5.0)], ids=["apagada", "agotado"]
)
def test_sin_ia_para_hoy_no_se_gasta_la_ventana_del_dia(
    monkeypatch: pytest.MonkeyPatch, paso: str, motivo: LLMBudgetExceeded
) -> None:
    """Agotado a las 18:00, a las 20:23 no abre la ventana: a medianoche ya se puede leer."""
    monkeypatch.setattr("config.settings.LLM_CONSENSO_ENABLED", True)
    guardia = MagicMock(ia_apagada=lambda: isinstance(motivo, IAApagada))
    guardia.check.side_effect = motivo
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    periodico = MagicMock()
    monkeypatch.setattr(pipeline_pasos_impl, "_run_periodic", periodico)

    assert getattr(pipeline_pasos_impl, f"_run_{paso}")() == STEP_SKIPPED
    periodico.assert_not_called()


def test_un_paso_diario_no_cambia_de_turno_porque_la_pasada_se_adelante(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seis turnos al día, cada día 15 minutos antes: corre una vez en cada uno, en el mismo."""
    ahora = vence = 0
    hora = 60 * 60

    def _renovar(_name: str, *, holder: str, ttl_seconds: int) -> bool:
        nonlocal vence
        vence = ahora + ttl_seconds
        return True

    monkeypatch.setattr("db.job_locks.acquire", lambda *_a, **_k: ahora >= vence)
    monkeypatch.setattr("db.job_locks.renew", _renovar)
    corrio = []
    for dia in range(4):
        for turno in range(6):
            ahora = (24 * dia + 4 * turno) * hora - 15 * 60 * dia
            estado = pipeline_pasos_impl._run_periodic(
                "diario", pipeline_pasos_impl._VENTANA_DIARIA_SEGUNDOS, lambda: None
            )
            if estado == STEP_OK:
                corrio.append((dia, turno))

    assert corrio == [(dia, 0) for dia in range(4)]


@pytest.mark.parametrize(
    ("rotos", "estado", "advisory", "saltados"),
    [
        ((), "ok", [], []),
        # `watchlist_notify` es bloqueante; `drift_checks`, advisory.
        (("watchlist_notify", "drift_checks"), "degraded", ["drift_checks"], ["digests"]),
    ],
    ids=["sin-incidencias", "con-incidencias"],
)
def test_el_resumen_separa_los_saltados_de_los_advisory_fallidos(
    rotos: tuple[str, ...], estado: str, advisory: list[str], saltados: list[str]
) -> None:
    with _pasos(*rotos):
        resumen = run_post_ingestion_only(via_cola=False)

    assert resumen["status"] == estado
    assert resumen["advisory_failed"] == advisory
    assert resumen["skipped_por_dependencia"] == saltados


def test_si_la_cola_no_esta_disponible_el_cierre_corre_igual_en_linea() -> None:
    """Un fallo de la traza no puede llevarse por delante los pasos del cierre."""
    sin_tabla = RuntimeError('relation "jobs" does not exist')
    with _pasos(), patch("services.jobs.enqueue", side_effect=sin_tabla):
        resumen = run_post_ingestion_only()

    assert resumen["status"] == "ok"
    assert set(resumen["steps"]) == set(CANONICAL_STEPS)


def test_la_cola_no_disponible_no_tapa_un_paso_sin_tier() -> None:
    """El respaldo en línea es para la cola: un paso sin severidad declarada tiene
    que abortar aquí, sin un aviso que culpe a la cola."""
    with (
        patch.object(pipeline_cierre, "CANONICAL_STEPS", ["ml_scoring", "paso_sin_tier"]),
        patch.object(pipeline_pasos_impl, "_run_ml_scoring", MagicMock()),
        patch.object(pipeline_pasos_impl, "_run_paso_sin_tier", MagicMock(), create=True),
        patch("services.jobs.enqueue") as encolar,
        pytest.raises(RuntimeError, match="sin tier declarado") as error,
    ):
        pipeline_cierre._cierre_por_cola(lane="daily")

    assert not isinstance(error.value, pipeline_cierre.ColaNoDisponible)
    encolar.assert_not_called()


def test_apagar_la_cola_por_entorno_devuelve_el_cierre_al_camino_en_linea(monkeypatch) -> None:
    """``JOBS_CIERRE_POR_COLA`` es la salida de escape sin desplegar código."""
    assert jobs_cierre_por_cola() is True
    monkeypatch.setenv("JOBS_CIERRE_POR_COLA", "0")
    with _pasos(), patch("scheduler.pipeline_cierre._cierre_por_cola") as por_cola:
        resumen = run_post_ingestion_only()

    por_cola.assert_not_called()
    assert resumen["status"] == "ok"


def test_ejecutar_paso_resuelve_la_implementacion_y_falla_si_no_la_hay() -> None:
    with _pasos() as (pasos, _):
        pasos["_run_kpi_precompute"].return_value = None
        pasos["_run_ml_scoring"].return_value = STEP_SKIPPED
        assert ejecutar_paso("kpi_precompute") == STEP_OK
        assert ejecutar_paso("ml_scoring") == STEP_SKIPPED

    with pytest.raises(RuntimeError, match="sin implementación"):
        ejecutar_paso("un_paso_sin_implementacion")
