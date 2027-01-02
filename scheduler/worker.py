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
upsert de la ficha, el maquetado del PDF, el ``guardar`` de las puntuaciones del acta, que reemplaza el expediente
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
from datetime import datetime
from types import FrameType
from typing import TYPE_CHECKING, Any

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
from shared.tender_facts import TenderFactSheetRecord

if TYPE_CHECKING:
    from scraper._document_extractors import PaginaExtraida

log = get_logger(__name__)


def registrar_colaboradores_extraccion() -> None:
    """Inyecta el fetcher de ``scraper`` y colaboradores de ``observability`` (inversión de capa)."""
    import db.connection
    import db.email_supresion
    import db.job_locks  # noqa: F401
    import shared.outbound_http
    from observability import mailer

    if mailer.pinned_https_request is None:
        mailer.register_https_transport(shared.outbound_http._pinned_https_request_dinamico)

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

    La que se pide por adelantado para el Radar (``services/fichas_del_radar.py``) se
    deja si otro la hizo mientras esperaba o si el mes ya gastó la mitad. Se mira aquí
    porque las dos cosas pueden pasar mientras está en la cola. Una
    ``relectura`` (``scripts/releer_fichas.py``) va igual, pero solo la da por hecha si
    la ficha es posterior al encargo; se intenta una vez y deja los pesos de antes y de
    después en su resultado.

    Sin presupuesto o con la IA apagada no se descarga ni se toca la ficha: la que
    pidió una organización falla ya con el motivo, y la automática se omite, que la
    próxima pasada la vuelve a pedir.
    """
    from config.settings import jobs_max_intentos
    from db.repositories.tender_fact_sheets import FALLOS_DEL_PROVEEDOR
    from llm.budget import LLMBudgetExceeded, get_budget_guard, medio_mes_gastado
    from services.jobs import JobSinReintento, reportar_progreso
    from services.rag.fact_sheet import get_fact_sheet, run_background_extraction

    registrar_colaboradores_extraccion()
    licitacion_id = str(job.payload["licitacion_id"])
    antes = get_fact_sheet(licitacion_id)
    # Una `failed` es la de su propio intento anterior: el reintento sigue.
    relectura = bool(job.payload.get("relectura"))
    ya_hecha = (
        antes is not None
        and antes.status != "failed"
        and (not relectura or datetime.fromisoformat(antes.updated_at) >= job.created_at)
    )
    if job.payload.get("anticipada") and (ya_hecha or medio_mes_gastado()):
        log.info("ficha_anticipada_omitida", licitacion_id=licitacion_id, ya_hecha=ya_hecha)
        return {"licitacion_id": licitacion_id, "omitida": True}
    sujeto = job.payload.get("budget_subject")
    organizacion = None if job.organization_id is None else str(job.organization_id)
    try:
        get_budget_guard().check(sujeto, organizacion)
    except LLMBudgetExceeded as exc:
        if organizacion is not None:
            raise JobSinReintento(exc.para_personas) from exc
        log.info("ficha_sin_ia", licitacion_id=licitacion_id, motivo=exc.motivo)
        return {"licitacion_id": licitacion_id, "omitida": True}
    fallos: list[Exception] = []
    reintentable = run_background_extraction(
        licitacion_id,
        model=str(job.payload["model"]),
        budget_subject=sujeto,
        budget_org=organizacion,
        on_etapa=lambda etapa, detalle: reportar_progreso(
            job.id, etapa, detalle=detalle, locked_by=job.locked_by
        ),
        ultimo_intento=relectura or job.intentos >= jobs_max_intentos(),
        on_fallo=fallos.append,
    )
    ficha = get_fact_sheet(licitacion_id)
    if ficha is None:
        raise RuntimeError(f"La extracción no dejó ficha para {licitacion_id!r}")
    if ficha.status == "failed":
        detalle = ficha.error_detail or "La extracción de la ficha falló sin detalle"
        raise RuntimeError(detalle) if reintentable else JobSinReintento(detalle)
    resultado = {
        "licitacion_id": licitacion_id,
        "estado_ficha": ficha.status,
        "campos": ficha.field_count,
        "citas": ficha.evidence_count,
        # Un fallo no toca la ficha buena que había, ni su fecha.
        "conservada": antes is not None and antes.updated_at == ficha.updated_at,
    }
    if relectura:
        resultado |= {"pesos_antes": _pesos(antes), "pesos_despues": _pesos(ficha)}
        for fallo in fallos:
            # Lo ajeno a la ficha, el gasto o el proveedor, se puede volver a pedir.
            ajeno = isinstance(fallo, LLMBudgetExceeded) or any(
                s in str(fallo) for s in FALLOS_DEL_PROVEEDOR
            )
            resultado |= {"motivo": str(fallo)[:300], "repetible": ajeno}
    return resultado


def _pesos(ficha: TenderFactSheetRecord | None) -> list[float | None]:
    """El peso de cada criterio de la ficha, en su orden."""
    if ficha is None or ficha.facts is None:
        return []
    return [c.weight_pct for c in ficha.facts.award_criteria]


def ejecutar_despacho_eventos(job: Job) -> dict[str, object]:
    """Una pasada del despachador del outbox, a demanda (ADR-027 §C).

    Solo reparte: los productores sin mutación (vencimientos de tareas,
    documentos nuevos, avisos de cuentas) siguen siendo del paso
    ``event_dispatch`` del cierre, que es quien tiene su cadencia y sus
    cursores. Lo que se adelanta aquí es la entrega de lo que una persona
    acaba de provocar.
    """
    from scheduler.jobs.event_dispatch import dispatch_pending, pedir_envio_push

    resultado = dispatch_pending()
    pedir_envio_push()
    return {
        "motivo": str(job.payload.get("motivo") or ""),
        "procesados": resultado.procesados,
        "fallidos": resultado.fallidos,
        "in_app": resultado.in_app,
        "webhooks": resultado.webhooks,
    }


def ejecutar_resumen_a_su_hora(job: Job) -> dict[str, object]:
    """El resumen de quien eligió esta hora. Repetirlo no manda otro."""
    from scheduler.watchlist_alerts import enviar_resumenes_a_su_hora

    return {"turno": job.payload.get("turno"), "enviados": enviar_resumenes_a_su_hora()}


def ejecutar_avisos_push(job: Job) -> dict[str, object]:
    """Lo pendiente de mandar a los dispositivos. Repetirlo no manda otro.

    Si la cola se retrasó o lo repite ya de noche, lo deja para la mañana.
    """
    from scheduler.jobs.event_dispatch import pedir_envio_push
    from scheduler.pipeline_pasos_impl import _es_ventana_de_entrega
    from services.avisos_push import enviar_pendientes

    if _es_ventana_de_entrega():
        avisadas = enviar_pendientes()
    else:
        avisadas = 0
        pedir_envio_push()
    return {"turno": job.payload.get("turno"), "avisadas": avisadas}


def ejecutar_puntuaciones_acta(job: Job) -> dict[str, str]:
    """Lee las puntuaciones por licitador del acta de la mesa de un expediente.

    A diferencia de la ficha, ``extraer_puntuaciones`` no esconde el fallo: deja
    la fila de la extracción en ``error`` y **relanza**, que es lo que le dice a
    la cola «esto merece un reintento». Sin ese relanzado el job se cerraría
    como ``done`` con el acta sin leer. Solo el fallo del último intento cuenta
    para el tope de reencolado (``acta_extracciones.attempts``), y ninguno si es
    la plataforma la que no sirve el acta. Sin presupuesto o con la IA apagada el
    job termina sin leer nada, y la próxima pasada lo vuelve a encolar.
    """
    from config.settings import jobs_max_intentos
    from llm.budget import LLMBudgetExceeded
    from services.puntuaciones_acta import extraer_puntuaciones

    registrar_colaboradores_extraccion()
    licitacion_id = str(job.payload["licitacion_id"])
    try:
        status: str = extraer_puntuaciones(
            licitacion_id,
            model=str(job.payload["model"]),
            ultimo_intento=job.intentos >= jobs_max_intentos(),
        )
    except LLMBudgetExceeded as exc:
        log.info("puntuaciones_acta_sin_ia", licitacion_id=licitacion_id, motivo=exc.motivo)
        status = "omitida"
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


def ejecutar_acceso_invitado(job: Job) -> dict[str, object]:
    """Aplica la regla del correo corporativo a quien invitaron a un equipo."""
    from config.settings import jobs_max_intentos
    from services.concesion_automatica import revisar_invitacion

    invitacion_id = int(job.payload["invitacion_id"])
    return {
        "invitacion_id": invitacion_id,
        "resultado": revisar_invitacion(
            invitacion_id,
            int(job.payload["organization_id"]),
            ultimo_intento=job.intentos >= jobs_max_intentos(),
        ),
    }


def _paginas_leidas(
    contenido: bytes, content_type: str, sin_leer: list[str] | None = None
) -> list[PaginaExtraida]:
    """Las páginas de un adjunto, con los fallos de extracción traducidos.

    ``services/`` no puede importar el extractor (``scraper/`` está por encima),
    así que este handler se lo pasa hecho: lo que el extractor llama «formato
    no soportado», «PDF sin texto» o «documento ilegible» llega al servicio
    como :class:`TextoNoExtraible` con el estado que el adjunto debe enseñar.
    """
    from scraper._document_extractors import (
        DocumentFetchError,
        PdfSinTextoError,
        UnsupportedDocumentError,
    )
    from scraper.document_fetcher import extraer_paginas
    from services.memoria_organizacion import TextoNoExtraible

    try:
        return extraer_paginas(contenido, content_type, sin_leer)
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


def _paginas_de_adjunto(contenido: bytes, content_type: str) -> list[str]:
    """El texto por página, que es lo que guarda el indexado."""
    return [pagina.texto for pagina in _paginas_leidas(contenido, content_type)]


def ejecutar_revision_documento(job: Job) -> dict[str, object]:
    """Revisa UN documento de la oferta contra su pliego (CU-64)."""
    from config.settings import jobs_max_intentos
    from services.jobs import JobSinReintento
    from services.revision_oferta import revisar

    if job.organization_id is None:
        raise JobSinReintento("revision_documento sin organización")
    return revisar(
        int(job.payload["attachment_id"]),
        job.organization_id,
        extraer=_paginas_leidas,
        budget_subject=job.payload.get("budget_subject"),
        ultimo_intento=job.intentos >= jobs_max_intentos(),
    )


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
        #: Los hilos que corren el bucle, por el ``worker_id`` con que firman.
        self.hilos: dict[str, threading.Thread] = {}

    def detener(self) -> None:
        """Pide al bucle que termine tras el job en curso."""
        self._parar.set()

    def esperar(self, segundos: float) -> None:
        """Tras :meth:`detener`, espera a los jobs en curso como mucho ``segundos``.

        Lo que no acabe vuelve a la cola en el acto, para que lo tome la
        instancia nueva: sin esto seguiría ``running`` hasta que caducase su
        lock. Si era su último intento queda ``failed``. Si la BD no responde, esa caducidad sigue siendo la red.
        """
        limite = time.monotonic() + segundos
        for hilo in self.hilos.values():
            hilo.join(max(0.0, limite - time.monotonic()))
        vivos = [worker_id for worker_id, hilo in self.hilos.items() if hilo.is_alive()]
        if not vivos:
            return
        try:
            devueltos, fallidos = reclamar_caducados(ttl_segundos=0, worker_ids=vivos)
            log.warning("worker_jobs_cortados_al_parar", devueltos=devueltos, fallidos=fallidos)
        except Exception as exc:
            log.warning("worker_jobs_no_devueltos", worker_ids=vivos, error=str(exc))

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
    los para a todos y :meth:`Worker.esperar` les da un plazo para acabar.
    """
    from config.settings import jobs_consumidores

    registrar_colaboradores_extraccion()
    worker = Worker()
    for n in range(jobs_consumidores()):
        worker_id = worker.worker_id if n == 0 else f"{worker.worker_id}#{n}"
        hilo = threading.Thread(
            target=worker.run_forever,
            kwargs={"worker_id": worker_id},
            name=f"outvey-worker-{n}",
            daemon=True,
        )
        worker.hilos[worker_id] = hilo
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
