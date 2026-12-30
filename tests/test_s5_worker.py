"""Worker de la cola, sus handlers y el plano declarado (plan v2, S5.3).

Los que llevan ``tmp_db`` ejercitan el bucle y el cierre contra Postgres.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI

from api.app import app, lifespan
from config import settings
from db.database import connect_read
from scheduler import worker as worker_mod
from scheduler.pipeline_cierre import _cierre_por_cola
from scheduler.pipeline_runs import CANONICAL_STEPS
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
        jobs.TIPO_EMBEDDINGS_EXPEDIENTE,
        jobs.TIPO_EXPORT_PDF,
        jobs.TIPO_DESPACHO_EVENTOS,
        jobs.TIPO_PUNTUACIONES_ACTA,
        jobs.TIPO_INDEXADO_ADJUNTO,
        jobs.TIPO_SOLICITUD_ACCESO,
        # Necesitan los secretos de Render (scheduler/custodia.py).
        jobs.TIPO_CUSTODIA,
        jobs.TIPO_EMITIR_CLAVE_SMOKE,
        jobs.TIPO_CERRAR_ROTACION_SMOKE,
        jobs.TIPO_AUDITAR_AUTOMATICAS,
    }


# ── El perfil worker no publica la API ───────────────────────────────────────


def test_el_perfil_worker_monta_solo_el_router_de_salud() -> None:
    """Sobre el código: ``api/app.py`` construye la app al importarse, y reimportarlo
    con otro ``APP_PROFILE`` contaminaría a los demás tests."""
    texto = (_RAIZ / "api/app.py").read_text(encoding="utf-8")
    assert '_ES_WORKER = settings.APP_PROFILE == "worker"' in texto
    # El router de salud va ANTES del guard: es el que sondea Render.
    assert texto.index("app.include_router(health_router") < texto.index("if not _ES_WORKER:")


def test_el_lifespan_arranca_y_para_el_consumidor_en_el_perfil_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "APP_PROFILE", "worker")

    async def _arrancar_y_parar() -> None:
        async with lifespan(FastAPI()):
            pass

    with (
        patch("api.app.init_db"),
        patch("db.database.close_pool"),
        patch("scheduler.worker.arrancar_en_hilo") as arrancar,
    ):
        asyncio.run(_arrancar_y_parar())
    arrancar.assert_called_once_with()
    arrancar.return_value.detener.assert_called_once_with()


# ── Handlers ─────────────────────────────────────────────────────────────────


def _job(job_id: int = 1, **payload: object) -> MagicMock:
    return MagicMock(id=job_id, payload=payload)


def test_el_handler_de_la_ficha_publica_el_recuento_al_terminar() -> None:
    """El de una ficha en ``failed`` está en ``test_unit_cola_reintentos_y_avisos.py``."""
    ficha = MagicMock(status="extracted", field_count=12, evidence_count=9, error_detail=None)
    with (
        patch("services.rag.fact_sheet.run_background_extraction") as extraer,
        patch("services.rag.fact_sheet.get_fact_sheet", return_value=ficha),
    ):
        resultado = worker_mod.ejecutar_ficha_pliego(_job(licitacion_id="EXP-1", model="m"))

    extraer.assert_called_once()
    assert resultado == {
        "licitacion_id": "EXP-1",
        "estado_ficha": "extracted",
        "campos": 12,
        "citas": 9,
    }


def test_el_handler_de_embeddings_no_falla_sin_el_extra_de_ml() -> None:
    """Reintentarlo tres veces no instalará sentence-transformers."""
    with patch("services.embeddings.embeddings_available", return_value=False):
        resultado = worker_mod.ejecutar_embeddings_expediente(_job(licitacion_id="EXP-1"))

    assert resultado == {"licitacion_id": "EXP-1", "documentos": 0, "chunks": 0}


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


def test_el_worker_solo_reclama_los_tipos_a_demanda(tmp_db) -> None:
    """ADR-012 en ejecución: el cierre de la pasada no es del worker."""
    jobs.enqueue(jobs.TIPO_PASO_PIPELINE, {"paso": "kpi_precompute"}, deduplicar=False)
    assert Worker(worker_id="w").procesar_tanda() == 0


def _encolar_ficha() -> int:
    return int(jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP", "model": "m"}))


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


# ── El cierre por cola (S5.4) contra la tabla real ───────────────────────────


@contextmanager
def _pasos(roto: str | None = None) -> Iterator[None]:
    """Sustituye los pasos canónicos; ``roto`` lanza."""
    dobles = {
        f"_run_{paso}": MagicMock(side_effect=RuntimeError("boom") if paso == roto else None)
        for paso in CANONICAL_STEPS
    }
    with patch.multiple("scheduler.pipeline_pasos_impl", **dobles):
        yield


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
