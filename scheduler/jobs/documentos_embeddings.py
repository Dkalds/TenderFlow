"""Job de pliegos: descarga+extracción (F7) + chunking+embeddings (F8).

Patrón ``scheduler/jobs/ml_predicciones.py::run_scoring`` — ``run()`` es un
callable zero-argumento registrado en ambos planos de orquestación (ADR-012):
``build_default_registry()`` (APScheduler/Docker) y su workflow dedicado
``.github/workflows/pliegos.yml`` (GitHub Actions, cron nocturno + dispatch)
— nunca corren activos a la vez contra la misma BD.

Fases independientes por corrida, todas fail-open a nivel de documento/
licitación (uno roto no aborta el resto del lote, mismo criterio que el
resto del scraper):

1. **Fetch**: documentos ``pending`` → ``scraper.document_fetcher.fetch_and_extract``.
   Antes de elegir el lote, las descargas fallidas a las que les toca otro
   intento vuelven a ``pending``
   (``DocumentosRepository.revivir_descargas_fallidas``).
2. **Chunk**: documentos ``extracted`` sin chunks → ``services.rag.chunking`` →
   ``documento_chunks``, solo el texto: con eso ya se buscan por palabras.
   **Embed**: documentos troceados y en juego sin vector (o con uno viejo) →
   ``services.embeddings.encode_texts`` → ``documento_vectores``.
3. **Facts**: licitaciones con páginas y sin ficha → extracción Pydantic
   verificable (solo cuando ``PLIEGO_FACTS_ENABLED=True``). Una credencial
   rechazada (``LLMAuthError``) o un modelo que el proveedor ya no sirve
   (``LLMModelUnavailableError``) corta el lote en el primer fallo, y un
   lote sin ninguna ficha útil pone el workflow en rojo (``run_cli``).
4. **Tech signal**: licitaciones con páginas y sin señal de tecnología
   vigente → ``services.tech_signal.score_documents`` (keywords) → fusión
   inmediata hacia ``ml_tecnologias`` para ese lote
   (``services.tech_signal.merge_doc_signals``).
5. **Resumen IA**: calienta el caché del resumen de las licitaciones que se
   van a abrir (seguidas, banda ``Caliente`` del score, publicadas hoy) si no
   tienen entrada vigente (solo con ``RESUMEN_PREGEN_ENABLED=True`` y caché
   compartida). Mismo corte por credencial rechazada que la fase 3, más el
   del presupuesto LLM.
6. **Calidad**: una vez por semana mide las fichas guardadas contra el anuncio
   oficial (``services.calidad_fichas``).
7. **Actas**: quién se presentó a cada contrato adjudicado y a qué precio, leído del
   acta de la mesa (``services.puntuaciones_acta``).
8. **Relectura**: las fichas «a revisar» y las fallidas, si hay un segundo lector
   examinado y queda medio presupuesto LLM del día y del mes.

Si el extra ``[ml]`` no está instalado, la fase de embeddings se salta con un
warning (no rompe las de fetch y chunk, que no lo necesitan).

Las fases 1-4, la 7 y la 8 tienen además un tope de reloj (``PLIEGO_*_MAX_SECONDS``): lo
que no cabe se cuenta como ``aplazados`` y queda para el lote siguiente, de
modo que una fase lenta no deja sin turno a las que van detrás.
"""

from __future__ import annotations

import contextvars
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import psycopg
import pybreaker

from observability.errores import ContadorDeErrores
from observability.logging import get_logger
from observability.runtime_metrics import documentos_embeddings_errores_total

if TYPE_CHECKING:
    from db.repositories.documentos import (
        CasanRegla,
        DocumentoPendiente,
        DocumentoPorTrocear,
        DocumentosRepository,
    )

log = get_logger(__name__)

#: ``documentos_embeddings_errores_total{paso}``: lo que cada fase captura por
#: documento o por licitación para no tumbar el lote. Corre en el workflow de
#: pliegos (efímero): alerta vía ``ops_events`` y el healthcheck.
_contar_error = ContadorDeErrores("documentos_embeddings", documentos_embeddings_errores_total)

_FETCH_BATCH_SIZE = 50
_CHUNK_BATCH_SIZE = 500
#: Documentos que se trocean, o a los que se pone vector, a la vez. En serie, el
#: 2026-12-25 cupieron 249 troceados en 5 min mientras la descarga traía 2.156, y el
#: 12-31, 171 con vector en 10: de 2 a 3 s cada uno esperando a la red entre el runner
#: (Wyoming) y la base (París). Más hilos apenas ayudan: cada pool tiene 5 conexiones
#: (``DB_POOL_SIZE``) y con 8 el modelo ya ocupa los 4 núcleos.
_HILOS_DOCUMENTOS = 8
_EMBED_BATCH_SIZE = 50
_FACTS_BATCH_SIZE = 10
_TECH_SIGNAL_BATCH_SIZE = 500
_RESUMEN_PREGEN_BATCH_SIZE = 20

#: Los imports de arriba. Cada PDF del lote abre un proceso que vuelve a
#: ejecutar este módulo (``python -m``), y precargados no cuestan nada.
_PRECARGA_FORKSERVER = (
    "scheduler.jobs",
    "psycopg",
    "pybreaker",
    "observability.errores",
    "observability.runtime_metrics",
)

#: Veces seguidas que un hilo encuentra abierto el circuito de su plataforma
#: antes de dejarla para la noche siguiente.
_INTENTOS_CON_CIRCUITO_ABIERTO = 3


def _presupuesto_agotado(inicio: float, max_seconds: float | None) -> bool:
    """True si la fase ya gastó su tope de reloj (``None`` o ``0``: sin tope).

    Del run #65 (2026-09-15) al #73 (2026-09-23) pliegos.yml se canceló nueve
    noches seguidas por su ``timeout-minutes``: el fetch de 300 documentos
    tardaba de 17 a 37 min y el embed de 100, de 15 a más de 25, así que las
    fichas, la señal de tecnología y la alerta de ``run_cli`` no llegaban a
    correr. El tope se comprueba **antes** de empezar cada elemento, nunca a
    mitad: la fase puede pasarse de él lo que tarde el último que empezó.
    """
    if not max_seconds:
        return False
    return time.monotonic() - inicio >= max_seconds


def _marcar_error_inesperado(
    repo: DocumentosRepository, doc: Mapping[str, Any], exc: Exception
) -> None:
    """Saca de ``pending`` un documento que falló fuera de los casos previstos.

    ``fetch_and_extract`` marca ``error`` en los fallos que conoce (descarga,
    extracción). Una excepción inesperada salía sin tocar la fila y la dejaba
    ``pending``: en septiembre de 2026, 64 documentos cuyo texto traía bytes NUL
    (Postgres los rechaza en ``mark_extracted``) se reintentaban cada noche y
    ocupaban de 30 a 53 de los 300 huecos del lote. Si lo que falló es la BD
    (caída, o el pool sin conexiones libres), el documento se queda ``pending``:
    no es culpa suya y lo reintenta el lote siguiente.
    """
    documento_id = doc.get("id")
    if documento_id is None or isinstance(exc, psycopg.OperationalError):
        return
    try:
        repo.mark_error(int(documento_id), error_detail=f"Error inesperado: {exc}")
    except Exception:
        _contar_error("fetch_marcar_error")
        log.warning("documentos_fetch_mark_error_failed", documento_id=documento_id, exc_info=True)


