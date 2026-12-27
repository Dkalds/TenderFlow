"""Consumidor de la cola de trabajo — plan 2026-09 v2, S5.1 y S5.3.

Dos cosas viven aquí:

1. **Los handlers** de los tipos a demanda declarados en ``services/jobs.py``.
   Están en ``scheduler/`` y no en ``shared/`` a propósito: tiran de
   ``services/``, ``scraper/`` y el maquetador de PDF, y ``shared/`` no importa hacia
   arriba. La API solo importa ``services/jobs.py`` para encolar, así que jamás
   carga nada de esto.
2. **El bucle** que reclama, ejecuta y cierra jobs, más su arranque como hilo
   dentro del proceso ``APP_PROFILE=worker`` (ver ``api/app.py``).

Relación con ADR-012
--------------------
Esto **no es un plano de orquestación**. No hay cron, ni intervalos, ni
registry: el worker solo reacciona a lo que un usuario pidió. Los pasos
programados siguen siendo de GitHub Actions y este bucle ni siquiera los
reclama — ``claim`` filtra por ``TIPOS_A_DEMANDA``.

Vida del lock
-------------
``services.jobs.procesar_uno`` refresca ``locked_at`` cada tercio de
``JOBS_LOCK_TTL_SEGUNDOS`` (900 s por defecto) mientras el handler corre
(``services.jobs.latido``): la barrida solo libera los jobs cuyo proceso dejó
de latir, no los que tardan. Si aun así dos workers llegaran a ejecutar el
mismo job (la BD caída más de dos latidos), los handlers son idempotentes —el
upsert de la ficha, el ``replace_chunks`` de los embeddings, el maquetado del
PDF, el ``guardar`` de las puntuaciones del acta, que reemplaza el expediente
entero, y el indexado de un adjunto, que sustituye sus fragmentos, lo son—, así
que el peor caso es trabajo repetido, no dato corrupto.
"""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
from collections.abc import Mapping
from types import FrameType
from typing import Any

from observability.logging import get_logger
from services.jobs import (
    CACHE_EXPORTS,
    EXPORT_TTL_SEGUNDOS,
    Job,
    clave_cache_export,
    procesar_uno,
    reclamar_caducados,
    ruta_descarga_export,
)

log = get_logger(__name__)


def _registrar_colaboradores_observability() -> None:
    """Garantiza los colaboradores de ``observability`` y el transporte HTTPS en el proceso."""
    import db.connection
    import db.email_supresion
    import db.job_locks  # noqa: F401
    import shared.outbound_http
    from observability import mailer

    if mailer.pinned_https_request is None:
        mailer.register_https_transport(shared.outbound_http._pinned_https_request_dinamico)


def registrar_colaboradores_extraccion() -> None:
    """Inyecta el fetcher de ``scraper`` y colaboradores de ``observability`` (inversión de capa)."""
    _registrar_colaboradores_observability()
    from services.rag.fact_sheet import register_document_fetcher

    def _descargar(documento: Mapping[str, object]) -> str:
        import scraper.document_fetcher as _df

        return _df.fetch_and_extract(documento)

    register_document_fetcher(_descargar)


# ── Handlers ────────────────────────────────────────────────────────────────


def ejecutar_ficha_pliego(job: Job) -> dict[str, Any]:
    """Extrae la ficha estructurada del pliego (el botón «Extraer ficha»).

    Delega en ``run_background_extraction``, que es el mismo cuerpo que corría
    como ``BackgroundTask`` y que **nunca lanza**: persiste el estado en
    ``tender_fact_sheets``, incluido el ``failed`` con detalle del caso «sin
    páginas». Aquí se relee esa fila y, si quedó en ``failed``, se lanza — que
    es la forma de decirle a la cola «esto merece un reintento», sin duplicar en
    este módulo la lógica de persistencia del servicio. Si la extracción dice
    que repetir no cambiaría nada (sin pliegos, modelo retirado), se lanza
    :class:`~services.jobs.JobSinReintento` y el job queda ``failed`` ya.
    """
    from services.jobs import JobSinReintento
    from services.rag.fact_sheet import get_fact_sheet, run_background_extraction

    registrar_colaboradores_extraccion()
    licitacion_id = str(job.payload["licitacion_id"])
    reintentable = run_background_extraction(
        licitacion_id,
        model=str(job.payload["model"]),
        budget_subject=job.payload.get("budget_subject"),
        budget_org=None if job.organization_id is None else str(job.organization_id),
    )
    ficha = get_fact_sheet(licitacion_id)
    if ficha is None:
        raise RuntimeError(f"La extracción no dejó ficha para {licitacion_id!r}")
    if ficha.status == "failed":
        detalle = ficha.error_detail or "La extracción de la ficha falló sin detalle"
        raise RuntimeError(detalle) if reintentable else JobSinReintento(detalle)
    return {
        "licitacion_id": licitacion_id,
        "estado_ficha": ficha.status,
        "campos": ficha.field_count,
        "citas": ficha.evidence_count,
    }


