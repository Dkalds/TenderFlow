"""Cola de trabajo: reclamación, reintentos y locks caducados.

Contra Postgres: ``SELECT … FOR UPDATE SKIP LOCKED`` es una garantía del motor y
un doble en memoria daría verde sin ejercitar nada de lo que importa aquí.
"""

from __future__ import annotations

import importlib
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from prometheus_client import REGISTRY

from db.database import connect, connect_read
from db.repositories.jobs import JobsRepository
from db.repositories.organizations import OrganizationRepository
from services.jobs import (
    _ESTADOS,
    TIPO_FICHA_PLIEGO,
    TIPO_PASO_PIPELINE,
    TIPOS_A_DEMANDA,
    Job,
    JobDesconocido,
    _medir_cierre,
    ack,
    claim,
    enqueue,
    fail,
    job_activo,
    latido,
    obtener,
    reclamar_caducados,
)
from tests.usuarios import crear_usuario

_REPO = JobsRepository()


def _encolar(licitacion_id: str = "EXP-1", **kwargs: Any) -> int:
    payload = {"licitacion_id": licitacion_id, "model": "m"}
    return enqueue(TIPO_FICHA_PLIEGO, payload, **kwargs)


def _reclamar(worker: str = "worker-1") -> Job:
    job = claim(worker)
    assert job is not None
    return job


def _leer(job_id: int) -> Job:
    job = obtener(job_id)
    assert job is not None
    return job


def test_los_estados_del_codigo_son_los_del_check_de_la_migracion() -> None:
    """Uno que falte en el ``CHECK`` es un ``IntegrityError`` en producción."""
    assert set(importlib.import_module("db.alembic.versions.v106_jobs").ESTADOS) == set(_ESTADOS)


def test_encolar_un_tipo_no_declarado_falla_al_encolar_y_no_en_el_worker() -> None:
    with pytest.raises(JobDesconocido):
        enqueue("tipo_que_nadie_declaro", {})


def test_enqueue_claim_ack_recorre_el_ciclo(tmp_db) -> None:
    assert claim("worker-1") is None, "una cola vacía no da trabajo"
    job_id = _encolar("EXP-1")

    encolado = _leer(job_id)
    assert (encolado.estado, encolado.intentos) == ("pending", 0)
    assert encolado.payload["licitacion_id"] == "EXP-1"

    reclamado = _reclamar("worker-1")
    assert (reclamado.id, reclamado.estado) == (job_id, "running")
    # El intento se cuenta al reclamar, no al fallar: así quedan acotados también
    # los fallos que no dejan traza (el proceso muere a mitad).
    assert reclamado.intentos == 1
    assert reclamado.locked_by == "worker-1"

    ack(job_id, {"licitacion_id": "EXP-1", "estado_ficha": "extracted"})
    terminado = _leer(job_id)
    assert terminado.estado == "done"
    assert terminado.resultado == {"licitacion_id": "EXP-1", "estado_ficha": "extracted"}
    assert terminado.locked_by is None


def test_el_worker_no_reclama_los_pasos_programados(tmp_db) -> None:
    """ADR-012: el cierre de la pasada no depende de que el worker esté vivo."""
    enqueue(TIPO_PASO_PIPELINE, {"paso": "kpi_precompute"}, deduplicar=False)
    assert claim("worker-render") is None
    assert claim("cierre", tipos=(TIPO_PASO_PIPELINE,)) is not None


