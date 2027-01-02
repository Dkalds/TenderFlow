"""Recuperación del contexto de ``/ask``: corpus, licitación concreta y comparación.

Trabajo de BD síncrono: ``api/routes/ask.py`` lo despacha al threadpool.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any

from api.routes._ask_schemas import AskRequest
from config.settings import settings
from db.connection import techo_de_sentencia
from llm.prompts import ChatMessage, PromptMode
from observability.logging import get_logger
from services.investigador.consulta import Filtro
from shared.dates import hoy_peninsular
from shared.dto import Ficha

log = get_logger(__name__)


def _fuentes_organizacion(question: str, organization_id: int) -> list[dict[str, object]] | None:
    """Evento aditivo ``fuentes_organizacion``: citas de documentos propios (ADR-040).

    Extractos literales de lo que la organización indexó, con su fichero, su
    página y su oportunidad. **No** entran en el contexto del modelo ni en la
    huella de la caché de respuestas: van al lado de la respuesta, no dentro.

    ``None`` si la búsqueda **falló**: no rompe la pregunta, pero tampoco se
    presenta como «no hay nada» (``ask_meta.citas_propias_fallidas``).
    """
    try:
        from services.memoria_organizacion import citas

        return [c.model_dump() for c in citas(organization_id, [question])[0]]
    except Exception:
        log.warning("ask.fuentes_organizacion_failed", exc_info=True)
        return None


class _RecuperacionFallida(Exception):
    """La búsqueda del contexto falló: no es lo mismo que no encontrar nada."""


def _retrieve_docs(
    question: str,
    top_k: int,
    *,
    ccaa: list[str],
    tecnologia: list[str],
    fecha_desde: str | None,
    fecha_hasta: str | None,
    interpretar: bool = True,
    omitir: Collection[Filtro] = (),
    semantica: bool = False,
) -> list[dict[str, Any]]:
    """Recupera los expedientes de contexto de una pregunta sobre el corpus.

    Delega en ``services.licitaciones.search_for_ask``, que responde con la
    misma búsqueda que ``/search/semantic`` (anuncios y pasajes de pliego, con
    los filtros que diga la pregunta, y por significado si ``semantica``).

    Si la búsqueda **falla** levanta :class:`_RecuperacionFallida`: hasta
    2026-10 devolvía ``[]`` y el modelo respondía «con conocimiento general»,
    así que una caída de la BD se leía como un corpus que no cubría la pregunta.
    """
    try:
        from services.licitaciones import search_for_ask

        return search_for_ask(
            question,
            top_k,
            ccaa=ccaa,
            tecnologia=tecnologia,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            interpretar=interpretar,
            omitir=omitir,
            semantica=semantica,
        )
    except Exception as exc:
        log.warning("ask.retrieve_docs_failed", error=str(exc))
        raise _RecuperacionFallida from exc


def _contexto_de_la_ficha(
    ficha: Ficha, question: str, top_k: int
) -> tuple[list[dict[str, Any]], str, bool]:
    """Los contratos de una ficha, sus cifras y si la consulta **falló**."""
    from services.investigador.contexto_ficha import contexto_de_ficha

    try:
        # El mismo techo que la lista: son sus consultas.
        with techo_de_sentencia(settings.API_ANALYTICS_STATEMENT_TIMEOUT_MS or 15_000):
            docs, cifras = contexto_de_ficha(ficha, question, hoy=hoy_peninsular(), top_k=top_k)
    except Exception:
        log.warning("ask.contexto_de_ficha_failed", exc_info=True)
        return [], "", True
    return docs, cifras, False


def _fuentes_documentos(docs: list[dict[str, Any]]) -> list[dict[str, object]]:
    """Evento aditivo ``fuentes_documentos``: fragmentos de pliego citables.

    Cada doc puede traer ``chunks`` (el fragmento de pliego del modo general,
    o los del expediente con ``id_externo``); sin ellos el evento no se
    emite — comportamiento idéntico al contrato SSE previo. Los chunks
    viajan tal cual (contrato aditivo: el camino ``id_externo`` añade
    ``tipo``/``filename`` a cada chunk).
    """
    return [
        {
            "id_externo": d.get("id_externo"),
            "titulo": d.get("titulo"),
            "chunks": d["chunks"],
        }
        for d in docs
        if d.get("chunks")
    ]


def _huella_contexto(
    question: str,
    history: list[ChatMessage],
    docs: list[dict[str, Any]],
    datos_calculados: str = "",
) -> str:
    """Huella del contexto exacto que se le va a mandar al modelo (C5.5).

    El texto y la página de los fragmentos seleccionados también cuentan: al
    pasar de trocear al vuelo a leer el índice puede conservarse el identificador
    pero no la página que validará la cita. El presupuesto limita el texto. Del
    anuncio entran todos sus campos: si cambia el estado, el importe o el plazo,
    la respuesta guardada ya no vale.

    El historial entra completo: la misma última pregunta sobre dos
    conversaciones distintas es otra pregunta, y servirle a la segunda la
    respuesta de la primera es exactamente el fallo que una caché mal fechada
    produce. Las cifras calculadas entran por lo mismo: cambian con cada carga
    aunque los expedientes de la muestra sean los de ayer.
    """
    import hashlib

    payload = {
        "c": datos_calculados,
        "q": " ".join((question or "").split()).casefold(),
        "h": [(m.get("role"), m.get("content")) for m in history],
        "d": [
            (
                # Lo que empieza por «_» es de la búsqueda y no llega al modelo.
                {k: v for k, v in d.items() if k != "chunks" and not k.startswith("_")},
                [
                    (
                        c.get("documento_id"),
                        c.get("chunk_index"),
                        c.get("tipo"),
                        c.get("page_number"),
                        c.get("texto"),
                    )
                    for c in (d.get("chunks") or [])
                ],
            )
            for d in docs
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def _presupuesto_por_expediente(n: int) -> tuple[int, int]:
    """``(max_chars, max_chunks)`` de pliego para cada uno de ``n`` expedientes.

    El bloque de contexto tiene un techo por modo (``llm.prompts``); si cada
    expediente se cargara con el presupuesto de uno solo, el tercero no
    llegaría al modelo —``build_context_block`` corta y descarta lo que no
    cabe— y la respuesta compararía dos fingiendo comparar tres. Se reparte
    antes: lo que sobra tras los metadatos y el extracto de cada anuncio, a
    partes iguales.
    """
    from llm.prompts import context_chars_for, excerpt_chars_for
    from services.rag.context import MAX_PLIEGO_CONTEXT_CHARS, MAX_SELECTED_CHUNKS

    n = max(1, n)
    por_anuncio = excerpt_chars_for("comparacion") + 600  # metadatos + cabeceras
    libre = context_chars_for("comparacion") - n * por_anuncio
    max_chars = max(1_000, min(MAX_PLIEGO_CONTEXT_CHARS, libre // n))
    max_chunks = max(3, (MAX_SELECTED_CHUNKS * 2) // (n + 1))
    return max_chars, max_chunks


def _contexto_comparacion(
    ids: list[str], question: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Docs de contexto y declaración por expediente de una pregunta cruzada.

    Cada chunk lleva el ``id_externo`` de su expediente: es lo que deja al
    evento ``sources`` decir de qué expediente sale cada cita.
    """
    from services.rag.context import build_licitacion_context, primary_doc_from_context

    max_chars, max_chunks = _presupuesto_por_expediente(len(ids))
    docs: list[dict[str, Any]] = []
    declarados: list[dict[str, Any]] = []
    for id_externo in ids:
        try:
            ctx = build_licitacion_context(
                id_externo, question, max_chars=max_chars, max_chunks=max_chunks
            )
        except Exception as exc:
            log.warning("ask.comparacion_context_failed", id_externo=id_externo, error=str(exc))
            ctx = None
        if ctx is None:
            declarados.append({"id_externo": id_externo, "encontrado": False})
            continue
        doc = primary_doc_from_context(id_externo, ctx)
        doc["chunks"] = [{**c, "id_externo": id_externo} for c in doc.get("chunks") or []]
        docs.append(doc)
        declarados.append(
            {
                "id_externo": id_externo,
                "encontrado": True,
                "has_pliego_text": bool(ctx["has_pliego_text"]),
                "fragmentos": len(doc["chunks"]),
                "truncado": bool(ctx["truncated"]),
            }
        )
    return docs, declarados