def ejecutar_embeddings_expediente(job: Job) -> dict[str, Any]:
    """Chunkea y embebe los documentos de UN expediente.

    El cron nocturno (``scheduler/jobs/documentos_embeddings.py``) recorre la
    cola global por lotes; esto es lo mismo acotado al expediente que alguien
    tiene abierto ahora, que es el caso que el batch nocturno no cubre a tiempo.
    Trocea y embebe con la misma función que el cron: así los chunks guardan su
    página y la versión del vector.
    """
    from db.repositories.documentos import TIPO_ACTA, DocumentosRepository
    from scheduler.jobs.documentos_embeddings import _embeber_documentos
    from services.embeddings import embeddings_masivos_disponibles

    # El worker corre en un hilo del proceso de la API: con solo el motor ONNX
    # (el de la consulta), embeber un pliego entero le quitaría la CPU a las
    # peticiones. Ver ``services.embeddings.embeddings_masivos_disponibles``.
    if not embeddings_masivos_disponibles():
        # Sin el extra [ml] no hay nada que hacer, y reintentarlo
        # tres veces no lo instalará: se cierra el job como hecho declarando
        # que no se procesó nada, en vez de dejar un `failed` que parece un bug.
        return {"licitacion_id": str(job.payload["licitacion_id"]), "documentos": 0, "chunks": 0}

    repo = DocumentosRepository()
    licitacion_id = str(job.payload["licitacion_id"])
    counts = {"documentos_procesados": 0, "chunks_creados": 0, "sin_texto": 0, "error": 0}
    _embeber_documentos(
        repo,
        [
            {"id": int(meta["id"]), "licitacion_id": licitacion_id}
            for meta in repo.list_by_licitacion(licitacion_id)
            # El acta de la mesa no es pliego: ni chunks ni embeddings (spec §3.3).
            if meta.get("tipo") != TIPO_ACTA
            and meta.get("status") == "extracted"
            and not repo.count_chunks(int(meta["id"]), con_vector=True)
        ],
        counts,
    )
    if counts["error"]:
        # El lote cuenta el fallo y sigue; aquí la cola tiene que reintentarlo.
        raise RuntimeError(
            f"No se pudieron embeber {counts['error']} documentos de {licitacion_id!r}"
        )
    return {
        "licitacion_id": licitacion_id,
        "documentos": counts["documentos_procesados"],
        "chunks": counts["chunks_creados"],
    }


def ejecutar_despacho_eventos(job: Job) -> dict[str, object]:
    """Una pasada del despachador del outbox, a demanda (ADR-027 §C).

    Solo reparte: los productores sin mutación (vencimientos de tareas,
    documentos nuevos, avisos de cuentas) siguen siendo del paso
    ``event_dispatch`` del cierre, que es quien tiene su cadencia y sus
    cursores. Lo que se adelanta aquí es la entrega de lo que una persona
    acaba de provocar.
    """
    from scheduler.jobs.event_dispatch import dispatch_pending

    resultado = dispatch_pending()
    return {
        "motivo": str(job.payload.get("motivo") or ""),
        "procesados": resultado.procesados,
        "fallidos": resultado.fallidos,
        "in_app": resultado.in_app,
        "webhooks": resultado.webhooks,
    }


def ejecutar_puntuaciones_acta(job: Job) -> dict[str, str]:
    """Lee las puntuaciones por licitador del acta de la mesa de un expediente.

    A diferencia de la ficha, ``extraer_puntuaciones`` no esconde el fallo: deja
    la fila de la extracción en ``error`` y **relanza**, que es lo que le dice a
    la cola «esto merece un reintento». Sin ese relanzado el job se cerraría
    como ``done`` con el acta sin leer. Solo el fallo del último intento cuenta
    para el tope de reencolado (``acta_extracciones.attempts``).
    """
    from config.settings import jobs_max_intentos
    from services.puntuaciones_acta import extraer_puntuaciones

    registrar_colaboradores_extraccion()
    licitacion_id = str(job.payload["licitacion_id"])
    status = extraer_puntuaciones(
        licitacion_id,
        model=str(job.payload["model"]),
        ultimo_intento=job.intentos >= jobs_max_intentos(),
    )
    return {"licitacion_id": licitacion_id, "status": status}