def _revivir_descargas_fallidas(repo: DocumentosRepository) -> int:
    """Da otro intento a las descargas fallidas a las que les toca.

    Va antes de elegir el lote para que lo revivido entre esa misma noche. Si
    la consulta se cae, la fase sigue con lo que ya estaba ``pending``: revivir
    es un añadido y no puede dejar una noche sin lote.
    """
    try:
        return int(repo.revivir_descargas_fallidas())
    except Exception:
        _contar_error("fetch_revivir")
        log.warning("documentos_fetch_revivir_failed", exc_info=True)
        return 0


def _run_fetch_phase(
    limit: int = _FETCH_BATCH_SIZE,
    max_seconds: float | None = None,
    *,
    casan_regla: CasanRegla | None = None,
) -> dict[str, int]:
    """Descarga + extrae texto de documentos ``pending``, por lotes.

    Cada plataforma (las de ``breaker_para_url``) tiene su cola, en el orden de
    ``list_pendientes``, y ``PLIEGO_FETCH_HILOS`` hilos: la que va lenta o
    rechaza las peticiones no gasta el turno de las demás.

    ``max_seconds`` acota la fase por reloj además de por número (ver
    ``_presupuesto_agotado``): lo que no cabe sigue ``pending`` y se cuenta en
    ``aplazados``.
    """
    from config import settings
    from db.repositories.documentos import DocumentosRepository
    from scraper.resilience import breaker_para_url

    repo = DocumentosRepository()
    revividos = _revivir_descargas_fallidas(repo)
    pendientes = repo.list_pendientes(limit=limit, casan_regla=casan_regla)
    if limit >= 10:
        # Reserva hasta el 10 % (máximo ocho) sin ampliar el lote ni su reloj.
        revisiones = repo.navarra_para_revalidar(limit=limit // 10)
        pendientes = pendientes[: limit - len(revisiones)] + revisiones
    # ``skipped`` (breaker abierto), ``unsupported`` (formato que no sabemos
    # leer, S8.2) y ``aplazados`` (no cupieron en el tope de reloj) se declaran
    # aquí para que el informe del cron tenga siempre la misma forma: un lote
    # entero saltado debe verse como 300 skipped, no como una clave ausente.
    # ``revividos`` no es un resultado más: son descargas fallidas devueltas a
    # ``pending`` antes de elegir el lote, y cada una se cuenta además en el
    # resultado que le toque al reintentarse.
    counts: dict[str, int] = {
        "extracted": 0,
        "error": 0,
        "skipped": 0,
        "unsupported": 0,
        "sin_texto": 0,
        "aplazados": 0,
        "revividos": revividos,
    }
    if not pendientes:
        return counts
    colas: dict[pybreaker.CircuitBreaker, deque[DocumentoPendiente]] = {}
    for doc in pendientes:
        colas.setdefault(breaker_para_url(str(doc["uri"])), deque()).append(doc)

    hilos = max(1, settings.PLIEGO_FETCH_HILOS)
    inicio = time.monotonic()
    with ThreadPoolExecutor(max_workers=hilos * len(colas), thread_name_prefix="fetch") as pool:
        tandas = [
            # Con el contexto del job: sin él los logs de cada hilo perderían su run.
            pool.submit(
                contextvars.copy_context().run,
                _vaciar_cola,
                repo,
                circuito,
                cola,
                inicio=inicio,
                max_seconds=max_seconds,
            )
            for circuito, cola in colas.items()
            for _ in range(hilos)
        ]
        for tanda in tandas:
            for status, n in tanda.result().items():
                counts[status] = counts.get(status, 0) + n

    quedan = {str(circuito.name): len(cola) for circuito, cola in colas.items() if cola}
    if quedan:
        counts["aplazados"] = sum(quedan.values())
        log.info(
            "documentos_fetch_aplazados",
            procesados=len(pendientes) - counts["aplazados"],
            aplazados=counts["aplazados"],
            por_plataforma=quedan,
            max_seconds=max_seconds,
        )
    return counts


def _vaciar_cola(
    repo: DocumentosRepository,
    circuito: pybreaker.CircuitBreaker,
    cola: deque[DocumentoPendiente],
    *,
    inicio: float,
    max_seconds: float | None,
) -> Counter[str]:
    """Un hilo de una plataforma: procesa su cola hasta vaciarla o agotar el reloj.

    Con el circuito abierto espera a que se pueda volver a probar en vez de
    saltarse la cola entera, que se vaciaría en segundos. A la tercera vez
    seguida lo deja: la plataforma no está para descargas esta noche.
    """
    counts: Counter[str] = Counter()
    abierto = 0
    while abierto < _INTENTOS_CON_CIRCUITO_ABIERTO and not _presupuesto_agotado(
        inicio, max_seconds
    ):
        try:
            doc = cola.popleft()
        except IndexError:
            break
        status = _descargar_documento(repo, doc)
        counts[status] += 1
        if status != "skipped" or circuito.current_state != pybreaker.STATE_OPEN:
            abierto = 0
            continue
        abierto += 1
        if abierto < _INTENTOS_CON_CIRCUITO_ABIERTO:
            espera = float(circuito.reset_timeout)
            if max_seconds:
                espera = min(espera, max(0.0, max_seconds - (time.monotonic() - inicio)))
            time.sleep(espera)
    return counts


def _descargar_documento(repo: DocumentosRepository, doc: DocumentoPendiente) -> str:
    """``fetch_and_extract`` sin que un fallo inesperado tumbe la fase."""
    from observability.runtime_metrics import documentos_fetched_total
    from scraper.document_fetcher import fetch_and_extract

    try:
        status = fetch_and_extract(doc)
    except Exception as e:
        _contar_error("fetch")
        log.warning(
            "documentos_fetch_unexpected_error",
            documento_id=doc.get("id"),
            error=str(e),
            exc_info=True,
        )
        # Lo que ya estaba leído se queda como está.
        if not doc.get("sha256_previo") and not doc.get("releer"):
            _marcar_error_inesperado(repo, doc, e)
        status = "error"
    documentos_fetched_total.labels(status=status).inc()
    return status


def _paginas_del_documento(repo: DocumentosRepository, documento_id: int) -> list[tuple[int, int]]:
    """`[(start_offset, page_number)]` del documento, o vacío si no hay páginas.

    Un fallo leyendo las páginas no puede tumbar el embedding: sin páginas los
    chunks se guardan igual y la cita apunta al documento en vez de a la página.
    Si lo que falla es la BD (caída, o el pool sin conexiones libres) sí se
    propaga: el documento se reintenta entero en vez de quedar sin páginas.
    """
    try:
        return repo.inicios_de_pagina(documento_id)
    except psycopg.OperationalError:
        raise
    except Exception:
        _contar_error("embed_paginas")
        log.warning("documentos_embed_paginas_failed", documento_id=documento_id, exc_info=True)
        return []


def _trocear(repo: DocumentosRepository, documento_id: int) -> int:
    """Guarda los chunks de un documento, solo el texto. ``0`` = no tenía."""
    from services.rag.chunking import chunk_text_with_offsets, pagina_de_offset

    texto = (repo.get(documento_id) or {}).get("texto")
    con_offset = chunk_text_with_offsets(texto) if texto else []
    if not con_offset:
        return 0
    inicios = _paginas_del_documento(repo, documento_id)
    return repo.replace_chunks(
        documento_id,
        [c for c, _ in con_offset],
        paginas=[pagina_de_offset(off, inicios) if inicios else None for _, off in con_offset],
    )


def _embeber(repo: DocumentosRepository, documento_id: int) -> int:
    """Guarda el vector de los chunks que ya tiene un documento. ``0`` = no tenía."""
    from config.settings import settings
    from services.embeddings import encode_texts

    textos = repo.textos_de_chunks(documento_id)
    if not textos:
        return 0
    return repo.guardar_vectores(
        documento_id, encode_texts(textos).tolist(), embedding_version=settings.EMBEDDING_VERSION
    )


def _embeber_documentos(
    repo: DocumentosRepository,
    candidatos: list[DocumentoPorTrocear],
    *,
    inicio: float,
    max_seconds: float | None,
    con_vector: bool,
) -> dict[str, int]:
    """Pone el vector a los chunks de cada documento del lote; sin él, los trocea.

    Con :data:`_HILOS_DOCUMENTOS` hilos: casi todo el tiempo es esperar a la BD. Con
    ``max_seconds``, dejan de empezar documentos cuando el reloj de la fase (que
    arrancó en ``inicio``) se agota, y los que faltan se cuentan en ``aplazados``.
    """
    # Uno de cada N por hilo: todos empiezan por lo más pedido. Cada hilo lleva
    # su cuenta, porque ``+=`` sobre un dict compartido pierde sumas.
    partes = [
        {
            "documentos_procesados": 0,
            "chunks_creados": 0,
            "sin_texto": 0,
            "error": 0,
            "aplazados": 0,
        }
        for _ in range(_HILOS_DOCUMENTOS)
    ]
    with ThreadPoolExecutor(max_workers=_HILOS_DOCUMENTOS, thread_name_prefix="chunk") as pool:
        tandas = [
            # Con el contexto del job: sin él los logs de cada hilo perderían su run.
            pool.submit(
                contextvars.copy_context().run,
                _embeber_tanda,
                repo,
                candidatos[i::_HILOS_DOCUMENTOS],
                parte,
                inicio=inicio,
                max_seconds=max_seconds,
                con_vector=con_vector,
            )
            for i, parte in enumerate(partes)
        ]
        for tanda in tandas:
            tanda.result()
    return {clave: sum(parte[clave] for parte in partes) for clave in partes[0]}


def _embeber_tanda(
    repo: DocumentosRepository,
    candidatos: list[DocumentoPorTrocear],
    counts: dict[str, int],
    *,
    inicio: float,
    max_seconds: float | None,
    con_vector: bool,
) -> None:
    """Un hilo de :func:`_embeber_documentos`: su parte del lote, sumada en ``counts``."""
    from observability.runtime_metrics import documento_chunks_total

    for posicion, doc in enumerate(candidatos):
        if _presupuesto_agotado(inicio, max_seconds):
            counts["aplazados"] += len(candidatos) - posicion
            return
        try:
            n = _embeber(repo, doc["id"]) if con_vector else _trocear(repo, doc["id"])
        except Exception as e:
            _contar_error("embed")
            log.warning(
                "documentos_embed_failed", documento_id=doc["id"], error=str(e), exc_info=True
            )
            counts["error"] += 1
            continue
        if not n:
            counts["sin_texto"] += 1
            continue
        counts["documentos_procesados"] += 1
        counts["chunks_creados"] += n
        if con_vector:
            documento_chunks_total.inc(n)


def _run_chunk_phase(
    limit: int = _CHUNK_BATCH_SIZE,
    max_seconds: float | None = None,
    *,
    casan_regla: CasanRegla | None = None,
) -> dict[str, int]:
    """Trocea los documentos ``extracted`` y guarda el texto, sin su vector.

    Es lo que hace buscable un pliego: el Investigador, ``/ask`` y el MCP
    buscan por palabras sobre ``documento_chunks``. Iba en la fase de embed y
    pagaba su ritmo —26 documentos en 15 minutos, unos 4 chunks por segundo, el
    2026-12-24— con 100 documentos nuevos por noche: del 28 de septiembre al 25
    de diciembre de 2026 no se hizo buscable ninguno de los que entraban. No
    necesita el extra ``[ml]``.
    """
    from db.repositories.documentos import DocumentosRepository

    repo = DocumentosRepository()
    candidatos = repo.list_extracted_without_chunks(limit=limit, casan_regla=casan_regla)
    return _embeber_documentos(
        repo, candidatos, inicio=time.monotonic(), max_seconds=max_seconds, con_vector=False
    )


def _run_embed_phase(
    limit: int = _EMBED_BATCH_SIZE, max_seconds: float | None = None
) -> dict[str, int]:
    """Pone el vector a los documentos troceados que no lo tienen o lo tienen viejo.

    El segundo grupo es el re-embedding de C5.7 y va **después** del primero: un
    documento sin vector no sale en la búsqueda por significado, mientras que uno
    con la versión anterior sí lo hace (degradado, pero consistente). Poner el
    re-embedding delante dejaría a los documentos nuevos esperando detrás de una
    migración que puede durar días. Los dos grupos comparten el tope de reloj
    ``max_seconds``, así que el re-embedding solo usa lo que sobra.

    Solo los expedientes en juego (plazo abierto, oportunidad o favorito): antes
    de calcular se retiran los vectores de los que dejaron de estarlo.
    """
    from config.settings import settings
    from db.repositories.documentos import DocumentosRepository

    repo = DocumentosRepository()
    counts = {
        "documentos_procesados": 0,
        "chunks_creados": 0,
        "sin_texto": 0,
        "error": 0,
        "reembebidos": 0,
        "aplazados": 0,
    }

    try:
        log.info("documentos_vectores_retirados", n=repo.retirar_vectores_fuera_de_juego())
    except Exception:
        # Una noche con vectores de más no estropea nada: que no pare la fase.
        _contar_error("retirar_vectores")
        log.warning("documentos_retirar_vectores_failed", exc_info=True)

    candidatos = repo.list_chunks_sin_vector(limit=limit)
    obsoletos: list[DocumentoPorTrocear] = []
    if len(candidatos) < limit and settings.EMBEDDING_VERSION:
        try:
            obsoletos = repo.documentos_con_embedding_obsoleto(
                settings.EMBEDDING_VERSION, limit=limit - len(candidatos)
            )
        except Exception:
            # El job sigue haciendo su trabajo normal en vez de caerse por el añadido.
            _contar_error("embed_obsoletos")
            log.warning("documentos_embed_version_query_failed", exc_info=True)
    if not candidatos and not obsoletos:
        return counts

    from services.embeddings import embeddings_available

    if not embeddings_available():
        # sentence-transformers no instalado (extra [ml] ausente) — se
        # comprueba ANTES del loop (embeddings_available() es una simple
        # comprobación de import, no dispara la carga del modelo) para no
        # contar cada documento del lote como "error" individualmente.
        log.warning("documentos_embed_phase_skipped_no_ml_extra")
        return counts

    inicio = time.monotonic()
    nuevos, viejos = (
        _embeber_documentos(repo, cola, inicio=inicio, max_seconds=max_seconds, con_vector=True)
        for cola in (candidatos, obsoletos)
    )
    counts |= {clave: nuevos[clave] + viejos[clave] for clave in nuevos}
    counts["reembebidos"] = viejos["documentos_procesados"]
    if counts["aplazados"]:
        log.info(
            "documentos_embed_budget_exhausted",
            procesados=counts["documentos_procesados"],
            aplazados=counts["aplazados"],
            max_seconds=max_seconds,
        )
    return counts


def _abiertas_que_casan_reglas() -> CasanRegla:
    """Lo abierto con plazo que casa con alguna regla de vigilancia activa, y de quién es.

    Se calcula una vez por pasada para descarga, troceado y ficha. Si falla,
    las tres fases siguen con las demás prioridades.
    """
    from services.watchlist_rules import abiertas_por_organizacion

    try:
        return abiertas_por_organizacion()
    except Exception as exc:
        log.warning("documentos_facts_rule_match_failed", error=str(exc), exc_info=True)
        return {}


def _run_facts_phase(
    limit: int = _FACTS_BATCH_SIZE,
    max_seconds: float | None = None,
    *,
    casan_regla: CasanRegla | None = None,
    relectura: bool = False,
) -> dict[str, Any]:
    """Extrae fichas tipadas; fail-open por licitación y con gate de gasto.

    Las excepciones son los fallos que se repetirían idénticos en todo lo
    que queda del lote: una credencial rechazada (``LLMAuthError``), un
    modelo que el proveedor ya no sirve (``LLMModelUnavailableError``) o uno
    degradado sin otro que lo confirme (``SinSegundoLectorError``). Cortan
    el lote en el primero y dejan la causa en ``counts["credencial_rechazada"]``
    o ``counts["modelo_no_disponible"]`` para que ``run_cli`` la nombre en la
    alerta. Sin presupuesto, o con la IA apagada, también se corta, pero no es un
    error: lo que queda va a ``aplazados``, y ``counts["corte"]`` dice por qué.

    Con ``relectura`` el lote son las fichas «a revisar» y las fallidas que nadie
    más repite, por fecha de cierre (``list_relecturas``), y para al gastar medio
    presupuesto del día o del mes.

    Mientras el gasto conste en Postgres o en Redis y no llegue a esa mitad
    (``queda_medio_presupuesto``), se leen ``PLIEGO_FACTS_HILOS`` a la vez y el lote
    suma ``PLIEGO_FACTS_EXTRA`` abiertas. Si no consta, solo ``limit``, de una en una,
    y ninguna relectura: el tope mensual no frenaría nada.

    ``max_seconds`` acota la fase por reloj (``_presupuesto_agotado``): las
    licitaciones que no caben se cuentan en ``aplazados`` y siguen pendientes.
    """
    from config import settings

    # Any: contadores enteros más la causa textual del corte, si lo hubo.
    counts: dict[str, Any] = {
        "procesadas": 0,
        "error": 0,
        "disabled": 0,
        "aplazados": 0,
    }
    if not settings.PLIEGO_FACTS_ENABLED:
        counts["disabled"] = 1
        return counts

    from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
    from llm.budget import LLMBudgetExceeded, get_budget_guard, queda_medio_presupuesto
    from llm.providers import LLMAuthError, LLMModelUnavailableError
    from services.modelos_llm import modelo_para
    from services.rag.fact_sheet import (
        TERMINOS_DE_CRITERIOS,
        RespuestaVaciaError,
        SinSegundoLectorError,
        extract_fact_sheet,
        pregunta_vigente,
    )
    from services.tech_signal import ingest_llm_technologies

    con_margen = queda_medio_presupuesto()
    counts["presupuesto_compartido"] = get_budget_guard().compartido()
    repo = TenderFactSheetsRepository()
    if relectura:
        pendientes = repo.list_relecturas(
            limit=limit, reintento_dias=settings.PLIEGO_FACTS_REINTENTO_DIAS
        )
    else:
        if casan_regla is None:
            casan_regla = _abiertas_que_casan_reglas()
        counts["casan_regla"] = len(casan_regla)
        pendientes = repo.list_pending_licitaciones(
            extraction_version=pregunta_vigente().version,
            limit=limit + (settings.PLIEGO_FACTS_EXTRA if con_margen else 0),
            casan_regla=casan_regla,
            reintento_dias=settings.PLIEGO_FACTS_REINTENTO_DIAS,
            max_cerradas=limit,
            terminos_de_criterios=TERMINOS_DE_CRITERIOS,
        )
    cola = deque(pendientes)
    # Solo se leen con medio presupuesto del día y del mes por delante.
    condicionadas = set(pendientes if relectura else pendientes[limit:])
    de_partida = modelo_para("fichas", settings.PLIEGO_FACTS_MODEL) if pendientes else None
    sin_respuesta: list[str] = []
    repetidas: set[str] = set()
    cerrojo = threading.Lock()  # ``counts`` y las listas de arriba son de todos los hilos
    cortado = threading.Event()
    inicio = time.monotonic()

    def _leer_cola() -> None:
        while cola and not cortado.is_set() and not _presupuesto_agotado(inicio, max_seconds):
            try:
                licitacion_id = cola.popleft()
            except IndexError:  # otro hilo se llevó la última
                return
            if licitacion_id in condicionadas and not queda_medio_presupuesto():
                # shortcut: 5 min sin Postgres ni Redis retiran este hilo, reintentar si pasa a menudo
                cola.appendleft(licitacion_id)
                return
            try:
                record = extract_fact_sheet(
                    licitacion_id,
                    model=settings.PLIEGO_FACTS_MODEL,
                )
            except LLMBudgetExceeded as exc:
                # Los demás hilos topan solos en su siguiente petición.
                cola.appendleft(licitacion_id)
                with cerrojo:
                    counts["corte"] = exc.motivo
                return
            except (LLMAuthError, LLMModelUnavailableError, SinSegundoLectorError) as exc:
                # Del run #50 (2026-08-31) al #60 (2026-09-10) cada licitación del
                # lote repitió el mismo 401 y quedó con su ficha en `failed`, que la
                # manda al final de la cola de pendientes; el run #72 (2026-09-22)
                # hizo lo mismo con un modelo retirado. Cortando aquí solo pagan las
                # que ya estaban en marcha.
                cortado.set()
                auth = isinstance(exc, LLMAuthError)
                with cerrojo:
                    counts["error"] += 1
                    counts["credencial_rechazada" if auth else "modelo_no_disponible"] = str(exc)
                log.error(
                    f"documentos_facts_{'auth_rejected' if auth else 'model_unavailable'}",
                    licitacion_id=licitacion_id,
                    pendientes_sin_procesar=len(cola),
                    error=str(exc),
                )
                return
            except Exception as exc:
                _contar_error("facts")
                log.warning(
                    "documentos_facts_failed",
                    licitacion_id=licitacion_id,
                    error=str(exc),
                    exc_info=True,
                )
                # Las que gastaron las respuestas vacías hasta el relevo son las de
                # más demanda: se repiten una vez, ya, con el modelo que sirve.
                vacia = isinstance(exc, RespuestaVaciaError)
                relevado = (
                    vacia and modelo_para("fichas", settings.PLIEGO_FACTS_MODEL) != de_partida
                )
                with cerrojo:
                    counts["error"] += 1
                    if vacia and licitacion_id not in repetidas:
                        repetidas.add(licitacion_id)
                        sin_respuesta.append(licitacion_id)
                    if relevado:
                        # Delante: al final, tras el extra, no les llegaría el turno.
                        cola.extendleft(reversed(sin_respuesta))
                        sin_respuesta.clear()
                continue
            with cerrojo:
                counts["procesadas"] += 1
            try:
                ingest_llm_technologies(record)
            except Exception as exc:
                _contar_error("facts_tecnologias")
                log.warning(
                    "documentos_facts_tech_ingest_failed",
                    licitacion_id=licitacion_id,
                    error=str(exc),
                    exc_info=True,
                )

    hilos = max(1, settings.PLIEGO_FACTS_HILOS) if con_margen else 1
    with ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="facts") as pool:
        # Con el contexto del job: sin él los logs de cada hilo perderían su run.
        tandas = [pool.submit(contextvars.copy_context().run, _leer_cola) for _ in range(hilos)]
        for tanda in tandas:
            tanda.result()

    if cola and not cortado.is_set():
        counts["aplazados"] = len(cola)
        log.info(
            "documentos_facts_budget_exhausted",
            procesadas=counts["procesadas"],
            aplazados=counts["aplazados"],
            max_seconds=max_seconds,
            corte=counts.get("corte"),
        )
    return counts


