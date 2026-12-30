"""Worker de la cola, sus handlers y el plano declarado (plan v2, S5.3).

La mayoría son unitarios: comprueban declaraciones (render.yaml, el registro de
tipos, el perfil de la app) y handlers con dobles. Los que llevan ``tmp_db``
ejercitan el bucle contra Postgres y son de integración.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_job_parity

from services.jobs import (
    TIPO_AUDITAR_AUTOMATICAS,
    TIPO_CERRAR_ROTACION_SMOKE,
    TIPO_CUSTODIA,
    TIPO_DESPACHO_EVENTOS,
    TIPO_EMITIR_CLAVE_SMOKE,
    TIPO_EXPORT_PDF,
    TIPO_FICHA_PLIEGO,
    TIPO_INDEXADO_ADJUNTO,
    TIPO_PASO_PIPELINE,
    TIPO_PUNTUACIONES_ACTA,
    TIPO_SOLICITUD_ACCESO,
    TIPOS_A_DEMANDA,
    TIPOS_PROGRAMADOS,
    Job,
)

_RAIZ = Path(__file__).resolve().parents[1]


def _job(tipo: str, payload: dict[str, object], *, job_id: int = 1) -> Job:
    from datetime import UTC, datetime

    ahora = datetime.now(UTC)
    return Job(
        id=job_id,
        tipo=tipo,
        payload=payload,
        organization_id=None,
        estado="running",
        intentos=1,
        run_after=ahora,
        locked_by="test",
        locked_at=ahora,
        resultado=None,
        error_detail=None,
        created_at=ahora,
        updated_at=ahora,
    )


# ---------------------------------------------------------------------------
# La cola a demanda tiene consumidor declarado y el checker lo exige
# ---------------------------------------------------------------------------


def test_la_cola_a_demanda_la_consume_la_api() -> None:
    """Sin consumidor, la cola a demanda no la vacía nadie en producción.

    Desde el 2026-10-19 no hay ``tenderflow-worker`` (el plan free de Render lo
    hibernaba): el consumidor es la API, por ADR-028 §G.
    """
    assert check_job_parity.plano_worker_declarado() is False
    assert check_job_parity.consumidor_de_la_cola() == "tenderflow-api (ADR-028 §G)"


def test_el_blueprint_no_apaga_el_consumidor_de_la_api() -> None:
    """``JOBS_CONSUMIDOR_EN_API`` va ``sync: false``, nunca con un literal.

    Un ``value: "0"`` en ``tenderflow-api`` dejaría la cola sin consumidor en
    el siguiente despliegue del Blueprint, sin que nadie lo decidiera.
    """
    texto = (_RAIZ / "render.yaml").read_text(encoding="utf-8")
    bloque = texto[texto.index("name: tenderflow-api") :]
    bloque = bloque[: bloque.index("- type:")] if "- type:" in bloque else bloque

    assert "- key: JOBS_CONSUMIDOR_EN_API\n        sync: false" in bloque


def test_check_job_parity_detecta_la_cola_sin_consumidor() -> None:
    """El valor de un checker está en que falle cuando debe."""
    with patch.object(check_job_parity, "consumidor_de_la_cola", return_value=""):
        _rows, problems = check_job_parity.check_cola()

    assert len(problems) == len(TIPOS_A_DEMANDA)
    assert all("sin consumidor" in p for p in problems)


def test_un_literal_que_apaga_el_consumidor_de_la_api_cuenta_como_sin_consumidor(
    tmp_path: Path,
) -> None:
    render = tmp_path / "render.yaml"
    render.write_text(
        "services:\n  - type: web\n    name: tenderflow-api\n    envVars:\n"
        '      - key: JOBS_CONSUMIDOR_EN_API\n        value: "0"\n',
        encoding="utf-8",
    )
    with patch.object(check_job_parity, "_RENDER_YAML", render):
        assert check_job_parity.consumidor_de_la_cola() == ""


def test_el_worker_declarado_sigue_contando_como_consumidor(tmp_path: Path) -> None:
    """Volver a tener worker es recrear su bloque: el checker lo reconoce."""
    render = tmp_path / "render.yaml"
    render.write_text(
        "services:\n  - type: web\n    name: tenderflow-worker\n    envVars:\n"
        "      - key: APP_PROFILE\n        value: worker\n",
        encoding="utf-8",
    )
    with patch.object(check_job_parity, "_RENDER_YAML", render):
        assert check_job_parity.consumidor_de_la_cola() == "render.yaml (APP_PROFILE=worker)"


def test_check_job_parity_detecta_un_handler_que_no_existe() -> None:
    from services.jobs import TipoJob

    roto = {
        "tipo_roto": TipoJob(
            nombre="tipo_roto",
            handler="scheduler.worker:funcion_que_no_existe",
            clave_dedupe=None,
            descripcion="doble",
        )
    }
    with patch("services.jobs.TIPOS_A_DEMANDA", roto):
        _rows, problems = check_job_parity.check_cola()

    assert any("no existe" in p for p in problems)


def test_los_tipos_programados_no_exigen_worker() -> None:
    """ADR-012: el cierre de la pasada consume su cola dentro del job de Actions."""
    rows, _problems = check_job_parity.check_cola()
    fila = next(r for r in rows if r["job"] == TIPO_PASO_PIPELINE)
    assert fila["plane"] == "pipeline"
    assert "Actions" in fila["cubierto_por"]


def test_los_tipos_a_demanda_y_los_programados_no_se_solapan() -> None:
    """Si un tipo estuviera en los dos, el worker reclamaría trabajo del cierre."""
    assert set(TIPOS_A_DEMANDA) & set(TIPOS_PROGRAMADOS) == set()


def test_los_tipos_a_demanda_son_los_declarados() -> None:
    # Más el despacho del outbox a demanda (ADR-027 §C): una mutación que
    # escribe un evento que alguien espera ya pide una pasada sin esperar al
    # cierre de la siguiente ingesta. Y la lectura del acta de la mesa, que el
    # cierre de la pasada encola por expediente y consume la misma cola. Y el
    # indexado de un adjunto que su organización permitió citar (ADR-040). Y la
    # revisión de una solicitud de acceso, que encola el formulario público
    # (RFC 2026-12-26-conceder-acceso-automatico). Y lo que necesita los secretos
    # de Render: la custodia diaria y la emisión de la clave del smoke
    # (scheduler/custodia.py).
    assert set(TIPOS_A_DEMANDA) == {
        TIPO_FICHA_PLIEGO,
        TIPO_EXPORT_PDF,
        TIPO_DESPACHO_EVENTOS,
        TIPO_PUNTUACIONES_ACTA,
        TIPO_INDEXADO_ADJUNTO,
        TIPO_SOLICITUD_ACCESO,
        TIPO_CUSTODIA,
        TIPO_EMITIR_CLAVE_SMOKE,
        TIPO_CERRAR_ROTACION_SMOKE,
        TIPO_AUDITAR_AUTOMATICAS,
    }


# ---------------------------------------------------------------------------
# El perfil worker no publica la API
# ---------------------------------------------------------------------------


def test_el_perfil_worker_monta_solo_el_router_de_salud(tmp_path: Path) -> None:
    """Es lo que hace que la URL pública del worker no sea otra copia de la API.

    En un proceso aparte: ``api/app.py`` construye la app al importarse y el
    módulo ya está cargado por el resto de la suite, así que reimportarlo con
    otro ``APP_PROFILE`` contaminaría a los demás tests.
    """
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
    import api.app as app_mod
    from config import settings

    monkeypatch.setattr(settings, "APP_PROFILE", "worker")

    async def _arrancar_y_parar() -> None:
        async with app_mod.lifespan(FastAPI()):
            arrancar.return_value.detener.assert_not_called()

    orden = MagicMock()
    with (
        patch.object(app_mod, "init_db"),
        patch("db.database.close_pool", orden.cerrar_pool),
        patch("scheduler.worker.arrancar_en_hilo") as arrancar,
        patch("scheduler.cron_plane.arrancar_en_hilo") as arrancar_cron,
    ):
        orden.attach_mock(arrancar.return_value, "worker")
        asyncio.run(_arrancar_y_parar())

    # Con el pool cerrado, el job a medias no podría ni terminar ni volver a la cola.
    assert orden.mock_calls == [
        call.worker.detener(),
        call.worker.esperar(app_mod._ESPERA_A_LA_COLA_S),
        call.cerrar_pool(),
    ]

    for hilo in (arrancar, arrancar_cron):
        hilo.assert_called_once_with()
        hilo.return_value.detener.assert_called_once_with()


def test_worker_es_valido_como_app_profile() -> None:
    from config.settings import Settings

    assert Settings(APP_PROFILE="worker", ENV="dev", DATABASE_URL="").APP_PROFILE == "worker"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def test_el_handler_de_la_ficha_lanza_si_la_extraccion_quedo_en_failed() -> None:
    """Lanzar es la forma de decirle a la cola «esto merece un reintento».

    ``run_background_extraction`` nunca lanza —persiste el estado y vuelve—, así
    que sin releer la fila el job se cerraría como ``done`` con la ficha rota.
    """
    from scheduler.worker import ejecutar_ficha_pliego

    ficha = MagicMock(status="failed", error_detail="sin páginas")
    with (
        patch("services.rag.fact_sheet.run_background_extraction") as extraer,
        patch("services.rag.fact_sheet.get_fact_sheet", return_value=ficha),
        pytest.raises(RuntimeError, match="sin páginas"),
    ):
        ejecutar_ficha_pliego(_job(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-1", "model": "m"}))

    extraer.assert_called_once()


@pytest.mark.parametrize(("antes", "conservada"), [(None, False), ("ayer", False), ("hoy", True)])
def test_el_handler_de_la_ficha_publica_el_recuento_al_terminar(
    antes: str | None, conservada: bool
) -> None:
    """Y si no la mejoró, lo dice: sin eso «Reprocesar» parecía haber funcionado."""
    from scheduler.worker import ejecutar_ficha_pliego

    ficha = MagicMock(
        status="extracted", field_count=12, evidence_count=9, error_detail=None, updated_at="hoy"
    )
    previa = None if antes is None else MagicMock(updated_at=antes)
    with (
        patch("services.rag.fact_sheet.run_background_extraction"),
        patch("services.rag.fact_sheet.get_fact_sheet", side_effect=[previa, ficha]),
    ):
        resultado = ejecutar_ficha_pliego(
            _job(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-1", "model": "m"})
        )

    assert resultado == {
        "licitacion_id": "EXP-1",
        "estado_ficha": "extracted",
        "campos": 12,
        "citas": 9,
        "conservada": conservada,
    }


def test_el_handler_del_export_guarda_el_pdf_bajo_la_clave_del_job() -> None:
    """Las dos puntas del cable (worker escribe, API lee) viven en services/jobs."""
    from scheduler.worker import ejecutar_export_pdf
    from services.jobs import CACHE_EXPORTS, clave_cache_export
    from shared.cache import get_cache, reset_cache

    reset_cache(CACHE_EXPORTS)
    with patch("services.exports.build_pdf_export", return_value=(b"%PDF-falso", 42)):
        resultado = ejecutar_export_pdf(_job(TIPO_EXPORT_PDF, {"limit": 20000}, job_id=7))

    assert resultado == {
        "filas": 42,
        "bytes": len(b"%PDF-falso"),
        "descarga": "/api/v1/exports/descargas/7",
    }
    assert get_cache(CACHE_EXPORTS).get(clave_cache_export(7)) == b"%PDF-falso"


def test_la_descarga_que_publica_el_worker_es_una_ruta_que_existe() -> None:
    """La URL del resultado tiene que resolver contra la app, no parecerlo.

    Es el fallo que este test caza: publicar
    ``/api/v1/exports/download?job_id=N``. Esa ruta EXISTE, así que un 404 no
    habría avisado — pero ignora ``job_id`` a propósito (issue #50), de modo que
    quien siguiera el enlace se habría descargado, con un 200 impecable, el PDF
    de los filtros por defecto en vez del que pidió.
    """
    from api.app import app
    from services.jobs import RUTA_DESCARGA_EXPORT, ruta_descarga_export

    plantillas = set(app.openapi()["paths"])
    assert RUTA_DESCARGA_EXPORT in plantillas, (
        f"el worker publica {RUTA_DESCARGA_EXPORT}, que no es ninguna ruta de la app"
    )
    # Y la URL concreta no lleva query: un parámetro de trabajo en `download`
    # es exactamente la forma que tenía el bug.
    assert "?" not in ruta_descarga_export(7)


# ---------------------------------------------------------------------------
# El bucle
# ---------------------------------------------------------------------------


def test_procesar_tanda_vacia_no_hace_nada() -> None:
    from scheduler.worker import Worker

    # Se parchea en `scheduler.worker` y no en `services.jobs`: el módulo importa
    # el símbolo al cargarse, así que parchear el origen no cambia la
    # referencia que el bucle ya tiene.
    with patch("scheduler.worker.procesar_uno", return_value=None) as procesar:
        assert Worker(worker_id="w").procesar_tanda() == 0
    procesar.assert_called_once()


def test_el_worker_detenido_no_reclama_mas() -> None:
    from scheduler.worker import Worker

    worker = Worker(worker_id="w")
    worker.detener()
    with patch("scheduler.worker.procesar_uno") as procesar:
        assert worker.procesar_tanda() == 0
    procesar.assert_not_called()


def test_una_caida_de_la_cola_no_mata_el_bucle() -> None:
    """Muerto el bucle, Render vería sano un servicio que ya no consume la cola."""
    from scheduler.worker import Worker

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
    from scheduler.worker import Worker
    from services.jobs import enqueue

    enqueue(TIPO_PASO_PIPELINE, {"paso": "kpi_precompute"}, deduplicar=False)
    assert Worker(worker_id="w").procesar_tanda() == 0


def test_un_handler_roto_deja_el_error_en_la_fila_y_no_tumba_el_bucle(tmp_db) -> None:
    """El contrato de ``procesar_uno``: un job roto no es un worker roto."""
    from scheduler.worker import Worker
    from services.jobs import enqueue, obtener

    job_id = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-BOOM", "model": "m"})
    with patch(
        "scheduler.worker.ejecutar_ficha_pliego", side_effect=RuntimeError("proveedor caído")
    ):
        assert Worker(worker_id="w").procesar_tanda() == 1

    job = obtener(job_id)
    assert job is not None
    assert job.estado == "pending"  # primer intento: reintenta con backoff
    assert "proveedor caído" in (job.error_detail or "")


def test_un_despliegue_a_mitad_no_pierde_el_trabajo(tmp_db) -> None:
    """Criterio de S5.3, simulando los dos procesos con dos worker_id.

    El primer worker reclama y "muere" sin cerrar el job (es lo que hace un
    SIGKILL de Render a mitad de una extracción). La barrida de caducados lo
    devuelve a la cola y el segundo lo termina.
    """
    from scheduler.worker import Worker
    from services.jobs import claim, enqueue, obtener, reclamar_caducados

    job_id = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-DEPLOY", "model": "m"})

    muerto = claim("worker-viejo:1")
    assert muerto is not None and muerto.id == job_id

    # El despliegue mata al proceso: nadie hace ack ni fail. Con TTL 0 la
    # barrida ve el lock caducado sin tener que dormir.
    assert reclamar_caducados(ttl_segundos=0) == ([job_id], [])

    with patch(
        "scheduler.worker.ejecutar_ficha_pliego",
        return_value={"licitacion_id": "EXP-DEPLOY", "estado_ficha": "extracted"},
    ):
        assert Worker(worker_id="worker-nuevo:2").procesar_tanda() == 1

    final = obtener(job_id)
    assert final is not None
    assert final.estado == "done"
    assert final.resultado == {"licitacion_id": "EXP-DEPLOY", "estado_ficha": "extracted"}


def test_la_parada_espera_al_job_que_esta_acabando(tmp_db, monkeypatch: pytest.MonkeyPatch) -> None:
    from scheduler.worker import arrancar_en_hilo
    from services.jobs import enqueue, obtener

    monkeypatch.setenv("JOBS_CONSUMIDORES", "1")
    empezado, seguir = threading.Event(), threading.Event()

    def _extraer(_job: Job) -> dict[str, str]:
        empezado.set()
        seguir.wait(10)
        return {"estado_ficha": "extracted"}

    job_id = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-CASI", "model": "m"})
    with patch("scheduler.worker.ejecutar_ficha_pliego", side_effect=_extraer):
        worker = arrancar_en_hilo()
        assert empezado.wait(10)
        worker.detener()
        threading.Timer(0.2, seguir.set).start()
        worker.esperar(10)

    job = obtener(job_id)
    assert job is not None
    assert job.estado == "done"


def test_la_parada_devuelve_a_la_cola_lo_que_no_da_tiempo_a_acabar(
    tmp_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vuelve al momento, y el cierre tardío del cortado no pisa al que lo retoma."""
    from scheduler.worker import arrancar_en_hilo
    from services.jobs import claim, enqueue, obtener

    monkeypatch.setenv("JOBS_CONSUMIDORES", "1")
    empezado, seguir = threading.Event(), threading.Event()

    def _extraer(_job: Job) -> dict[str, str]:
        empezado.set()
        seguir.wait(10)
        return {"estado_ficha": "extracted"}

    de_otra_instancia = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-OTRA", "model": "m"})
    assert claim("otra-instancia:1") is not None
    job_id = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-LARGA", "model": "m"})
    with patch("scheduler.worker.ejecutar_ficha_pliego", side_effect=_extraer):
        worker = arrancar_en_hilo()
        assert empezado.wait(10)
        worker.detener()
        worker.esperar(0.1)

        ajeno = obtener(de_otra_instancia)
        assert ajeno is not None
        assert ajeno.estado == "running"

        retomado = claim("instancia-nueva:1")
        assert retomado is not None
        # El intento cortado cuenta: `solicitud_acceso` reenvía el aviso si es un reintento.
        assert (retomado.id, retomado.intentos) == (job_id, 2)

        seguir.set()
        worker.esperar(10)

    job = obtener(job_id)
    assert job is not None
    assert (job.estado, job.locked_by) == ("running", "instancia-nueva:1")


def test_la_parada_cierra_el_job_que_gasta_su_ultimo_intento(
    tmp_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un job que no acaba nunca no puede volver a la cola en cada despliegue."""
    from scheduler.worker import arrancar_en_hilo
    from services.jobs import enqueue, obtener

    monkeypatch.setenv("JOBS_CONSUMIDORES", "1")
    monkeypatch.setenv("JOBS_MAX_INTENTOS", "1")
    empezado, seguir = threading.Event(), threading.Event()

    def _colgado(_job: Job) -> dict[str, str]:
        empezado.set()
        seguir.wait(10)
        return {}

    job_id = enqueue(TIPO_FICHA_PLIEGO, {"licitacion_id": "EXP-COLGADA", "model": "m"})
    with patch("scheduler.worker.ejecutar_ficha_pliego", side_effect=_colgado):
        worker = arrancar_en_hilo()
        assert empezado.wait(10)
        worker.detener()
        worker.esperar(0.1)
        cortado = obtener(job_id)
        seguir.set()
        worker.esperar(10)

    assert cortado is not None
    assert cortado.estado == "failed"


def test_una_bd_caida_al_parar_no_impide_cerrar() -> None:
    from scheduler.worker import Worker

    seguir = threading.Event()
    worker = Worker(worker_id="w")
    hilo = threading.Thread(target=seguir.wait, args=(10,), daemon=True)
    hilo.start()
    worker.hilos["w"] = hilo
    with patch("scheduler.worker.reclamar_caducados", side_effect=ConnectionError("BD caída")):
        worker.esperar(0)
    seguir.set()


# ---------------------------------------------------------------------------
# El cierre por cola (S5.4) contra la tabla real
# ---------------------------------------------------------------------------


def _jobs_por_estado() -> dict[str, int]:
    from db.database import connect_read

    with connect_read() as c:
        filas = c.execute("SELECT estado, COUNT(*) FROM jobs GROUP BY estado").fetchall()
    return {str(f[0]): int(f[1]) for f in filas}


def test_el_cierre_por_cola_deja_una_fila_por_paso(tmp_db) -> None:
    from scheduler.pipeline_cierre import _cierre_por_cola
    from scheduler.pipeline_runs import CANONICAL_STEPS

    objetivos = {f"_run_{name}": MagicMock() for name in CANONICAL_STEPS}
    with patch.multiple("scheduler.pipeline_pasos_impl", **objetivos):
        resultados = _cierre_por_cola(lane="daily")

    assert set(resultados) == set(CANONICAL_STEPS)
    assert all(estado == "ok" for estado in resultados.values())
    assert _jobs_por_estado() == {"done": len(CANONICAL_STEPS)}


def test_el_cierre_avisa_de_los_restos_de_una_pasada_que_murio(tmp_db) -> None:
    """Actions mata el step del cierre por timeout: la pasada siguiente lo dice."""
    from scheduler.pipeline_cierre import _cierre_por_cola
    from scheduler.pipeline_runs import CANONICAL_STEPS
    from services.jobs import claim, enqueue, reclamar_caducados

    # El cierre viejo dejó `dlq_retry` a medias (reclamado, lock caducado) y
    # `drift_checks` sin empezar.
    enqueue(TIPO_PASO_PIPELINE, {"paso": "dlq_retry", "lane": "daily"}, deduplicar=False)
    assert claim("pipeline_cierre", tipos=(TIPO_PASO_PIPELINE,)) is not None
    reclamar_caducados(ttl_segundos=0)
    enqueue(TIPO_PASO_PIPELINE, {"paso": "drift_checks", "lane": "daily"}, deduplicar=False)

    objetivos = {f"_run_{name}": MagicMock() for name in CANONICAL_STEPS}
    with (
        patch.multiple("scheduler.pipeline_pasos_impl", **objetivos),
        patch("scheduler.pipeline_cierre._avisar_cierre_interrumpido") as avisar,
    ):
        resultados = _cierre_por_cola(lane="daily")

    assert set(resultados) == set(CANONICAL_STEPS)
    avisar.assert_called_once_with(["dlq_retry", "drift_checks"], ["dlq_retry"])


def test_el_cierre_por_cola_no_reintenta_un_paso_roto(tmp_db) -> None:
    """Reintentar con backoff se comería la ventana de 55 min del job."""
    from scheduler.pipeline_cierre import _cierre_por_cola
    from scheduler.pipeline_runs import CANONICAL_STEPS

    objetivos: dict[str, object] = {f"_run_{name}": MagicMock() for name in CANONICAL_STEPS}
    objetivos["_run_kpi_precompute"] = MagicMock(side_effect=RuntimeError("boom"))
    with (
        patch.multiple("scheduler.pipeline_pasos_impl", **objetivos),
        patch("scheduler.pipeline_cierre._notify_step_failure"),
    ):
        resultados = _cierre_por_cola(lane="daily")

    assert resultados["kpi_precompute"] == "error"
    assert resultados["watchlist_notify"] == "ok"
    assert _jobs_por_estado()["failed"] == 1


def test_el_cierre_por_cola_salta_lo_que_depende_de_un_paso_roto(tmp_db) -> None:
    """Sin las reglas evaluadas no sale el digest, y avisa solo el paso que falló."""
    from scheduler.pipeline_cierre import _cierre_por_cola
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_SKIPPED_DEP

    objetivos = {f"_run_{name}": MagicMock() for name in CANONICAL_STEPS}
    objetivos["_run_watchlist_notify"].side_effect = RuntimeError("boom")
    with (
        patch.multiple("scheduler.pipeline_pasos_impl", **objetivos),
        patch("scheduler.pipeline_cierre._notify_step_failure") as avisar,
    ):
        resultados = _cierre_por_cola(lane="daily")

    assert resultados["digests"] == STEP_SKIPPED_DEP
    objetivos["_run_digests"].assert_not_called()
    assert [c.args[0] for c in avisar.call_args_list] == ["watchlist_notify"]
