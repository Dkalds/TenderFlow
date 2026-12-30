"""Ops › Ejecuciones: qué pasó con cada paso del cierre y con la cola de trabajo.

La composición del resumen va sin BD; las consultas agregadas de ``JobsRepository``,
con ella: el ``DISTINCT ON`` y los ``FILTER`` sobre el JSON son del motor.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import api.routes.admin_ejecuciones as ruta_mod
from services.jobs import (
    TIPO_FICHA_PLIEGO,
    TIPO_PASO_PIPELINE,
    ack,
    claim,
    enqueue,
    fail,
)

AHORA = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


def _fila_paso(paso: str, estado: str = "done", resultado: str = "ok", **extra: Any) -> dict:
    return {
        "paso": paso,
        "estado": estado,
        "resultado": resultado,
        "ultima_ejecucion": AHORA - timedelta(hours=1),
        "ultima_ok": None,
        "ultimo_fallo": None,
        "ultimo_error": None,
        "fallos": 0,
        "ejecuciones": 1,
        **extra,
    }


def _componer(*filas: dict[str, Any], trabajos: list[dict[str, Any]] | None = None):
    return ruta_mod.componer_resumen(
        list(filas),
        trabajos or [],
        pasos_canonicos=["ml_scoring", "kpi_precompute", "digests"],
        tiers={"ml_scoring": "bloqueante", "kpi_precompute": "bloqueante", "digests": "advisory"},
        ventana_dias=7,
        horizonte_dias=90,
        ahora=AHORA,
    )


# ── Composición (sin BD) ────────────────────────────────────────────────────


def test_los_pasos_salen_en_el_orden_del_cierre_y_no_en_el_de_la_consulta():
    res = _componer(*(_fila_paso(p) for p in ("kpi_precompute", "digests", "ml_scoring")))
    assert [(p.paso, p.tier) for p in res.pasos] == [
        ("ml_scoring", "bloqueante"),
        ("kpi_precompute", "bloqueante"),
        ("digests", "advisory"),
    ]


def test_un_paso_canonico_sin_filas_se_dice_y_no_desaparece():
    """«No salió en el informe» no puede significar «no pasó nada»."""
    digests = _componer(_fila_paso("ml_scoring")).pasos[-1]

    assert digests.paso == "digests"
    assert digests.ultimo_estado == "sin_ejecuciones"
    assert digests.ultima_ejecucion is None
    assert digests.ejecuciones == 0


@pytest.mark.parametrize(
    ("estado", "resultado", "publico", "en_error"),
    [
        ("failed", "", "error", 1),
        # Omitir no es fallar: no enciende el contador de la pestaña.
        ("done", "skipped_por_dependencia", "omitido_por_dependencia", 0),
        ("done", "skipped", "omitido", 0),
        # El camino en línea del cierre no escribe `resultado_json`.
        ("done", "", "ok", 0),
    ],
)
def test_cada_estado_de_la_cola_se_traduce_a_uno_publico(estado, resultado, publico, en_error):
    res = _componer(_fila_paso("ml_scoring", estado, resultado))
    assert res.pasos[0].ultimo_estado == publico
    assert res.pasos_en_error == en_error


def test_un_paso_retirado_del_cierre_se_conserva_al_final_sin_tier():
    res = _componer(_fila_paso("paso_retirado", "failed"), _fila_paso("ml_scoring"))

    retirado = res.pasos[-1]
    assert (retirado.paso, retirado.tier) == ("paso_retirado", None)
    assert retirado.ultimo_estado == "error"
    # Ya no puede volver a correr: contarlo dejaría el aviso encendido 90 días.
    assert res.pasos_en_error == 0


def test_las_fechas_viajan_en_iso_y_el_error_se_recorta():
    fallo = AHORA - timedelta(days=2)
    res = _componer(
        _fila_paso(
            "ml_scoring",
            "failed",
            ultimo_fallo=fallo,
            ultimo_error="RuntimeError: " + "x" * 900,
            fallos=3,
            ejecuciones=5,
        )
    )
    paso = res.pasos[0]
    assert paso.ultimo_fallo == fallo.isoformat()
    assert paso.ultimo_error is not None and len(paso.ultimo_error) <= 500
    assert (paso.fallos, paso.ejecuciones) == (3, 5)
    assert res.generado_at == AHORA.isoformat()
    assert (res.ventana_dias, res.horizonte_dias) == (7, 90)


def test_los_trabajos_a_demanda_se_mapean_tal_cual():
    trabajo = {
        "tipo": "ficha_pliego",
        "pendientes": 1,
        "en_curso": 0,
        "fallidos": 4,
        "hechos": 20,
        "ultimo_error": "RuntimeError: sin pliego",
    }
    [mapeado] = _componer(trabajos=[{**trabajo, "ultimo_fallo": AHORA}]).trabajos
    assert mapeado.model_dump(include=set(trabajo)) == trabajo


def test_la_ruta_exige_admin():
    from api.routes.dual_auth import require_admin

    [ruta] = ruta_mod.router.routes
    assert require_admin in {d.call for d in ruta.dependant.dependencies}


def test_la_ruta_pide_al_repositorio_la_ventana_y_el_horizonte(monkeypatch):
    from scheduler.pipeline_runs import CANONICAL_STEPS

    pedido: dict[str, Any] = {}

    class _Repo:
        def resumen_por_paso(self, **kw: Any) -> list[dict[str, Any]]:
            pedido["pasos"] = kw
            return [_fila_paso("ml_scoring")]

        def resumen_por_tipo(self, **kw: Any) -> list[dict[str, Any]]:
            pedido["trabajos"] = kw
            return []

    monkeypatch.setattr(ruta_mod, "JobsRepository", _Repo)
    res = asyncio.run(ruta_mod.resumen_ejecuciones(dias=3, _admin={}))

    assert res.ventana_dias == 3
    pasos = pedido["pasos"]
    assert pasos["tipo"] == "paso_pipeline"
    assert pedido["trabajos"]["excluir_tipo"] == "paso_pipeline"
    assert pasos["hasta"] - pasos["desde"] == timedelta(days=3)
    # El horizonte acota el recorrido de la tabla.
    assert pasos["hasta"] - pasos["horizonte"] == timedelta(days=90)
    assert [p.paso for p in res.pasos] == CANONICAL_STEPS


# ── Consultas (con BD) ──────────────────────────────────────────────────────


def _correr_paso(
    paso: str,
    *,
    hace: timedelta = timedelta(0),
    resultado: str | None = None,
    error: str | None = None,
) -> None:
    from db.connection import connect

    job_id = enqueue(TIPO_PASO_PIPELINE, {"paso": paso, "lane": "bulk"}, deduplicar=False)
    job = claim("cierre-test", tipos=(TIPO_PASO_PIPELINE,))
    assert job is not None and job.id == job_id
    if error is not None:
        fail(job_id, error, intentos=job.intentos, terminal=True)
    else:
        ack(job_id, {"paso": paso, "estado": resultado})
    with connect() as c:
        c.execute(
            "UPDATE jobs SET updated_at = %s WHERE id = %s", (datetime.now(UTC) - hace, job_id)
        )


def _ventana() -> dict[str, datetime]:
    ahora = datetime.now(UTC) + timedelta(minutes=1)
    return {
        "desde": ahora - timedelta(days=7),
        "horizonte": ahora - timedelta(days=90),
        "hasta": ahora,
    }


def _resumen_pasos() -> dict[str, dict[str, Any]]:
    from db.repositories.jobs import JobsRepository

    filas = JobsRepository().resumen_por_paso(
        tipo=TIPO_PASO_PIPELINE,
        resultado_ok="ok",
        ignorar_resultados=("descartado_pasada_anterior",),
        **_ventana(),
    )
    return {str(f["paso"]): f for f in filas}


def test_resumen_por_paso_da_la_ultima_ejecucion_y_los_fallos_de_la_ventana(tmp_db):
    _correr_paso("ml_scoring", hace=timedelta(days=20), error="RuntimeError: antiguo")
    _correr_paso("ml_scoring", hace=timedelta(days=3), resultado="ok")
    _correr_paso("ml_scoring", hace=timedelta(hours=2), error="ModelArtifactMismatch: v2")

    fila = _resumen_pasos()["ml_scoring"]

    assert fila["estado"] == "failed"
    assert fila["ultimo_error"] == "ModelArtifactMismatch: v2"
    assert fila["ultima_ok"] is not None and fila["ultimo_fallo"] is not None
    assert fila["ultima_ok"] < fila["ultimo_fallo"]
    # El fallo de hace 20 días está en el horizonte pero no en la ventana: no cuenta.
    assert int(fila["fallos"]) == 1
    assert int(fila["ejecuciones"]) == 2


def test_resumen_por_paso_ignora_los_restos_de_una_pasada_anterior(tmp_db):
    """Un job descartado no es una ejecución: no puede tapar el fallo real."""
    _correr_paso("digests", hace=timedelta(hours=5), error="RuntimeError: smtp")
    _correr_paso("digests", hace=timedelta(hours=1), resultado="descartado_pasada_anterior")

    fila = _resumen_pasos()["digests"]

    assert fila["estado"] == "failed"
    assert int(fila["ejecuciones"]) == 1


def test_resumen_por_paso_distingue_lo_omitido_y_no_pasa_del_horizonte(tmp_db):
    _correr_paso("drift_checks", resultado="skipped")
    _correr_paso("kpi_precompute", hace=timedelta(days=120), resultado="ok")

    resumen = _resumen_pasos()

    assert "kpi_precompute" not in resumen
    omitido = resumen["drift_checks"]
    assert (omitido["estado"], omitido["resultado"]) == ("done", "skipped")
    assert omitido["ultima_ok"] is None
    # Un paso que decidió no correr no es una ejecución de la que medir fallos.
    assert int(omitido["ejecuciones"]) == 0


def test_resumen_por_tipo_cuenta_la_cola_a_demanda_sin_los_pasos(tmp_db):
    from db.repositories.jobs import JobsRepository

    _correr_paso("ml_scoring", resultado="ok")
    roto = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-1"})
    job = claim("worker-test")
    assert job is not None and job.id == roto
    fail(roto, "RuntimeError: sin pliego", intentos=job.intentos, terminal=True)
    enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-2"})

    [fila] = JobsRepository().resumen_por_tipo(excluir_tipo=TIPO_PASO_PIPELINE, **_ventana())

    assert fila["tipo"] == TIPO_FICHA_PLIEGO
    assert [int(fila[c]) for c in ("pendientes", "en_curso", "fallidos", "hechos")] == [1, 0, 1, 0]
    assert fila["ultimo_error"] == "RuntimeError: sin pliego"