def facts_failed_systemically(counts: Mapping[str, object]) -> bool:
    """True si la fase de fichas no sirvió de nada por una causa común.

    Mismo criterio que ``llm_tech_labeling.batch_failed_systemically``: una
    ficha que el modelo no sabe extraer es normal y se cuenta como error
    suelto; que el lote entero falle sin dejar ni una ficha no lo es. Una
    credencial rechazada o un modelo retirado lo son siempre, aunque antes del
    corte se hubiera extraído alguna ficha: la corrida siguiente fallará entera
    con la misma key o el mismo modelo.
    """
    if counts.get("credencial_rechazada") or counts.get("modelo_no_disponible"):
        return True
    return bool(counts.get("error")) and not counts.get("procesadas")


def _run_actas_phase(limit: int, max_seconds: float | None = None) -> dict[str, int]:
    """Lee las actas en PDF que nadie ha leído y guarda quién se presentó (fail-open por acta).

    Es todo el mercado: las de los expedientes que alguien sigue van antes, por la cola
    (``services.puntuaciones_acta.encolar_pendientes``). Como las fichas, sin que conste el
    gasto se leen ``limit``, de una en una; con margen se suman ``PLIEGO_ACTAS_EXTRA``,
    que se dejan para otro día al llegar a medio presupuesto, y van
    ``PLIEGO_FETCH_HILOS`` a la vez, que es lo que se le descarga a la vez a una misma
    plataforma.

    shortcut: las actas en PDF de la PSCP solo se leen si la fase cae en su horario de
    robots (18:00-07:00 UTC), y ``pliegos.yml`` corre de día; bajarlas en la pasada de
    ``scraper.actas_plataforma`` si se quieren esas actas.
    """
    from config import settings
    from db.repositories.puntuaciones_acta import PuntuacionesActaRepository
    from llm.budget import LLMBudgetExceeded, queda_medio_presupuesto
    from llm.providers import LLMAuthError, LLMModelUnavailableError
    from scheduler.worker import registrar_colaboradores_extraccion
    from scraper.actas_plataforma import prefijo_en_pausa
    from services.puntuaciones_acta import EXTRACTION_VERSION, extraer_puntuaciones

    registrar_colaboradores_extraccion()
    con_margen = queda_medio_presupuesto()
    pendientes = PuntuacionesActaRepository().actas_de_mercado(
        extraction_version=EXTRACTION_VERSION,
        limit=limit + (settings.PLIEGO_ACTAS_EXTRA if con_margen else 0),
        sin_prefijo=prefijo_en_pausa(),
    )
    cola = deque(pendientes)
    condicionadas = set(pendientes[limit:])
    counts: Counter[str] = Counter()
    cortado = threading.Event()
    inicio = time.monotonic()

    def _leer(licitacion_id: str) -> str:
        try:
            return extraer_puntuaciones(licitacion_id, model=settings.PLIEGO_FACTS_MODEL)
        except LLMBudgetExceeded:
            cortado.set()
            return "sin_presupuesto"
        except (LLMAuthError, LLMModelUnavailableError):
            cortado.set()  # a las demás les pasaría lo mismo
            return "error"
        except Exception as exc:
            _contar_error("actas")
            log.warning("documentos_acta_fallida", licitacion_id=licitacion_id, error=str(exc))
            return "error"

    def _leer_cola() -> list[str]:
        resultados = []
        while cola and not cortado.is_set() and not _presupuesto_agotado(inicio, max_seconds):
            try:
                licitacion_id = cola.popleft()
            except IndexError:  # otro hilo se llevó la última
                break
            if licitacion_id in condicionadas and not queda_medio_presupuesto():
                cola.appendleft(licitacion_id)
                break
            resultados.append(_leer(licitacion_id))
        return resultados

    hilos = max(1, settings.PLIEGO_FETCH_HILOS) if con_margen else 1
    with ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="actas") as pool:
        tandas = [pool.submit(contextvars.copy_context().run, _leer_cola) for _ in range(hilos)]
        for tanda in tandas:
            counts.update(tanda.result())
    counts["aplazados"] = len(cola)
    return dict(counts)