def ejecutar_solicitud_acceso(job: Job) -> dict[str, object]:
    """Aplica la regla del correo corporativo a una solicitud de acceso."""
    from config.settings import jobs_max_intentos
    from services.concesion_automatica import revisar_solicitud

    solicitud_id = int(job.payload["solicitud_id"])
    return {
        "solicitud_id": solicitud_id,
        "resultado": revisar_solicitud(
            solicitud_id,
            ultimo_intento=job.intentos >= jobs_max_intentos(),
            reintento=job.intentos > 1,
        ),
    }


def _paginas_de_adjunto(contenido: bytes, content_type: str) -> list[str]:
    """Texto por página de un adjunto, con los fallos de extracción traducidos.

    ``services/`` no puede importar el extractor (``scraper/`` está por encima),
    así que este handler se lo pasa hecho: lo que el extractor llama «formato
    no soportado», «PDF sin texto» o «documento ilegible» llega al servicio
    como :class:`TextoNoExtraible` con el estado que el adjunto debe enseñar.
    """
    from scraper.document_fetcher import (
        DocumentFetchError,
        PdfSinTextoError,
        UnsupportedDocumentError,
        extraer_paginas,
    )
    from services.memoria_organizacion import TextoNoExtraible

    try:
        return [pagina.texto for pagina in extraer_paginas(contenido, content_type)]
    except PdfSinTextoError as exc:
        raise TextoNoExtraible(
            "sin_texto", "El PDF no tiene texto que leer: parece un documento escaneado."
        ) from exc
    except UnsupportedDocumentError as exc:
        raise TextoNoExtraible(
            "unsupported", "De este formato no se puede extraer texto en este entorno."
        ) from exc
    except DocumentFetchError as exc:
        raise TextoNoExtraible("error", f"No se pudo leer el documento: {exc}") from exc


def ejecutar_indexado_adjunto(job: Job) -> dict[str, object]:
    """Indexa UN adjunto que su organización marcó indexable (ADR-040).

    El trabajo es de ``services.memoria_organizacion.indexar``, que fija el
    ámbito de la organización antes de leer o escribir nada: aquí no hay
    petición que lo haga, y la tabla de fragmentos no deja ver nada sin él.
    """
    from config.settings import jobs_max_intentos
    from services.jobs import JobSinReintento
    from services.memoria_organizacion import indexar

    if job.organization_id is None:
        # Un indexado sin organización no se puede acotar, y repetirlo no la pondría.
        raise JobSinReintento("indexado_adjunto sin organización")
    return indexar(
        int(job.payload["attachment_id"]),
        job.organization_id,
        extraer=_paginas_de_adjunto,
        ultimo_intento=job.intentos >= jobs_max_intentos(),
    )


def ejecutar_export_pdf(job: Job) -> dict[str, Any]:
    """Maqueta el PDF de exportación fuera de la request.

    Hasta 50 000 filas y la maquetación del PDF: segundos de CPU que en el
    threadpool de la API compiten con cada lectura del resto del producto.
    """
    from services.exports import build_pdf_export
    from shared.cache import get_cache

    contenido, filas = build_pdf_export(job.payload)
    get_cache(CACHE_EXPORTS).set(clave_cache_export(job.id), contenido, ttl=EXPORT_TTL_SEGUNDOS)
    return {
        "filas": filas,
        "bytes": len(contenido),
        # `ruta_descarga_export` y no una cadena interpolada aquí: la ruta que
        # recoge el fichero es `/exports/descargas/{job_id}`. Publicar
        # `/exports/download?job_id=N` era peor que un enlace roto —esa ruta
        # IGNORA `job_id` (issue #50) y habría devuelto 200 con un PDF distinto,
        # el de los filtros por defecto—.
        "descarga": ruta_descarga_export(job.id),
    }


# ── Bucle ───────────────────────────────────────────────────────────────────