def _prepare_ask_context(
    request: AskRequest,
    semantica: bool = False,
) -> tuple[list[dict[str, Any]], PromptMode, list[dict[str, Any]], bool]:
    """Recupera los documentos de contexto para la pregunta (trabajo de BD).

    Se separa de ``_stream_ask`` para poder despacharla al threadpool: es la
    fase pesada de ``/ask`` (anuncio completo + fragmentos de pliego, o bien
    retrieval FTS + pgvector) y corría en el event loop, bloqueando la API
    entera durante cientos de milisegundos por pregunta. El streaming de tokens
    del LLM ya estaba correctamente aislado en un thread.

    ``semantica`` es la flag ``busqueda_semantica`` de quien pregunta: solo
    cuenta en el modo general, como en la lista del Investigador.

    El tercer elemento declara, en una pregunta cruzada (F2.8), qué expediente
    entró, con cuántos fragmentos y si se recortó. Vacío en los demás modos. El
    cuarto dice si la búsqueda del contexto general **falló** (no si no
    encontró nada).
    """
    mode: PromptMode = "general"
    docs: list[dict[str, Any]] = []
    declarados: list[dict[str, Any]] = []
    expedientes = request.expedientes()

    if len(expedientes) > 1:
        docs, declarados = _contexto_comparacion(expedientes, request.question)
        if len(docs) > 1:
            return docs, "comparacion", declarados, False
        if len(docs) == 1:
            # Solo uno de los pedidos existe: es una pregunta sobre ese
            # expediente y se declara como tal, no como una comparación.
            return docs, "licitacion", declarados, False
        # Ninguno existe: cae al corpus, y `declarados` dice que ninguno cargó.
        docs = []
    elif expedientes:
        request_id = expedientes[0]
        request = request.model_copy(update={"id_externo": request_id})

    if request.id_externo and len(expedientes) <= 1:
        # Contexto de licitación: anuncio completo + fragmentos de pliego
        # relevantes a la pregunta. Si el id no existe se degrada al retrieval
        # general (no romper consumidores que envían ids stale).
        try:
            from services.rag.context import build_licitacion_context, primary_doc_from_context

            ctx = build_licitacion_context(request.id_externo, request.question)
        except Exception as exc:
            log.warning(
                "ask.licitacion_context_failed", id_externo=request.id_externo, error=str(exc)
            )
            ctx = None
        if ctx is not None:
            docs = [primary_doc_from_context(request.id_externo, ctx)]
            mode = "licitacion"

    fallida = False
    if not docs:
        # Modo general: sin docs el LLM responde igualmente con conocimiento
        # general (el prompt indica que no se basa en el corpus).
        try:
            docs = _retrieve_docs(
                question=request.question,
                top_k=request.top_k,
                ccaa=request.ccaa,
                tecnologia=request.tecnologia,
                fecha_desde=request.fecha_desde,
                fecha_hasta=request.fecha_hasta,
                interpretar=request.interpretar,
                omitir=request.omitir,
                semantica=semantica,
            )
        except _RecuperacionFallida:
            docs, fallida = [], True
        mode = "general"

    return docs, mode, declarados, fallida