def _run_tech_signal_phase(
    limit: int = _TECH_SIGNAL_BATCH_SIZE,
    *,
    licitacion_ids: list[str] | None = None,
    max_seconds: float | None = None,
) -> dict[str, int]:
    """Puntúa (keywords) licitaciones con páginas extraídas y sin señal
    vigente, y funde de inmediato la señal de ese lote hacia
    ``ml_tecnologias``. Fail-open por licitación -- una puntuación rota no
    aborta el resto del lote (mismo patrón que ``_run_facts_phase``).

    Con ``licitacion_ids`` puntúa exactamente esas en vez de pedir las
    pendientes (``scripts/medir_etiquetas_tecnologia.py recalcular``).

    ``max_seconds`` acota la fase por reloj (``_presupuesto_agotado``): las
    licitaciones que no caben se cuentan en ``aplazados``, siguen pendientes
    y solo se funde la señal de las que se puntuaron. El 2026-10-30 la fase
    siguió 20 min después de las fichas, sin un log, y pliegos.yml se canceló
    por su ``timeout-minutes``. Un cambio de versión del filtro deja pendiente
    el lote entero (``PLIEGO_TECH_SIGNAL_BATCH``).
    """
    from db.repositories.documentos import DocumentosRepository
    from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
    from observability.runtime_metrics import pliego_tech_signal_total
    from scraper.lineage import current_filter_version
    from services.tech_signal import merge_doc_signals, score_documents

    doc_repo = DocumentosRepository()
    signal_repo = TecnologiaPliegoRepository()
    signal_version = current_filter_version(automaticos=False)
    counts = {"scored": 0, "no_signal": 0, "error": 0, "aplazados": 0}

    pendientes = (
        licitacion_ids
        if licitacion_ids is not None
        else signal_repo.list_licitaciones_pending_signal(
            signal_version=signal_version, limit=limit
        )
    )
    inicio = time.monotonic()
    for posicion, licitacion_id in enumerate(pendientes):
        if _presupuesto_agotado(inicio, max_seconds):
            counts["aplazados"] = len(pendientes) - posicion
            log.info(
                "documentos_tech_signal_budget_exhausted",
                puntuadas=posicion,
                aplazados=counts["aplazados"],
                max_seconds=max_seconds,
            )
            pendientes = pendientes[:posicion]
            break
        try:
            pages = doc_repo.list_pages_by_licitacion(licitacion_id)
            scores = score_documents(pages)
            signal_repo.upsert_signals(
                licitacion_id,
                method="keywords",
                signal_version=signal_version,
                scores=scores,
            )
        except Exception as e:
            counts["error"] += 1
            pliego_tech_signal_total.labels(method="keywords", status="error").inc()
            _contar_error("senal_tecnologia")
            log.warning(
                "tech_signal_score_failed", licitacion_id=licitacion_id, error=str(e), exc_info=True
            )
            continue
        status = "scored" if scores else "no_signal"
        counts[status] += 1
        pliego_tech_signal_total.labels(method="keywords", status=status).inc()

    if pendientes:
        merge_result = merge_doc_signals(licitacion_ids=pendientes)
        counts["merged"] = merge_result["licitaciones_merged"]
    return counts