class Worker:
    """Bucle de consumo de la cola. Reutilizable como hilo o como proceso."""

    def __init__(
        self,
        *,
        worker_id: str | None = None,
        tipos: tuple[str, ...] | None = None,
        poll_segundos: float | None = None,
    ) -> None:
        from config.settings import jobs_worker_poll_segundos

        # El id identifica al consumidor en ``locked_by``. Con el hostname del
        # contenedor y el pid se distingue qué instancia tenía el job cuando un
        # despliegue la mató, que es la pregunta que se hace uno leyendo la cola.
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        self.tipos = tipos
        self.poll_segundos = poll_segundos or jobs_worker_poll_segundos()
        self._parar = threading.Event()

    def detener(self) -> None:
        """Pide al bucle que termine tras el job en curso."""
        self._parar.set()

    def procesar_tanda(self, *, maximo: int = 100, worker_id: str | None = None) -> int:
        """Procesa hasta ``maximo`` jobs disponibles y devuelve cuántos hizo.

        Se detiene en cuanto la cola queda vacía. Es la unidad que consume el
        cierre de la pasada (S5.3): drena SU cola dentro del job de Actions y
        vuelve, sin quedarse esperando trabajo nuevo. ``worker_id`` es el del
        hilo que la consume, si no es el del worker.
        """
        hechos = 0
        while hechos < maximo and not self._parar.is_set():
            job = procesar_uno(worker_id or self.worker_id, tipos=self.tipos)
            if job is None:
                break
            hechos += 1
        return hechos

    def run_forever(self, *, worker_id: str | None = None) -> None:
        """Consume hasta que alguien llame a :meth:`detener`.

        Un fallo de la cola misma (BD caída) no mata el bucle: se registra y se
        espera al siguiente ciclo. Matarlo dejaría el servicio vivo para el
        healthcheck de Render y mudo para la cola, que es el peor de los dos
        estados posibles.

        Varios hilos pueden correr este bucle sobre el mismo worker, cada uno
        con su ``worker_id``: es el que firma ``locked_by`` y el que la valla de
        ``ack``/``fail`` compara, así que no puede compartirse.
        """
        worker_id = worker_id or self.worker_id
        log.info("worker_arrancado", worker_id=worker_id, tipos=self.tipos)
        ultima_barrida = 0.0
        while not self._parar.is_set():
            try:
                # La barrida de locks caducados va antes de reclamar: si un
                # despliegue acaba de matar a otra instancia, su trabajo vuelve
                # a la cola en el mismo ciclo en que este worker va a pedir.
                ahora = time.monotonic()
                if ahora - ultima_barrida >= self.poll_segundos * 10:
                    # Lo que devuelve ya lo registra la propia barrida: los que
                    # agotaron intentos quedan `failed` y no vuelven a esta cola.
                    reclamar_caducados()
                    ultima_barrida = ahora
                if self.procesar_tanda(maximo=10, worker_id=worker_id) > 0:
                    continue
            except Exception as exc:
                log.warning("worker_ciclo_fallido", error=str(exc), exc_info=True)
            self._parar.wait(self.poll_segundos)
        log.info("worker_detenido", worker_id=worker_id)


def arrancar_en_hilo() -> Worker:
    """Arranca el bucle en hilos daemon y devuelve el worker para pararlos.

    Lo usa el lifespan de ``api/app.py`` (perfil ``worker``, o ``api`` según
    ADR-028 §G): el proceso sirve ``/api/v1/health/ready`` mientras los hilos
    consumen la cola. Cuántos, ``JOBS_CONSUMIDORES``; :meth:`Worker.detener`
    los para a todos.
    """
    from config.settings import jobs_consumidores

    registrar_colaboradores_extraccion()
    worker = Worker()
    for n in range(jobs_consumidores()):
        hilo = threading.Thread(
            target=worker.run_forever,
            kwargs={"worker_id": worker.worker_id if n == 0 else f"{worker.worker_id}#{n}"},
            name=f"tenderflow-worker-{n}",
            daemon=True,
        )
        hilo.start()
    return worker


def main() -> int:
    """Entry point de ``python -m scheduler.worker`` (local y depuración).

    Instala el manejador de SIGTERM para que un ``docker stop`` o el despliegue
    de Render terminen el job en curso en vez de cortarlo a mitad; lo que no dé
    tiempo vuelve a la cola por TTL y lo termina el siguiente worker.
    """
    from db.database import init_db

    registrar_colaboradores_extraccion()
    init_db()
    worker = Worker()

    def _parar(_sig: int, _frame: FrameType | None) -> None:
        log.info("worker_sigterm_recibido")
        worker.detener()

    signal.signal(signal.SIGTERM, _parar)
    signal.signal(signal.SIGINT, _parar)
    worker.run_forever()
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