def test_dos_consumidores_procesan_cien_jobs_exactamente_una_vez(tmp_db) -> None:
    """Sin ``SKIP LOCKED``, o con el ``UPDATE`` a ``running`` en otra transacción
    que el ``SELECT``, aquí habría ids repetidos."""
    total = 100
    for i in range(total):
        _encolar(f"EXP-{i}")

    reclamados: list[int] = []

    def _consumir(nombre: str) -> None:
        while (job := claim(nombre)) is not None:
            reclamados.append(job.id)
            ack(job.id, {"licitacion_id": str(job.payload["licitacion_id"])})

    hilos = [threading.Thread(target=_consumir, args=(f"worker-{n}",)) for n in (1, 2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)

    assert len(reclamados) == total, "algún job se quedó sin procesar o se procesó dos veces"
    assert len(set(reclamados)) == total, "algún job se procesó dos veces"
    with connect_read() as c:
        estados = c.execute("SELECT estado, COUNT(*) FROM jobs GROUP BY estado").fetchall()
    assert [tuple(f) for f in estados] == [("done", total)]


def test_un_job_que_falla_reintenta_con_backoff_y_acaba_en_failed(tmp_db, monkeypatch) -> None:
    monkeypatch.setenv("JOBS_MAX_INTENTOS", "3")
    monkeypatch.setenv("JOBS_BACKOFF_BASE_SEGUNDOS", "30")
    job_id = _encolar()

    primero = _reclamar()
    assert fail(primero.id, "RuntimeError: boom", intentos=primero.intentos) == "pending"

    tras_uno = _leer(job_id)
    assert (tras_uno.estado, tras_uno.error_detail) == ("pending", "RuntimeError: boom")
    # 30 s de espera: no es reclamable todavía.
    assert tras_uno.run_after > datetime.now(UTC) + timedelta(seconds=20)
    assert claim("worker-1") is None

    # Se adelanta la ventana para no dormir 30 s en el test.
    _REPO.reprogramar(job_id, error_detail="boom", run_after=datetime.now(UTC))
    segundo = _reclamar()
    assert segundo.intentos == 2
    assert fail(segundo.id, "RuntimeError: boom", intentos=segundo.intentos) == "pending"

    _REPO.reprogramar(job_id, error_detail="boom", run_after=datetime.now(UTC))
    tercero = _reclamar()
    assert tercero.intentos == 3
    assert fail(tercero.id, "RuntimeError: boom otra vez", intentos=tercero.intentos) == "failed"

    final = _leer(job_id)
    assert (final.estado, final.error_detail) == ("failed", "RuntimeError: boom otra vez")
    assert final.locked_by is None


def test_fail_terminal_no_reintenta_aunque_queden_intentos(tmp_db) -> None:
    """Lo usa el cierre de la pasada: reintentar se come su ventana de 55 min."""
    job_id = _encolar()
    job = _reclamar()

    assert fail(job.id, "se acabó", intentos=job.intentos, terminal=True) == "failed"
    assert _leer(job_id).estado == "failed"


def test_un_locked_at_caducado_vuelve_a_pending(tmp_db) -> None:
    """El despliegue que mata a un worker no pierde su trabajo."""
    job_id = _encolar()
    _reclamar("worker-que-se-muere")

    # Con TTL 0 cualquier lock ya caducó, sin tocar el reloj del proceso (el que
    # compara es el del servidor).
    assert reclamar_caducados(ttl_segundos=0) == ([job_id], [])

    devuelto = _leer(job_id)
    assert devuelto.estado == "pending"
    assert devuelto.locked_by is None
    assert devuelto.locked_at is None

    otro = _reclamar("worker-nuevo")
    assert (otro.id, otro.intentos) == (job_id, 2)


def test_un_cierre_tardio_no_pisa_al_consumidor_que_reclamo_despues(tmp_db) -> None:
    """La valla de ``ack``/``fail``: exactamente un dueño cierra cada intento."""
    job_id = _encolar()
    viejo = _reclamar("worker-viejo")
    assert reclamar_caducados(ttl_segundos=0) == ([job_id], [])
    assert _reclamar("worker-nuevo").id == job_id

    fail(job_id, "tarde", intentos=viejo.intentos, worker_id="worker-viejo")
    ack(job_id, {"de": "viejo"}, worker_id="worker-viejo")

    sigue = _leer(job_id)
    assert (sigue.estado, sigue.locked_by) == ("running", "worker-nuevo")
    assert claim("worker-tercero") is None
    assert _REPO.renovar_lock(job_id, worker_id="worker-viejo") is False
    assert _REPO.renovar_lock(job_id, worker_id="worker-nuevo") is True

    ack(job_id, {"de": "nuevo"}, worker_id="worker-nuevo")
    final = _leer(job_id)
    assert (final.estado, final.resultado) == ("done", {"de": "nuevo"})


def test_atascados_cuenta_lo_que_ningun_consumidor_mueve(tmp_db) -> None:
    """Lo que lee el healthcheck: pendientes viejos y locks caducados sin barrer."""
    hace = datetime.now(UTC) - timedelta(hours=2)
    colgado = _encolar("EXP-COLGADO", run_after=hace)
    _reclamar("worker-muerto")
    with connect() as c:
        c.execute("UPDATE jobs SET locked_at = %s WHERE id = %s", (hace, colgado))
    _encolar("EXP-OLVIDADO", run_after=hace)
    _encolar("EXP-RECIENTE")
    # Un paso del cierre viejo no es de la cola a demanda.
    enqueue(TIPO_PASO_PIPELINE, {"paso": "digests"}, run_after=hace, deduplicar=False)

    (fila,) = _REPO.atascados(tipos=tuple(TIPOS_A_DEMANDA), espera_segundos=1800, ttl_segundos=900)

    assert (fila["tipo"], fila["pendientes"], fila["sin_barrer"]) == (TIPO_FICHA_PLIEGO, 1, 1)
    assert fila["mas_antiguo_s"] >= 7000


def test_un_lock_vivo_no_se_reclama(tmp_db) -> None:
    _encolar()
    _reclamar()
    assert reclamar_caducados(ttl_segundos=900) == ([], [])


def test_el_latido_mantiene_vivo_el_lock_de_un_handler_largo(tmp_db) -> None:
    job_id = _encolar()
    job = _reclamar("worker-lento")
    with connect() as c:
        c.execute("UPDATE jobs SET locked_at = NOW() - INTERVAL '1 hour' WHERE id = %s", (job_id,))

    hace_un_minuto = datetime.now(UTC) - timedelta(minutes=1)
    with latido(job, "worker-lento", intervalo_segundos=0.05):
        espera = threading.Event()
        for _ in range(100):
            renovado = _leer(job_id).locked_at
            if renovado is not None and renovado > hace_un_minuto:
                break
            espera.wait(0.05)
        # Con TTL de 60 s, el lock de hace una hora ya habría caducado.
        assert reclamar_caducados(ttl_segundos=60) == ([], [])
    vivo = _leer(job_id)
    assert (vivo.estado, vivo.locked_by) == ("running", "worker-lento")


def test_un_job_que_mata_al_proceso_no_se_reencola_sin_fin(tmp_db, monkeypatch) -> None:
    """Un OOM no pasa por ``fail``: es la barrida la que aplica el tope de intentos."""
    monkeypatch.setenv("JOBS_MAX_INTENTOS", "2")
    fallidos = _terminados("failed")
    job_id = _encolar()

    _reclamar("worker-1")
    assert reclamar_caducados(ttl_segundos=0) == ([job_id], [])
    # Si un intento anterior dejó traza, el ``failed`` final no la borra.
    with connect() as c:
        c.execute("UPDATE jobs SET error_detail = 'MemoryError: pliego' WHERE id = %s", (job_id,))
    assert _reclamar("worker-2").intentos == 2
    assert reclamar_caducados(ttl_segundos=0) == ([], [job_id])

    final = _leer(job_id)
    assert final.estado == "failed"
    assert final.locked_at is None
    assert final.error_detail is not None
    assert "lock caducado tras 2 intentos" in final.error_detail
    assert "MemoryError: pliego" in final.error_detail
    assert claim("worker-3") is None
    assert _terminados("failed") == fallidos + 1


def test_la_deduplicacion_es_por_expediente_y_organizacion(tmp_db) -> None:
    """Dos clics en «Extraer ficha» son una sola extracción, pero cada
    organización tiene su job: el ``GET /jobs/{id}`` de otra responde 404."""
    assert _encolar("EXP-2") == _encolar("EXP-2")

    user_id = crear_usuario("cola@example.com")
    repo = OrganizationRepository()
    org_a = int(repo.create_organization("Equipo A", user_id)["id"])
    org_b = int(repo.create_organization("Equipo B", user_id)["id"])
    assert _encolar("EXP-3", organization_id=org_a) != _encolar("EXP-3", organization_id=org_b)


def test_job_activo_encuentra_el_trabajo_en_curso_por_expediente(tmp_db) -> None:
    """Lo que lee ``…/ficha-pliego/estado``; castea el payload a ``jsonb``."""
    job_id = _encolar("EXP-Ñ")

    activo = job_activo(TIPO_FICHA_PLIEGO, campo="licitacion_id", valor="EXP-Ñ")
    assert activo is not None
    assert activo.id == job_id
    assert activo.payload["licitacion_id"] == "EXP-Ñ"

    ack(job_id, None)
    assert job_activo(TIPO_FICHA_PLIEGO, campo="licitacion_id", valor="EXP-Ñ") is None


def test_un_payload_corrupto_no_tumba_la_lectura(tmp_db) -> None:
    """Un JSON roto de una versión anterior no puede reventar ``GET /jobs/{id}``."""
    job_id = _REPO.insertar(
        tipo=TIPO_FICHA_PLIEGO, payload_json="{no es json", organization_id=None
    )
    assert _leer(job_id).payload == {}


@pytest.mark.parametrize(
    "relativo", ["services/jobs.py", "scheduler/worker.py", "api/routes/jobs.py"]
)
def test_ningun_modulo_de_la_cola_escribe_sql_fuera_de_db(relativo: str) -> None:
    texto = (Path(__file__).resolve().parents[1] / relativo).read_text(encoding="utf-8").upper()
    sentencias = ("SELECT ", "INSERT INTO", "UPDATE JOBS", "DELETE FROM")
    assert [s for s in sentencias if s in texto] == []


def _muestra(nombre: str, **etiquetas: str) -> float:
    return REGISTRY.get_sample_value(nombre, {"tipo": TIPO_FICHA_PLIEGO, **etiquetas}) or 0.0


def _terminados(estado: str) -> float:
    return _muestra("jobs_terminados_total", estado=estado)


def test_medir_cierre_calcula_espera_y_duracion_con_el_reloj_del_servidor() -> None:
    run_after = datetime(2026, 11, 4, 12, 0, 0, tzinfo=UTC)
    cierre = {
        "tipo": "ficha_pliego",
        "run_after": run_after,
        "locked_at": run_after + timedelta(seconds=40),
        "ahora": run_after + timedelta(seconds=100),
    }

    assert _medir_cierre(cierre, "done") == {
        "tipo": "ficha_pliego",
        "espera_s": 40.0,
        "duracion_s": 60.0,
    }
    # Un latido a los 90 s adelantó el lock: se mide desde la reclamación.
    latido_reciente = {**cierre, "locked_at": run_after + timedelta(seconds=90)}
    assert _medir_cierre(latido_reciente, "done", cierre["locked_at"]) == {
        "tipo": "ficha_pliego",
        "espera_s": 40.0,
        "duracion_s": 60.0,
    }
    # Un job cerrado sin haberlo reclamado nadie solo se cuenta.
    assert _medir_cierre({**cierre, "locked_at": None}, "done") == {"tipo": "ficha_pliego"}
    assert _medir_cierre(None, "done") == {}


def test_ack_y_fail_cuentan_por_tipo_y_estado(tmp_db) -> None:
    def _contadores() -> list[float]:
        return [
            _terminados("done"),
            _terminados("reintento"),
            _muestra("jobs_duracion_segundos_count", estado="done"),
            _muestra("jobs_espera_segundos_count"),
        ]

    antes = _contadores()

    _encolar("EXP-MET-1")
    ack(_reclamar().id, {"ok": True})
    _encolar("EXP-MET-2")
    dos = _reclamar()
    assert fail(dos.id, "boom", intentos=dos.intentos) == "pending"

    assert [n - a for n, a in zip(_contadores(), antes, strict=True)] == [1, 1, 1, 2]