def _ids_banda_caliente(limit: int) -> list[str]:
    """Top de la banda ``Caliente`` del score genérico (sin perfil de usuario).

    El score no tiene columna que leer —se calcula en
    ``services.analytics.scoring`` sobre el universo vivo—, así que esta fuente
    la pide el job al servicio en vez de a ``db/``.
    """
    from services.analytics.scoring import ScoringFilters, get_scoring

    resultado = get_scoring(ScoringFilters(band="Caliente", limit=limit))
    return [op.id_externo for op in resultado.opportunities]


def _candidatas_resumen(limit: int) -> list[str]:
    """Licitaciones a pre-resumir, por prioridad y sin repetir.

    Orden: seguidas (oportunidad abierta o favorita) → banda ``Caliente`` del
    score → publicadas hoy. Cada fuente es fail-open: si el scoring se cae, las
    seguidas y las de hoy se resumen igual.
    """
    from datetime import UTC, datetime

    from db.resumen_pregen import licitaciones_publicadas_desde, licitaciones_seguidas_abiertas

    inicio_de_hoy = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    fuentes: list[tuple[str, Callable[[], list[str]]]] = [
        ("seguidas", lambda: licitaciones_seguidas_abiertas(limit)),
        ("banda_caliente", lambda: _ids_banda_caliente(limit)),
        ("publicadas_hoy", lambda: licitaciones_publicadas_desde(inicio_de_hoy.isoformat(), limit)),
    ]
    vistas: dict[str, None] = {}
    for nombre, fuente in fuentes:
        if len(vistas) >= limit:
            break
        try:
            ids = fuente()
        except Exception as exc:
            _contar_error("resumen_fuente")
            log.warning(
                "resumen_pregen_fuente_failed", fuente=nombre, error=str(exc), exc_info=True
            )
            continue
        for id_externo in ids:
            vistas.setdefault(id_externo, None)
    return list(vistas)[:limit]


