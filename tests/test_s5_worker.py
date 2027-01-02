"""Worker de la cola, sus handlers y el plano declarado (plan v2, S5.3).

Los que llevan ``tmp_db`` ejercitan el bucle y el cierre contra Postgres.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from fastapi import FastAPI

from api.app import _ESPERA_A_LA_COLA_S, app, lifespan
from config import settings
from db.database import connect_read
from scheduler import worker as worker_mod
from scheduler.pipeline_cierre import _cierre_por_cola
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_SKIPPED_DEP
from scheduler.worker import Worker
from scripts import check_job_parity
from services import jobs
from shared.cache import get_cache, reset_cache

_RAIZ = Path(__file__).resolve().parents[1]


# ── La cola a demanda tiene consumidor declarado y el checker lo exige ───────


def test_la_cola_a_demanda_la_consume_la_api() -> None:
    """Sin consumidor no la vacía nadie: desde el 2026-10-19 no hay worker dedicado
    (el plan free de Render lo hibernaba) y consume la API, por ADR-028 §G."""
    assert check_job_parity.plano_worker_declarado() is False
    assert check_job_parity.consumidor_de_la_cola() == "tenderflow-api (ADR-028 §G)"


def test_el_blueprint_no_apaga_el_consumidor_de_la_api() -> None:
    """``sync: false``, nunca un literal: un ``value: "0"`` dejaría la cola sin
    consumidor en el siguiente despliegue, sin que nadie lo decidiera."""
    texto = (_RAIZ / "render.yaml").read_text(encoding="utf-8")
    bloque = texto[texto.index("name: tenderflow-api") :].split("- type:")[0]
    assert "- key: JOBS_CONSUMIDOR_EN_API\n        sync: false" in bloque


@pytest.mark.parametrize(
    ("servicio", "variable", "valor", "consumidor"),
    [
        # Un literal que lo apaga cuenta como sin consumidor.
        ("tenderflow-api", "JOBS_CONSUMIDOR_EN_API", '"0"', ""),
        # Volver a tener worker es recrear su bloque: el checker lo reconoce.
        ("tenderflow-worker", "APP_PROFILE", "worker", "render.yaml (APP_PROFILE=worker)"),
    ],
)
def test_que_consumidor_lee_el_checker_en_el_blueprint(
    tmp_path: Path, servicio: str, variable: str, valor: str, consumidor: str
) -> None:
    render = tmp_path / "render.yaml"
    render.write_text(
        f"services:\n  - type: web\n    name: {servicio}\n    envVars:\n"
        f"      - key: {variable}\n        value: {valor}\n",
        encoding="utf-8",
    )
    with patch.object(check_job_parity, "_RENDER_YAML", render):
        assert check_job_parity.consumidor_de_la_cola() == consumidor


def test_check_job_parity_detecta_la_cola_sin_consumidor() -> None:
    with patch.object(check_job_parity, "consumidor_de_la_cola", return_value=""):
        _rows, problems = check_job_parity.check_cola()

    assert len(problems) == len(jobs.TIPOS_A_DEMANDA)
    assert all("sin consumidor" in p for p in problems)


def test_check_job_parity_detecta_un_handler_que_no_existe() -> None:
    roto = jobs.TipoJob(
        nombre="tipo_roto",
        handler="scheduler.worker:funcion_que_no_existe",
        clave_dedupe=None,
        descripcion="doble",
    )
    with patch("services.jobs.TIPOS_A_DEMANDA", {"tipo_roto": roto}):
        _rows, problems = check_job_parity.check_cola()

    assert any("no existe" in p for p in problems)


def test_los_tipos_programados_no_exigen_worker() -> None:
    """ADR-012: el cierre de la pasada consume su cola dentro del job de Actions."""
    rows, _problems = check_job_parity.check_cola()
    fila = next(r for r in rows if r["job"] == jobs.TIPO_PASO_PIPELINE)
    assert fila["plane"] == "pipeline"
    assert "Actions" in fila["cubierto_por"]
    # Si un tipo estuviera en los dos, el worker reclamaría trabajo del cierre.
    assert set(jobs.TIPOS_A_DEMANDA) & set(jobs.TIPOS_PROGRAMADOS) == set()


def test_los_tipos_a_demanda_son_los_declarados() -> None:
    assert set(jobs.TIPOS_A_DEMANDA) == {
        jobs.TIPO_FICHA_PLIEGO,
        jobs.TIPO_EXPORT_PDF,
        jobs.TIPO_DESPACHO_EVENTOS,
        jobs.TIPO_PUNTUACIONES_ACTA,
        jobs.TIPO_INDEXADO_ADJUNTO,
        jobs.TIPO_REVISION_DOCUMENTO,
        jobs.TIPO_SOLICITUD_ACCESO,
        jobs.TIPO_ACCESO_INVITADO,
        # Necesitan los secretos de Render (scheduler/custodia.py).
        jobs.TIPO_CUSTODIA,
        jobs.TIPO_EMITIR_CLAVE_SMOKE,
        jobs.TIPO_CERRAR_ROTACION_SMOKE,
        jobs.TIPO_AUDITAR_AUTOMATICAS,
        jobs.TIPO_RESUMEN_A_SU_HORA,
        jobs.TIPO_AVISOS_PUSH,
    }


# ── El perfil worker no publica la API ───────────────────────────────────────


def test_el_perfil_worker_monta_solo_el_router_de_salud(tmp_path: Path) -> None:
    """En un proceso aparte: ``api/app.py`` construye la app al importarse, y reimportarlo
    con otro ``APP_PROFILE`` contaminaría a los demás tests."""
    entorno = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    entorno |= {"PYTHONPATH": str(_RAIZ), "APP_PROFILE": "worker", "ENV": "dev"}
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            # Las rutas y no `openapi()`, que calla las de `include_in_schema=False` (`/metrics`).
            "import json; from api.app import app; from api.rutas import rutas_planas; "
            "print(json.dumps(sorted(r.plantilla for r in rutas_planas(app.routes))))",
        ],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert resultado.returncode == 0, resultado.stderr[-2000:]
    # La última línea: antes puede haber salido algún log.
    assert json.loads(resultado.stdout.splitlines()[-1]) == [
        "/",
        "/api/docs",
        "/api/openapi.json",
        "/api/redoc",
        "/api/v1/health",
        "/api/v1/health/live",
        "/api/v1/health/ready",
        "/docs/oauth2-redirect",
    ]


def test_el_lifespan_arranca_y_para_el_consumidor_en_el_perfil_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "APP_PROFILE", "worker")

    async def _arrancar_y_parar() -> None:
        async with lifespan(FastAPI()):
            arrancar.return_value.detener.assert_not_called()

    orden = MagicMock()
    with (
        patch("api.app.init_db"),
        patch("db.database.close_pool", orden.cerrar_pool),
        patch("scheduler.worker.arrancar_en_hilo") as arrancar,
        patch("scheduler.cron_plane.arrancar_en_hilo") as arrancar_cron,
    ):
        orden.attach_mock(arrancar.return_value, "worker")
        asyncio.run(_arrancar_y_parar())
    # Con el pool cerrado, el job a medias no podría ni terminar ni volver a la cola.
    assert orden.mock_calls == [
        call.worker.detener(),
        call.worker.esperar(_ESPERA_A_LA_COLA_S),
        call.cerrar_pool(),
    ]
    for hilo in (arrancar, arrancar_cron):
        hilo.assert_called_once_with()
        hilo.return_value.detener.assert_called_once_with()


# ── Handlers ─────────────────────────────────────────────────────────────────


def _job(job_id: int = 1, **payload: object) -> MagicMock:
    return MagicMock(id=job_id, payload=payload, intentos=1)


@pytest.mark.parametrize(("antes", "conservada"), [(None, False), ("ayer", False), ("hoy", True)])
def test_el_handler_de_la_ficha_publica_el_recuento_al_terminar(
    antes: str | None, conservada: bool
) -> None:
    """Y si no la mejoró, lo dice: sin eso «Reprocesar» parecía haber funcionado.

    El de una ficha en ``failed`` está en ``test_unit_cola_reintentos_y_avisos.py``.
    """
    ficha = MagicMock(
        status="extracted", field_count=12, evidence_count=9, error_detail=None, updated_at="hoy"
    )
    previa = antes and MagicMock(updated_at=antes)
    with (
        patch("services.rag.fact_sheet.run_background_extraction") as extraer,
        patch("services.rag.fact_sheet.get_fact_sheet", side_effect=[previa, ficha]),
    ):
        resultado = worker_mod.ejecutar_ficha_pliego(_job(licitacion_id="EXP-1", model="m"))

    extraer.assert_called_once()
    assert resultado == {
        "licitacion_id": "EXP-1",
        "estado_ficha": "extracted",
        "campos": 12,
        "citas": 9,
        "conservada": conservada,
    }


def test_el_handler_del_export_guarda_el_pdf_bajo_la_clave_del_job() -> None:
    """Las dos puntas del cable (worker escribe, API lee) viven en services/jobs."""
    reset_cache(jobs.CACHE_EXPORTS)
    with patch("services.exports.build_pdf_export", return_value=(b"%PDF-falso", 42)):
        resultado = worker_mod.ejecutar_export_pdf(_job(7, limit=20000))

    assert resultado == {
        "filas": 42,
        "bytes": len(b"%PDF-falso"),
        "descarga": "/api/v1/exports/descargas/7",
    }
    assert get_cache(jobs.CACHE_EXPORTS).get(jobs.clave_cache_export(7)) == b"%PDF-falso"
    # Y esa descarga es una ruta de la app: ``/exports/download?job_id=N`` también
    # existía, e ignoraba ``job_id`` (issue #50): daba un 200 con otro PDF.
    assert jobs.RUTA_DESCARGA_EXPORT in app.openapi()["paths"]


# ── El bucle ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("detenido", [False, True])
def test_una_tanda_vacia_no_hace_nada_y_el_worker_detenido_no_reclama(detenido: bool) -> None:
    worker = Worker(worker_id="w")
    if detenido:
        worker.detener()
    with patch("scheduler.worker.procesar_uno", return_value=None) as procesar:
        assert worker.procesar_tanda() == 0
    assert procesar.call_count == (0 if detenido else 1)


def test_una_caida_de_la_cola_no_mata_el_bucle() -> None:
    """Muerto el bucle, Render vería sano un servicio que ya no consume la cola."""
    worker = Worker(worker_id="w")

    def _tanda(**_: object) -> int:
        if procesar.call_count == 1:
            raise ConnectionError("BD caída")
        worker.detener()
        return 0

    with (
        patch("scheduler.worker.reclamar_caducados"),
        patch.object(worker._parar, "wait") as esperar,
        patch.object(worker, "procesar_tanda", side_effect=_tanda) as procesar,
    ):
        worker.run_forever()

    assert procesar.call_args_list == [call(maximo=10, worker_id="w")] * 2
    # Tras el fallo espera al siguiente ciclo: no martillea una base caída.
    assert esperar.call_args_list == [call(worker.poll_segundos)] * 2


def test_el_worker_solo_reclama_los_tipos_a_demanda(tmp_db) -> None:
    """ADR-012 en ejecución: el cierre de la pasada no es del worker."""
    jobs.enqueue(jobs.TIPO_PASO_PIPELINE, {"paso": "kpi_precompute"}, deduplicar=False)
    assert Worker(worker_id="w").procesar_tanda() == 0


def _encolar_ficha(licitacion_id: str = "EXP") -> int:
    datos = {"licitacion_id": licitacion_id, "model": "m"}
    return int(jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, datos))


def test_un_handler_roto_deja_el_error_en_la_fila_y_no_tumba_el_bucle(tmp_db) -> None:
    job_id = _encolar_ficha()
    caido = RuntimeError("proveedor caído")
    with patch("scheduler.worker.ejecutar_ficha_pliego", side_effect=caido):
        assert Worker(worker_id="w").procesar_tanda() == 1

    job = jobs.obtener(job_id)
    assert job.estado == "pending"  # primer intento: reintenta con backoff
    assert "proveedor caído" in job.error_detail


def test_un_despliegue_a_mitad_no_pierde_el_trabajo(tmp_db) -> None:
    """El primer worker reclama y "muere" sin cerrar el job (un SIGKILL de Render): la
    barrida de caducados lo devuelve a la cola y el segundo lo termina."""
    job_id = _encolar_ficha()
    assert jobs.claim("worker-viejo:1").id == job_id
    # Con TTL 0 la barrida ve el lock caducado sin tener que dormir.
    assert jobs.reclamar_caducados(ttl_segundos=0) == ([job_id], [])

    hecho = {"licitacion_id": "EXP", "estado_ficha": "extracted"}
    with patch("scheduler.worker.ejecutar_ficha_pliego", return_value=hecho):
        assert Worker(worker_id="worker-nuevo:2").procesar_tanda() == 1

    final = jobs.obtener(job_id)
    assert (final.estado, final.resultado) == ("done", hecho)


@contextmanager
def _parando_a_medias(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Worker, threading.Event]]:
    """Un consumidor al que se manda parar con una ficha a medias; el evento la deja acabar."""
    monkeypatch.setenv("JOBS_CONSUMIDORES", "1")
    empezado, seguir = threading.Event(), threading.Event()

    def _extraer(_job: object) -> dict[str, str]:
        empezado.set()
        seguir.wait(10)
        return {"estado_ficha": "extracted"}

    with patch("scheduler.worker.ejecutar_ficha_pliego", side_effect=_extraer):
        worker = worker_mod.arrancar_en_hilo()
        try:
            assert empezado.wait(10)
            worker.detener()
            yield worker, seguir
        finally:
            seguir.set()
            worker.esperar(10)


def test_la_parada_espera_al_job_que_esta_acabando(tmp_db, monkeypatch) -> None:
    job_id = _encolar_ficha()
    with _parando_a_medias(monkeypatch) as (worker, seguir):
        threading.Timer(0.2, seguir.set).start()
        worker.esperar(10)
        assert jobs.obtener(job_id).estado == "done"


def test_la_parada_devuelve_a_la_cola_lo_que_no_da_tiempo_a_acabar(tmp_db, monkeypatch) -> None:
    """Vuelve al momento, y el cierre tardío del cortado no pisa al que lo retoma."""
    de_otra_instancia = _encolar_ficha("EXP-OTRA")
    assert jobs.claim("otra-instancia:1").id == de_otra_instancia
    job_id = _encolar_ficha()
    with _parando_a_medias(monkeypatch) as (worker, _seguir):
        worker.esperar(0.1)
        assert jobs.obtener(de_otra_instancia).estado == "running"
        retomado = jobs.claim("instancia-nueva:1")
        # El intento cortado cuenta: `solicitud_acceso` reenvía el aviso si es un reintento.
        assert (retomado.id, retomado.intentos) == (job_id, 2)

    job = jobs.obtener(job_id)
    assert (job.estado, job.locked_by) == ("running", "instancia-nueva:1")


def test_la_parada_cierra_el_job_que_gasta_su_ultimo_intento(tmp_db, monkeypatch) -> None:
    """Un job que no acaba nunca no puede volver a la cola en cada despliegue."""
    monkeypatch.setenv("JOBS_MAX_INTENTOS", "1")
    job_id = _encolar_ficha()
    with _parando_a_medias(monkeypatch) as (worker, _seguir):
        worker.esperar(0.1)
        assert jobs.obtener(job_id).estado == "failed"


def test_una_bd_caida_al_parar_no_impide_cerrar() -> None:
    seguir = threading.Event()
    worker = Worker(worker_id="w")
    hilo = threading.Thread(target=seguir.wait, args=(10,), daemon=True)
    hilo.start()
    worker.hilos["w"] = hilo
    with patch("scheduler.worker.reclamar_caducados", side_effect=ConnectionError("BD caída")):
        worker.esperar(0)
    seguir.set()


# ── El cierre por cola (S5.4) contra la tabla real ───────────────────────────


@contextmanager
def _pasos(roto: str | None = None) -> Iterator[dict[str, MagicMock]]:
    """Sustituye los pasos canónicos; ``roto`` lanza."""
    dobles = {
        f"_run_{paso}": MagicMock(side_effect=RuntimeError("boom") if paso == roto else None)
        for paso in CANONICAL_STEPS
    }
    with patch.multiple("scheduler.pipeline_pasos_impl", **dobles):
        yield dobles


def _jobs_por_estado() -> dict[str, int]:
    with connect_read() as c:
        return dict(
            tuple(f)
            for f in c.execute("SELECT estado, COUNT(*) FROM jobs GROUP BY estado").fetchall()
        )


def test_el_cierre_por_cola_deja_una_fila_por_paso(tmp_db) -> None:
    with _pasos():
        assert _cierre_por_cola(lane="daily") == dict.fromkeys(CANONICAL_STEPS, "ok")
    assert _jobs_por_estado() == {"done": len(CANONICAL_STEPS)}


def test_el_cierre_avisa_de_los_restos_de_una_pasada_que_murio(tmp_db) -> None:
    """Actions mata el step del cierre por timeout: la pasada siguiente lo dice."""

    def _encolar(paso: str) -> None:
        jobs.enqueue(jobs.TIPO_PASO_PIPELINE, {"paso": paso, "lane": "daily"}, deduplicar=False)

    # El cierre viejo dejó `dlq_retry` a medias (reclamado, lock caducado) y
    # `drift_checks` sin empezar.
    _encolar("dlq_retry")
    assert jobs.claim("pipeline_cierre", tipos=(jobs.TIPO_PASO_PIPELINE,)) is not None
    jobs.reclamar_caducados(ttl_segundos=0)
    _encolar("drift_checks")

    with _pasos(), patch("scheduler.pipeline_cierre._avisar_cierre_interrumpido") as avisar:
        assert set(_cierre_por_cola(lane="daily")) == set(CANONICAL_STEPS)

    avisar.assert_called_once_with(["dlq_retry", "drift_checks"], ["dlq_retry"])


def test_el_cierre_por_cola_no_reintenta_un_paso_roto(tmp_db) -> None:
    """Reintentar con backoff se comería la ventana de 55 min del job."""
    with _pasos("kpi_precompute"), patch("scheduler.pipeline_cierre._notify_step_failure"):
        resultados = _cierre_por_cola(lane="daily")

    assert resultados["kpi_precompute"] == "error"
    assert resultados["watchlist_notify"] == "ok"
    assert _jobs_por_estado()["failed"] == 1


def test_el_cierre_por_cola_mide_cada_paso_desde_que_lo_reclamo(tmp_db) -> None:
    """Desde el último latido, un paso de 399 s quedaba en 98."""
    with (
        _pasos("kpi_precompute"),
        patch("scheduler.pipeline_cierre._notify_step_failure"),
        patch("services.jobs._medir_cierre", return_value={}) as medir,
    ):
        _cierre_por_cola(lane="daily")

    assert [c.args[1] for c in medir.call_args_list].count("failed") == 1
    assert len(medir.call_args_list) == len(CANONICAL_STEPS)
    assert all(c.args[2] == c.args[0]["locked_at"] for c in medir.call_args_list)


def test_el_cierre_por_cola_salta_lo_que_depende_de_un_paso_roto(tmp_db) -> None:
    """Sin las reglas evaluadas no sale el digest, y avisa solo el paso que falló."""
    with (
        _pasos("watchlist_notify") as dobles,
        patch("scheduler.pipeline_cierre._notify_step_failure") as avisar,
    ):
        resultados = _cierre_por_cola(lane="daily")

    assert resultados["digests"] == STEP_SKIPPED_DEP
    dobles["_run_digests"].assert_not_called()
    assert [c.args[0] for c in avisar.call_args_list] == ["watchlist_notify"]


def test_en_la_cola_los_avisos_sin_salir_no_dejan_sin_resumen(tmp_db) -> None:
    """El motivo queda en la fila del paso, que es lo que enseña Ejecuciones."""
    with _pasos() as dobles, patch("scheduler.pipeline_cierre._notify_step_failure"):
        dobles["_run_event_dispatch"].side_effect = EnvioDeCorreoFallido(3, "avisos")
        resultados = _cierre_por_cola(lane="daily")

    assert (resultados["event_dispatch"], resultados["digests"]) == ("error_correo", "ok")
    with connect_read() as c:
        (error,) = c.execute("SELECT error_detail FROM jobs WHERE estado = 'failed'").fetchone()
    assert "no salió ningún correo (avisos)" in error
