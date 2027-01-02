"""Cola de trabajo: qué se reintenta, la valla del cierre y los avisos de cola parada.

Las garantías de Postgres (valla, ``atascados``) se prueban en
``tests/test_s5_cola.py``, que es de integración.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from llm.budget import IAApagada, LLMBudgetExceeded
from llm.json_utils import extract_json_object_admitiendo_corte
from llm.providers import LLMModelUnavailableError
from scheduler import worker as worker_mod
from scheduler.healthcheck import _incorporar_cola_jobs
from scheduler.pipeline_cierre import _avisar_cierre_interrumpido
from services import jobs
from services.jobs import (
    TIPO_FICHA_PLIEGO,
    TIPO_PASO_PIPELINE,
    TIPOS_A_DEMANDA,
    JobSinReintento,
)
from services.rag import fact_sheet as fs


@pytest.mark.parametrize(
    ("texto", "objeto", "cortado"),
    [
        pytest.param('{"a": [1, 2]}', {"a": [1, 2]}, False, id="completo"),
        # Cortado a media cadena del segundo criterio, como lo deja `max_tokens`.
        pytest.param(
            '{"award_criteria": [{"name": "precio", "w": 60}, {"name": "cal',
            {"award_criteria": [{"name": "precio", "w": 60}]},
            True,
            id="conserva-los-elementos-completos",
        ),
        pytest.param(
            '{"facts": [{"quote": "cláusula {3} \\"plazo\\""}, {"quote": "sin cerr',
            {"facts": [{"quote": 'cláusula {3} "plazo"'}]},
            True,
            id="llaves-dentro-de-una-cadena",
        ),
    ],
)
def test_json_admitiendo_corte(texto: str, objeto: dict[str, Any], cortado: bool) -> None:
    assert extract_json_object_admitiendo_corte(texto) == (objeto, cortado)


def test_un_corte_sin_ningun_elemento_completo_sigue_fallando() -> None:
    with pytest.raises(ValueError):
        extract_json_object_admitiendo_corte('{"a": "}", "b": "a medi')


def _fila() -> dict[str, Any]:
    ahora = datetime.now(UTC)
    return {
        "id": 7,
        "tipo": TIPO_FICHA_PLIEGO,
        "payload_json": json.dumps({"licitacion_id": "EXP-1", "model": "m"}),
        "organization_id": None,
        "estado": "running",
        "intentos": 1,
        "run_after": ahora,
        "locked_by": "w",
        "locked_at": ahora,
        "resultado_json": None,
        "error_detail": None,
        "created_at": ahora,
        "updated_at": ahora,
    }


@pytest.mark.parametrize(
    ("resultado", "cierre"),
    [
        pytest.param([{}], "marcar_terminado", id="termina"),
        pytest.param(RuntimeError("proveedor caído"), "reprogramar", id="fallo-corriente"),
        pytest.param(JobSinReintento("sin pliegos"), "marcar_fallido", id="sin-reintento"),
    ],
)
def test_procesar_uno_cierra_segun_el_resultado_y_con_la_valla_del_consumidor(
    resultado: Any, cierre: str
) -> None:
    ahora = datetime.now(UTC)
    cierres = ("marcar_terminado", "reprogramar", "marcar_fallido")
    repo = MagicMock()
    repo.reclamar.return_value = fila = _fila()
    for metodo in cierres:
        getattr(repo, metodo).return_value = {
            "tipo": TIPO_FICHA_PLIEGO,
            "run_after": ahora,
            "locked_at": ahora,
            "ahora": ahora,
        }
    with (
        patch.object(jobs, "_repo", repo),
        patch.object(jobs, "ejecutar", side_effect=resultado),
        patch.object(jobs, "_medir_cierre", return_value={}) as medir,
    ):
        jobs.procesar_uno("w")

    assert [m for m in cierres if getattr(repo, m).called] == [cierre]
    llamada = getattr(repo, cierre)
    llamada.assert_called_once()
    assert llamada.call_args.kwargs["locked_by"] == "w"
    # Se mide desde la reclamación, no desde el último latido.
    assert medir.call_args.args[2] == fila["locked_at"]


def test_un_cierre_cuyo_lock_ya_no_es_suyo_no_se_cuenta() -> None:
    """La valla no aplicó (``None``): ni métricas ni «job_terminado»."""
    repo = MagicMock()
    repo.marcar_terminado.return_value = None
    with patch.object(jobs, "_repo", repo), patch.object(jobs, "_medir_cierre") as medir:
        jobs.ack(7, {"x": 1}, worker_id="w")

    medir.assert_not_called()


@pytest.mark.parametrize(
    ("reintentable", "esperada"), [(True, RuntimeError), (False, JobSinReintento)]
)
def test_el_handler_de_la_ficha_solo_pide_reintento_si_puede_servir(
    reintentable: bool, esperada: type[Exception]
) -> None:
    ficha = MagicMock(status="failed", error_detail="sin pliegos")
    with (
        patch.object(fs, "run_background_extraction", return_value=reintentable),
        patch.object(fs, "get_fact_sheet", return_value=ficha),
        pytest.raises(esperada, match="sin pliegos") as error,
    ):
        worker_mod.ejecutar_ficha_pliego(jobs._a_job(_fila()))

    assert isinstance(error.value, JobSinReintento) is (not reintentable)


def test_con_la_ia_apagada_la_ficha_automatica_se_omite_y_la_pedida_dice_por_que() -> None:
    """Sin descargar el pliego ni dejar la ficha en ``failed``: volver a encenderla basta."""
    with (
        patch.object(fs, "run_background_extraction") as extraer,
        patch.object(fs, "get_fact_sheet", return_value=None),
        patch("llm.budget.BudgetGuard.check", side_effect=IAApagada()),
    ):
        automatica = worker_mod.ejecutar_ficha_pliego(jobs._a_job(_fila()))
        with pytest.raises(JobSinReintento, match="apagada por el administrador"):
            worker_mod.ejecutar_ficha_pliego(jobs._a_job(_fila() | {"organization_id": 3}))

    assert automatica == {"licitacion_id": "EXP-1", "omitida": True}
    extraer.assert_not_called()


def test_la_ficha_pedida_que_topa_en_la_cola_no_guarda_importes() -> None:
    """El motivo del trabajo lo lee su organización en ``GET /jobs/{id}``."""
    with (
        patch.object(fs, "get_fact_sheet", return_value=None),
        patch("llm.budget.BudgetGuard.check", side_effect=LLMBudgetExceeded("daily", 5.0032, 5.0)),
        pytest.raises(JobSinReintento, match="límite de uso de la IA por hoy") as error,
    ):
        worker_mod.ejecutar_ficha_pliego(jobs._a_job(_fila() | {"organization_id": 3}))
    assert "USD" not in str(error.value)


@pytest.mark.parametrize(
    ("error", "reintentar"),
    [
        pytest.param(
            fs.SinPaginasError("sin pliegos", licitacion_id="EXP-1"), False, id="sin-pliegos"
        ),
        pytest.param(
            fs.SinPaginasError("PLACSP no responde", licitacion_id="EXP-1", reintentable=True),
            True,
            id="breaker-de-placsp-abierto",
        ),
        pytest.param(
            LLMModelUnavailableError(model="m", status_code=410), False, id="modelo-retirado"
        ),
        pytest.param(TimeoutError("stream lento"), True, id="fallo-del-proveedor"),
    ],
)
def test_run_background_extraction_dice_si_merece_reintento(
    error: Exception, reintentar: bool
) -> None:
    with (
        patch.object(fs, "extract_fact_sheet_on_demand", side_effect=error),
        patch.object(fs, "TenderFactSheetsRepository"),
    ):
        assert fs.run_background_extraction("EXP-1", model="m") is reintentar


def _healthcheck_cola(**atascados: Any) -> tuple[list[Any], list[str], dict[str, object], Any]:
    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}
    with patch("db.repositories.jobs.JobsRepository.atascados", **atascados) as consulta:
        _incorporar_cola_jobs(checks, warnings, info)
    return checks, warnings, info, consulta


def test_una_cola_a_demanda_al_dia_no_avisa_y_mira_solo_sus_tipos() -> None:
    checks, warnings, _, consulta = _healthcheck_cola(return_value=[])

    assert warnings == []
    assert checks == [{"name": "jobs_cola_a_demanda_al_dia", "ok": True}]
    tipos = consulta.call_args.kwargs["tipos"]
    assert set(tipos) == set(TIPOS_A_DEMANDA)
    assert TIPO_PASO_PIPELINE not in tipos


def test_jobs_atascados_degradan_y_dicen_cuales() -> None:
    fila = {"tipo": TIPO_FICHA_PLIEGO, "pendientes": 3, "sin_barrer": 1, "mas_antiguo_s": 5400}
    checks, warnings, info, _ = _healthcheck_cola(return_value=[fila])

    assert warnings == ["jobs_atascados:4"]
    assert checks == [{"name": "jobs_cola_a_demanda_al_dia", "ok": False}]
    # Plano: el correo de alerta descarta los valores dict de `info`.
    assert info["jobs_atascados"] == (
        "ficha_pliego: 3 sin reclamar, 1 con lock caducado, el más antiguo hace 90 min"
    )


def test_si_no_se_puede_medir_la_cola_se_dice() -> None:
    _, warnings, info, _ = _healthcheck_cola(side_effect=RuntimeError("BD caída"))

    assert warnings == ["jobs_atascados_no_medido"]
    assert "BD caída" in str(info["jobs_atascados_error"])


def test_el_aviso_de_cierre_interrumpido_nombra_los_pasos_y_nunca_lanza() -> None:
    with patch("observability.alerts.notify") as notify:
        _avisar_cierre_interrumpido(["dlq_retry", "drift_checks"], ["dlq_retry"])

    cuerpo = notify.call_args.kwargs["body"]
    assert "dlq_retry, drift_checks" in cuerpo
    assert "En curso al cortarse: dlq_retry" in cuerpo
    assert notify.call_args.kwargs["dedup_key"] == "pipeline_cierre_interrumpido"

    with patch("observability.alerts.notify", side_effect=RuntimeError("smtp")):
        _avisar_cierre_interrumpido(["digests"], [])


def test_arrancar_en_hilo_lanza_un_consumidor_por_hilo_con_su_propio_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JOBS_CONSUMIDORES", "3")
    ids: list[str] = []
    with patch.object(
        worker_mod.Worker,
        "run_forever",
        autospec=True,
        side_effect=lambda _self, *, worker_id: ids.append(worker_id),
    ):
        worker = worker_mod.arrancar_en_hilo()

    # Los hilos son daemon y terminan al instante con el doble; basta esperar.
    for _ in range(100):
        if len(ids) == 3:
            break
        worker._parar.wait(0.01)
    base = worker.worker_id
    assert sorted(ids) == sorted([base, f"{base}#1", f"{base}#2"])