def _run_resumen_pregen_phase(limit: int = _RESUMEN_PREGEN_BATCH_SIZE) -> dict[str, Any]:
    """Calienta el caché del resumen IA para las licitaciones que se van a abrir.

    Fase opcional (``RESUMEN_PREGEN_ENABLED``, mismo patrón que la de fichas) y
    la última del job: va después de fichas y embeddings porque los dos entran
    en el contexto del resumen, y un resumen generado antes quedaría invalidado
    —su firma de estado cambia— por el trabajo de esta misma corrida.

    Solo tiene sentido con caché compartida (Redis): con la de memoria el
    resumen moriría con el proceso del job, y la fase se salta entera en vez de
    pagar por nada. El presupuesto LLM se comprueba **antes de cada**
    licitación con el BudgetGuard global: agotarlo corta el lote, porque un
    usuario que pide su resumen mañana tiene prioridad sobre calentar uno que
    quizá nadie abra. Una credencial rechazada o un modelo retirado también lo
    cortan, por lo mismo que en la fase de fichas.
    """
    from config import settings

    # Any: contadores enteros más la causa textual del corte.
    counts: dict[str, Any] = {
        "generados": 0,
        "vigentes": 0,
        "vacios": 0,
        "no_encontradas": 0,
        "error": 0,
        "disabled": 0,
    }
    if not settings.RESUMEN_PREGEN_ENABLED:
        counts["disabled"] = 1
        return counts

    from services.rag.resumen import RESUMEN_CACHE_NAMESPACE, pregenerar_resumen
    from shared.cache import es_compartida, get_cache

    if not es_compartida(get_cache(RESUMEN_CACHE_NAMESPACE)):
        counts["sin_cache_compartida"] = 1
        log.warning("resumen_pregen_skipped_sin_cache_compartida")
        return counts

    from llm.budget import LLMBudgetExceeded, get_budget_guard
    from llm.providers import LLMAuthError, LLMModelUnavailableError

    guard = get_budget_guard()
    candidatas = _candidatas_resumen(limit)
    counts["candidatas"] = len(candidatas)
    for id_externo in candidatas:
        try:
            guard.check()
        except LLMBudgetExceeded as exc:
            counts["presupuesto_agotado"] = str(exc)
            log.warning("resumen_pregen_budget_exhausted", pendientes=len(candidatas))
            break
        try:
            resultado = pregenerar_resumen(id_externo, model=settings.RESUMEN_PREGEN_MODEL)
        except (LLMAuthError, LLMModelUnavailableError) as exc:
            counts["error"] += 1
            auth = isinstance(exc, LLMAuthError)
            counts["credencial_rechazada" if auth else "modelo_no_disponible"] = str(exc)
            evento = f"resumen_pregen_{'auth_rejected' if auth else 'model_unavailable'}"
            log.error(evento, id_externo=id_externo, error=str(exc))
            break
        except Exception as exc:
            counts["error"] += 1
            _contar_error("resumen")
            log.warning(
                "resumen_pregen_failed", id_externo=id_externo, error=str(exc), exc_info=True
            )
            continue
        clave = {
            "generado": "generados",
            "vigente": "vigentes",
            "vacio": "vacios",
            "no_encontrada": "no_encontradas",
        }[resultado]
        counts[clave] += 1
    return counts


