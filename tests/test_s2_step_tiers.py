"""Severidad por paso del cierre de pasada (O0.2).

El canary del catálogo NIM tumbó durante días el cierre entero de ``scrape-daily`` con
los demás pasos en ``ok``. Aquí se fija qué pasos pueden poner el job en rojo.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from config import settings
from scheduler import pipeline_cierre, pipeline_pasos_impl
from scheduler.pipeline_runs import (
    CANONICAL_STEPS,
    STEP_TIER,
    pasos_bloqueantes_fallidos,
    step_tier,
)
from scheduler.run_update import _apply_step_failures

# Informan sobre el sistema, entregan algo opcional o dejan su trabajo en una cola que
# recoge la pasada siguiente. Su fallo notifica por email, pero no pone el job en rojo.
PASOS_ADVISORY = {
    "empresas_dudosas_resolve",
    "llm_consenso",
    "tecnologias_auto",
    # Si el registro del CCN no responde, se queda la lectura anterior.
    "registro_ens",
    # Quita etiquetas que sobran: las que no mire hoy las mira mañana.
    "sap_sin_mencion",
    "organos_resolve",
    "duplicados_revision",
    "organos_revision",
    "reportes_dato",
    "informes_programados",
    # La organización que no se guarde hoy sigue pendiente mañana.
    "previsto_mensual",
    "event_dispatch",
    "llm_models_canary",
    # Si falta el artefacto del clasificador SAP, quien se pone en rojo es `ml_scoring`.
    "model_artifacts_canary",
    # Solo encola. Si deja de hacerse, lo dice el healthcheck (`auditoria_sin_verificar`).
    "custodia",
    "anomaly_checks",
    # Mide la paridad de `follows` (ADR-031 §B) y no repara nada: lo que bloquea es la
    # migración, y eso lo decide `cambios_solos` con la serie.
    "follows_paridad",
    # Elige de qué columnas se lee, y las dos se siguen escribiendo.
    "cambios_solos",
    "cartera_avisos",
    "documentacion_avisos",
    "drift_checks",
    # Una entrega sin reintentar sigue `pending`; el fallo de `dlq_retry`, en cambio,
    # deja el corpus incompleto.
    "webhook_reintentos",
    "dlq_agotadas",
    "llm_tech_labeling",
}

PASOS_BLOQUEANTES = {
    "ml_scoring",
    "ml_tecnologias",
    "tech_signal_merge",
    "kpi_precompute",
    "aggregates_precompute",
    "watchlist_notify",
    "digests",
    "dlq_retry",
    "retention_cleanup",
}


def test_el_reparto_de_severidad_es_el_declarado() -> None:
    """Todo paso canónico declara tier, y cambiar uno exige tocar este test a propósito."""
    assert {n for n, tier in STEP_TIER.items() if tier == "advisory"} == PASOS_ADVISORY
    assert {n for n, tier in STEP_TIER.items() if tier == "bloqueante"} == PASOS_BLOQUEANTES
    assert set(STEP_TIER) == set(CANONICAL_STEPS)


def test_step_tier_no_inventa_severidad_para_un_paso_desconocido() -> None:
    with pytest.raises(RuntimeError, match="sin tier declarado"):
        step_tier("un_paso_que_nadie_declaró")


def test_un_paso_sin_tier_no_se_ejecuta() -> None:
    """Un default sería decidir por omisión si el job puede salir rojo."""
    with (
        patch.object(pipeline_cierre, "CANONICAL_STEPS", ["ml_scoring", "paso_sin_tier"]),
        patch.object(pipeline_pasos_impl, "_run_ml_scoring", MagicMock()),
        patch.object(pipeline_pasos_impl, "_run_paso_sin_tier", MagicMock(), create=True),
        pytest.raises(RuntimeError, match="sin tier declarado"),
    ):
        pipeline_cierre._run_post_ingestion_steps()


def _cierre_con(paso: str, **mock: object) -> tuple[dict[str, str], MagicMock]:
    """Resumen de un cierre con todos los pasos doblados y ``paso`` como se indique."""
    dobles = {f"_run_{nombre}": MagicMock() for nombre in CANONICAL_STEPS}
    dobles[f"_run_{paso}"] = MagicMock(**mock)
    with (
        patch.multiple(pipeline_pasos_impl, **dobles),
        patch.object(pipeline_cierre, "_notify_step_failure") as notificar,
    ):
        return pipeline_cierre._run_post_ingestion_steps(), notificar


@pytest.mark.parametrize(
    ("paso", "bloqueantes"), [("llm_models_canary", []), ("kpi_precompute", ["kpi_precompute"])]
)
def test_un_fallo_se_ve_y_se_notifica_y_solo_el_bloqueante_cuenta(
    paso: str, bloqueantes: list[str]
) -> None:
    results, notificar = _cierre_con(paso, side_effect=RuntimeError("boom"))

    assert results[paso] == "error"
    notificar.assert_called_once()
    assert notificar.call_args[0][0] == paso
    assert pasos_bloqueantes_fallidos(results) == bloqueantes


def test_el_resumen_del_cierre_propaga_el_skipped_de_ml_scoring() -> None:
    results, _ = _cierre_con("ml_scoring", return_value="skipped")
    assert results["ml_scoring"] == "skipped"


def test_un_paso_desconocido_en_el_resumen_cuenta_como_bloqueante() -> None:
    """Si alguien mete un paso por fuera del contrato, su fallo se ve."""
    assert pasos_bloqueantes_fallidos({"paso_no_declarado": "error"}) == ["paso_no_declarado"]


@pytest.mark.parametrize(
    ("estados", "de_la_ingesta", "esperado"),
    [
        pytest.param({"llm_models_canary": "error"}, 0, 0, id="advisory"),
        pytest.param({"aggregates_precompute": "error"}, 0, 1, id="bloqueante"),
        # Fuera de su ventana, con el flag apagado o sin modelo: no es un fallo.
        pytest.param(
            dict.fromkeys(("retention_cleanup", "drift_checks", "ml_scoring"), "skipped"),
            0,
            0,
            id="skipped",
        ),
        pytest.param({}, 1, 1, id="el-de-la-ingesta-nunca-se-baja"),
    ],
)
def test_exit_code_del_proceso(estados: dict[str, str], de_la_ingesta: int, esperado: int) -> None:
    steps = dict.fromkeys(CANONICAL_STEPS, "ok") | estados
    assert _apply_step_failures({"steps": steps}, de_la_ingesta, MagicMock()) == esperado


@pytest.mark.parametrize(
    ("sin_modelo", "actualizadas", "estado"), [(True, 0, "skipped"), (False, 42, "ok")]
)
def test_ml_scoring_solo_reporta_ok_si_hay_modelo(
    sin_modelo: bool, actualizadas: int, estado: str
) -> None:
    with patch(
        "services.ml.classifier_training.precompute_ml_proba",
        return_value={"updated": actualizadas, "skipped_no_model": sin_modelo},
    ):
        assert pipeline_pasos_impl._run_ml_scoring() == estado


def test_ml_scoring_falla_si_la_version_activa_no_carga() -> None:
    resultado = {"updated": 0, "skipped_no_model": True, "averia": "la v3 activa no carga"}
    with (
        patch("services.ml.classifier_training.precompute_ml_proba", return_value=resultado),
        pytest.raises(RuntimeError, match="la v3 activa no carga"),
    ):
        pipeline_pasos_impl._run_ml_scoring()


# Sin ``raising=False`` a propósito: si el setting cambia de nombre, que rompa aquí.
@pytest.mark.parametrize("flag", [True, False])
def test_ml_tecnologias_reporta_skipped_sin_modelo_o_con_el_flag_apagado(
    monkeypatch: pytest.MonkeyPatch, flag: bool
) -> None:
    """Con el flag apagado ni pregunta por el modelo; el doble le devolvería un ``ok``."""
    monkeypatch.setattr(settings, "ML_TECH_ENABLED", flag)
    with patch(
        "services.ml.classifier_training.precompute_ml_tecnologias",
        return_value={"updated": 0, "scores_inserted": 0, "skipped_no_model": flag},
    ) as precompute:
        assert pipeline_pasos_impl._run_ml_tecnologias() == "skipped"

    assert [llamada.kwargs for llamada in precompute.call_args_list] == [{"force": False}] * flag