def _run_precalculo_phase() -> None:
    """Pone al día lo que este lote cambia y las pantallas leen ya hecho.

    Sin esto, la lista diría «sin publicar» de un pliego recién bajado, y el Score usaría la
    señal anterior, hasta la ingesta siguiente. Un fallo no tumba el lote, que ya está escrito.
    """
    from services.analytics.scoring import SENAL_TECNICA
    from services.licitaciones_lista import DE_OTRAS_TABLAS

    for pieza in (DE_OTRAS_TABLAS, SENAL_TECNICA):
        try:
            pieza.rehacer()
        except Exception:
            log.warning("documentos_precalculo_failed", metrica=pieza.metrica, exc_info=True)


def run() -> dict[str, Any]:
    """Entry point del job.

    Los límites por fase vienen de ``config.settings`` (PLIEGO_FETCH_BATCH /
    PLIEGO_CHUNK_BATCH / PLIEGO_EMBED_BATCH / PLIEGO_FACTS_BATCH /
    PLIEGO_TECH_SIGNAL_BATCH / RESUMEN_PREGEN_BATCH), igual que los topes de
    reloj de todas menos la del resumen (PLIEGO_FETCH_MAX_SECONDS /
    PLIEGO_CHUNK_MAX_SECONDS / PLIEGO_EMBED_MAX_SECONDS /
    PLIEGO_FACTS_MAX_SECONDS / PLIEGO_TECH_SIGNAL_MAX_SECONDS /
    PLIEGO_ACTAS_MAX_SECONDS / PLIEGO_RELECTURA_MAX_SECONDS); las
    constantes de módulo ``_FETCH_BATCH_SIZE`` etc. quedan como default de
    cada función para quien las invoque directamente (tests, backfills
    manuales) sin pasar por aquí, y sin tope de reloj.
    """
    from config import settings

    casan_regla = _abiertas_que_casan_reglas()
    fetch_result = _run_fetch_phase(
        limit=settings.PLIEGO_FETCH_BATCH,
        max_seconds=settings.PLIEGO_FETCH_MAX_SECONDS,
        casan_regla=casan_regla,
    )
    chunk_result = _run_chunk_phase(
        limit=settings.PLIEGO_CHUNK_BATCH,
        max_seconds=settings.PLIEGO_CHUNK_MAX_SECONDS,
        casan_regla=casan_regla,
    )
    embed_result = _run_embed_phase(
        limit=settings.PLIEGO_EMBED_BATCH, max_seconds=settings.PLIEGO_EMBED_MAX_SECONDS
    )
    facts_result = _run_facts_phase(
        limit=settings.PLIEGO_FACTS_BATCH,
        max_seconds=settings.PLIEGO_FACTS_MAX_SECONDS,
        casan_regla=casan_regla,
    )
    tech_signal_result = _run_tech_signal_phase(
        limit=settings.PLIEGO_TECH_SIGNAL_BATCH,
        max_seconds=settings.PLIEGO_TECH_SIGNAL_MAX_SECONDS,
    )
    _run_precalculo_phase()
    resumen_result = _run_resumen_pregen_phase(limit=settings.RESUMEN_PREGEN_BATCH)
    memoria_result = _run_memoria_organizacion_phase()
    calidad_result = _run_calidad_phase()
    # Si las fichas se cortaron porque el proveedor no sirve, las actas fallarían igual.
    actas_result = {"omitida": 1}
    if not (facts_result.get("disabled") or facts_failed_systemically(facts_result)):
        actas_result = _run_actas_phase(
            limit=settings.PLIEGO_ACTAS_BATCH, max_seconds=settings.PLIEGO_ACTAS_MAX_SECONDS
        )
    # La última: una ficha puede tardar 14 min más que el tope, y así no le quita el
    # turno a nadie.
    relectura_result = _run_relectura_phase(facts_result)
    log.info(
        "documentos_embeddings_job_done",
        fetch=fetch_result,
        chunk=chunk_result,
        embed=embed_result,
        facts=facts_result,
        actas=actas_result,
        relectura=relectura_result,
        tech_signal=tech_signal_result,
        resumen_pregen=resumen_result,
        memoria_organizacion=memoria_result,
        calidad_fichas=calidad_result,
    )
    return {
        "fetch": fetch_result,
        "chunk": chunk_result,
        "embed": embed_result,
        "facts": facts_result,
        "actas": actas_result,
        "relectura": relectura_result,
        "tech_signal": tech_signal_result,
        "resumen_pregen": resumen_result,
        "memoria_organizacion": memoria_result,
        "calidad_fichas": calidad_result,
    }


def _run_relectura_phase(facts: Mapping[str, object]) -> dict[str, Any]:
    """Las fichas «a revisar» y fallidas, con su propio tope diario (ADR-046).

    No puede poner en rojo a las nuevas. Si aquellas se cortaron porque el proveedor
    no sirve, esta fallaría igual; y sin un segundo lector examinado descartaría en
    masa lo dudoso, que es justo lo que tienen estas fichas.
    """
    from config import settings
    from services.modelos_llm import modelo_para, segundo_lector

    if facts.get("disabled") or facts_failed_systemically(facts):
        return {"omitida": 1}
    try:
        if segundo_lector("fichas", modelo_para("fichas", settings.PLIEGO_FACTS_MODEL)) is None:
            log.info("documentos_relectura_sin_segundo_lector")
            return {"omitida": 1}
        return _run_facts_phase(
            limit=settings.PLIEGO_RELECTURA_BATCH,
            max_seconds=settings.PLIEGO_RELECTURA_MAX_SECONDS,
            relectura=True,
        )
    except Exception:
        _contar_error("relectura")
        log.warning("documentos_relectura_failed", exc_info=True)
        return {"error": 1}


def _run_calidad_phase() -> dict[str, object] | None:
    """La medida semanal de las fichas contra el anuncio; ``None`` si hoy no toca."""
    from services.calidad_fichas import revisar

    try:
        return revisar()
    except Exception:
        _contar_error("calidad_fichas")
        log.warning("documentos_calidad_fichas_failed", exc_info=True)
        return None


def _run_memoria_organizacion_phase() -> dict[str, int]:
    """Vectores para los documentos propios que se indexaron sin ellos (ADR-040).

    Este job no lee esos documentos ni sabe de qué organización son: el
    servicio entra a cada una con su ámbito. Va la última y no puede tumbar a
    las demás fases, que son las del corpus público.
    """
    from services.memoria_organizacion import completar_embeddings

    try:
        return completar_embeddings()
    except Exception:
        _contar_error("memoria_organizacion")
        log.warning("documentos_memoria_organizacion_failed", exc_info=True)
        return {"adjuntos": 0, "fragmentos": 0, "errores": 1}


# ── CLI ───────────────────────────────────────────────────────────────────────
#
# Invocado por .github/workflows/pliegos.yml. La lógica vive aquí y no en un
# heredoc del YAML para que pase por ruff/mypy/tests como el resto del código.


def _alertar_fichas_fallidas(facts: Mapping[str, object]) -> None:
    """Log de error y alerta que nombra la causa del fallo de la fase de fichas."""
    from observability.alerts import notify

    causa = facts.get("credencial_rechazada") or facts.get("modelo_no_disponible")
    if causa:
        cuerpo = f"{causa}. El lote de fichas se cortó ahí: el resto habría fallado igual."
    else:
        cuerpo = (
            f"Las {facts.get('error')} extracciones del lote fallaron sin dejar "
            "ninguna ficha; el motivo de cada una está en `documentos_facts_failed` "
            "en el log del run."
        )
    log.error("documentos_embeddings_cli_facts_failed", facts=dict(facts))
    notify(
        "error",
        "Pliegos: fallo sistémico en la fase de fichas",
        cuerpo,
        procesadas=facts.get("procesadas"),
        error=facts.get("error"),
    )


def _alertar_gasto_sin_constancia() -> None:
    """Avisa, una vez por semana, de que no se sabe cuánto lleva gastado la IA este mes.

    Del 22 de diciembre de 2026 al 2 de enero de 2027 solo constaba en Redis, que los
    runners no alcanzaban, y el lote se quedó en el mínimo todas las noches.
    """
    from observability.alerts import notify

    notify(
        "warn",
        "Pliegos: no consta el gasto de IA del mes",
        "No se ha podido leer ni en la base (tabla gasto_ia_diario) ni en Redis, así que hoy "
        "solo se ha leído el lote mínimo de fichas y ninguna relectura. El motivo está en el "
        "log del run, en `llm_budget_libro_error`.",
        dedup_key="pliegos:gasto_sin_constancia",
        cooldown_s=7 * 86400,
    )


def run_cli() -> int:
    """Corre el job y falla si el lote entero de fetch o de fichas se cayó.

    Un PDF corrupto suelto es normal y esperado; que **todos** los documentos
    del lote fallen sin ninguno extraído señala un problema sistémico
    (SSRF/red/breaker abierto) que sí debe romper el workflow. Un lote de un solo
    documento no señala nada: el 2027-01-01 el cortafuegos de la plataforma rechazó el
    único de una pasada lanzada a mano con ``fetch_batch`` a 1, y ``master`` salió en rojo.

    ``unsupported`` cuenta como lote procesado (S8.2): un lote entero de
    formatos que no sabemos leer es cobertura que falta —visible en el desglose
    por formato del informe— y no un fallo de la tubería, así que no puede dejar
    el workflow en rojo todas las noches.

    La fase de fichas se juzga con ``facts_failed_systemically``. Hasta el
    2026-09-10 no se miraba: once noches seguidas con todas las llamadas al LLM
    en 401 salieron en verde, porque cada fallo se contaba como error suelto.
    Además del rojo se manda una alerta, que es la que dice la causa: el correo
    de GitHub solo dice que el run falló.

    Las dos comprobaciones se evalúan siempre, aunque la primera ya falle: una
    noche con el fetch y las fichas rotos tiene que avisar de las dos cosas.
    """
    from db.database import init_db
    from scraper.document_fetcher import usar_forkserver

    # Aquí y no en ``run()``: este proceso muere con el lote. El worker, que
    # también llama a ``run()``, se quedaría con el servidor de forks residente.
    usar_forkserver(_PRECARGA_FORKSERVER)
    init_db()
    resumen = run()
    fallo = False

    fetch = resumen["fetch"]
    # Con aplazados u omitidos, un solo error sí puede ser el corte que dejó fuera a los
    # demás. Los revividos no son un resultado: se cuentan otra vez en el suyo.
    documento_suelto = sum(n for clave, n in fetch.items() if clave != "revividos") == 1
    if (
        fetch.get("error")
        and not documento_suelto
        and not (
            fetch.get("extracted")
            or fetch.get("unsupported")
            or fetch.get("sin_texto")
            or fetch.get("sin_cambios")
        )
    ):
        log.error("documentos_embeddings_cli_batch_failed", fetch=fetch)
        fallo = True

    facts = resumen["facts"]
    if facts_failed_systemically(facts):
        _alertar_fichas_fallidas(facts)
        fallo = True
    if facts.get("presupuesto_compartido") is False:
        _alertar_gasto_sin_constancia()

    return 1 if fallo else 0


def report_cli() -> int:
    """Informa del estado de ``documentos``/``documento_chunks``.

    Desde S8 el informe incluye el desglose por formato (``formato_counts``) y
    la ocupación del almacén de binarios: `pliegos.yml` los pide en su resumen
    y son las dos cifras que dicen si la cobertura de formatos y el almacén
    están haciendo su trabajo, sin abrir la consola.

    Incluye además el reparto de chunks por versión de embedding (C5.7):
    durante una migración de modelo es la única forma de saber cuánto queda, y
    sin ella el re-embedding sería un job sin progreso observable.
    """
    from config.settings import settings
    from db.repositories.documentos import DocumentosRepository
    from shared.object_store import store_stats

    repo = DocumentosRepository()
    counts = repo.status_counts()
    log.info("documentos_estado", **counts)

    for fila in repo.formato_counts():
        log.info(
            "documentos_por_formato",
            content_type=fila.get("content_type") or "desconocido",
            total=fila.get("total"),
            extracted=fila.get("extracted"),
            unsupported=fila.get("unsupported"),
            sin_texto=fila.get("sin_texto"),
            error=fila.get("error"),
            pendientes=fila.get("pendientes"),
        )

    stats = store_stats()
    if stats is None:
        log.info("documentos_blob_store_no_medido")
    else:
        log.info("documentos_blob_store", objetos=stats.objetos, bytes=stats.bytes)

    try:
        por_version = repo.chunks_por_version()
    except Exception:
        # El reparto por versión es informativo: si la columna no está todavía
        # (v236 sin aplicar), el informe de estado no debe caerse por ello.
        _contar_error("informe_versiones")
        log.warning("documentos_chunks_por_version_failed", exc_info=True)
        return 0
    pendientes = sum(int(f["n"]) for f in por_version if f["version"] != settings.EMBEDDING_VERSION)
    log.info(
        "documentos_chunks_por_version",
        vigente=settings.EMBEDDING_VERSION,
        pendientes=pendientes,
        reparto={str(f["version"]): int(f["n"]) for f in por_version},
    )
    return 0


if __name__ == "__main__":
    import sys

    _cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if _cmd == "run":
        sys.exit(run_cli())
    elif _cmd == "report":
        sys.exit(report_cli())
    else:
        log.error(
            "documentos_embeddings_unknown_command",
            cmd=_cmd,
            usage="python -m scheduler.jobs.documentos_embeddings [run|report]",
        )
        sys.exit(2)
