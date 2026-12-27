"""Endpoints IA — POST /api/v1/ask y POST /api/v1/licitaciones/{id}/resumen

``/ask`` responde preguntas en lenguaje natural con soporte de conversación
multi-turno (``messages``). Sin ``id_externo`` el contexto son los expedientes
que encuentra la búsqueda del Investigador, cada uno con un fragmento de su
pliego si lo tiene (modo general: si el corpus no cubre la pregunta, el
modelo responde con conocimiento general indicándolo). Con ``id_externo`` el
contexto es esa licitación concreta: metadatos del anuncio + fragmentos de sus
pliegos (``services/rag/context.py``). Con ``ids_externos`` (hasta tres, F2.8)
la pregunta es cruzada: el contexto se reparte entre los expedientes, se declara
en ``ask_meta`` y cada cita del evento ``sources`` lleva su expediente.

``/licitaciones/{id_externo}/resumen`` genera un resumen ejecutivo
estructurado de la oportunidad y su pliego (streaming; cacheado por firma de
estado — documentos + ficha verificada + metadatos — con ``force`` para
regenerar).

Ambos requieren API-key con scope ``ask:read`` o sesión activa.

Ejemplo::

    curl -X POST /api/v1/ask \\
         -H "X-API-Key: sk-..." \\
         -H "Content-Type: application/json" \\
         -d '{"question": "¿Y qué solvencia técnica exige?",
              "messages": [{"role": "user", "content": "Resume los criterios"},
                            {"role": "assistant", "content": "Los criterios son..."}],
              "id_externo": "EXP-2024-001"}'

Respuesta: ``text/event-stream`` con fragmentos del modelo + evento ``[DONE]``.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncGenerator, Callable, Collection, Generator, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from api.concurrency import run_db, run_io, run_ml
from api.identidad import id_vigente, resolver_id_externo
from api.routes.dual_auth import require_any_auth
from api.scopes import organizacion_para_citas, scopes_del_principal
from api.tenancy import require_organization
from config import settings
from llm.prompts import ChatMessage, PromptMode
from observability.logging import get_logger
from services.investigador.consulta import Filtro
from shared.identity import Principal, sujeto_del_principal

log = get_logger(__name__)

router = APIRouter(tags=["ask"])

_MAX_Q_LEN = 500
_DEFAULT_TOP_K = 5
_MAX_TOP_K = 20
_MAX_HISTORY_MESSAGES = 20
_MAX_HISTORY_CONTENT_LEN = 4000
#: F2.8 — expedientes por pregunta cruzada. Tres es lo que cabe en el
#: presupuesto de contexto con un mínimo de pliego por expediente; con más, cada
#: uno llegaría al modelo con dos fragmentos y la comparación sería de títulos.
_MAX_EXPEDIENTES = 3

# El prompt, la clave de caché y el armado del contexto del resumen viven en
# `services/rag/resumen.py`: el job nocturno los usa para pre-generar, y una
# segunda copia aquí haría que calentara claves que esta ruta nunca lee.

# Campos que viajan en el evento SSE ``degraded`` (fallback sin síntesis LLM).
# Aditivo al stream, NO al DTO (RFC llm-dependencia-gestionada §3.5).
_DEGRADED_DOC_FIELDS = (
    "id_externo",
    "titulo",
    "organo_contratacion",
    "importe",
    "estado",
    "fecha_publicacion",
    "url",
)


# ── Schemas ───────────────────────────────────────────────────────────────────


class ChatMessageDTO(BaseModel):
    """Mensaje del historial de conversación (multi-turno)."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=_MAX_HISTORY_CONTENT_LEN)


class AskRequest(BaseModel):
    """Cuerpo de la petición de preguntas en lenguaje natural."""

    question: str = Field(
        ..., min_length=3, max_length=_MAX_Q_LEN, description="Pregunta en lenguaje natural"
    )
    messages: list[ChatMessageDTO] | None = Field(
        default=None,
        max_length=_MAX_HISTORY_MESSAGES,
        description=(
            "Historial previo de la conversación (no incluye la pregunta actual). "
            "No se persiste en el servidor."
        ),
    )
    model: str = Field(
        # Mantener sincronizado con llm.client.DEFAULT_MODEL (lo comprueba
        # tests/test_llm_client.py).
        default="nvidia/nemotron-3.5-super-vl-120b-a12b",
        description="Modelo LLM a usar. Ver /api/v1/ask/models para modelos disponibles.",
    )
    top_k: int = Field(
        default=_DEFAULT_TOP_K,
        ge=1,
        le=_MAX_TOP_K,
        description=(
            "Número de licitaciones a recuperar como contexto. Se ignora si se envía id_externo."
        ),
    )
    # Los cuatro filtros tienen la forma de los de `SemanticSearchRequest`: el
    # Investigador manda el mismo objeto a sus dos modos, y con `str | None`
    # aquí preguntar con una CCAA o una tecnología marcadas era un 422.
    ccaa: list[str] = Field(
        default_factory=list,
        description=(
            "Filtra el contexto del corpus por CCAA (multi-valor). Solo aplica sin "
            "id_externo/ids_externos. Por compatibilidad acepta también una cadena, "
            "que se lee como CSV."
        ),
    )
    tecnologia: list[str] = Field(
        default_factory=list,
        description=(
            "Filtra el contexto del corpus por tecnología (multi-valor): el código se "
            "busca entre las tecnologías de cada licitación. Solo aplica sin "
            "id_externo/ids_externos. Por compatibilidad acepta también una cadena, "
            "que se lee como CSV."
        ),
    )
    fecha_desde: str | None = Field(
        default=None, description="Fecha de publicación desde (YYYY-MM-DD)"
    )
    fecha_hasta: str | None = Field(
        default=None, description="Fecha de publicación hasta (YYYY-MM-DD)"
    )
    interpretar: bool = Field(
        default=True,
        description=(
            "Lee los filtros que diga la propia pregunta (comunidad, importe, fechas, "
            "«abiertas») al recuperar el contexto del corpus, igual que "
            "`/search/semantic`. Solo aplica sin id_externo/ids_externos."
        ),
    )
    omitir: list[Filtro] = Field(
        default_factory=list,
        max_length=8,
        description="Filtros de la pregunta que no se aplican, como en `/search/semantic`.",
    )
    id_externo: str | None = Field(
        default=None,
        description=(
            "ID de una licitación específica: el contexto pasa a ser esa licitación "
            "(metadatos del anuncio + fragmentos de sus pliegos) en lugar del retrieval "
            "de corpus."
        ),
    )
    ids_externos: list[str] | None = Field(
        default=None,
        max_length=_MAX_EXPEDIENTES,
        description=(
            "F2.8 — hasta tres licitaciones para una pregunta cruzada (comparar). El "
            "contexto se reparte entre ellas —el presupuesto por expediente se reduce y "
            "se declara en `ask_meta`— y la respuesta cita cada dato con su expediente. "
            "Compatible con `id_externo`: si llegan los dos, `id_externo` va primero."
        ),
    )
    force: bool = Field(
        default=False,
        description=(
            "Salta la caché de respuestas y vuelve a preguntar al proveedor. "
            "Consume presupuesto: es para cuando la respuesta cacheada se sospecha mala, "
            "no el modo por defecto."
        ),
    )

    @field_validator("ccaa", "tecnologia", mode="before")
    @classmethod
    def _cadena_como_lista(cls, value: object) -> object:
        """La forma anterior del contrato (``str | None``) sigue valiendo.

        El OpenAPI la publicó así, y un cliente con API key que manda
        ``"ccaa": "Madrid"`` o ``null`` no puede empezar a recibir 422. La
        cadena se lee como CSV —la codificación multi-valor del resto de la
        API— y ``null`` como «sin filtro». Cualquier otra cosa la valida el tipo.
        """
        if value is None:
            return []
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @model_validator(mode="after")
    def _limitar_expedientes(self) -> AskRequest:
        if len(self.expedientes()) > _MAX_EXPEDIENTES:
            raise ValueError(f"Como mucho {_MAX_EXPEDIENTES} expedientes por pregunta.")
        return self

    def expedientes(self) -> list[str]:
        """Los expedientes pedidos, sin vacíos ni repetidos, en orden."""
        vistos: list[str] = []
        for bruto in [self.id_externo, *(self.ids_externos or [])]:
            valor = (bruto or "").strip()
            if valor and valor not in vistos:
                vistos.append(valor)
        return vistos


class AskModelInfo(BaseModel):
    """Información sobre los modelos LLM disponibles."""

    models: list[str]
    default: str


class ResumenRequest(BaseModel):
    """Cuerpo de la petición de resumen IA de una licitación."""

    model: str = Field(
        # Mantener sincronizado con llm.client.DEFAULT_MODEL (lo comprueba
        # tests/test_llm_client.py).
        default="nvidia/nemotron-3.5-super-vl-120b-a12b",
        description="Modelo LLM a usar. Ver /api/v1/ask/models para modelos disponibles.",
    )
    force: bool = Field(
        default=False,
        description="Ignora el resumen cacheado y regenera con el proveedor LLM.",
    )


# ── Helpers ───────────────────────────────────────────────────────────────────


def _check_ask_scope(user: Principal) -> None:
    """Scope check para auth por API key (usuarios de sesión siempre permitidos)."""
    if user.get("auth_method") == "api_key":
        scopes = scopes_del_principal(user)
        if "*" not in scopes and "ask:read" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado. Scope insuficiente.",
            )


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


def _budget_org(user: Principal) -> str | None:
    """Organización a la que atribuir el gasto (C2.9).

    La pone ``require_organization``: la de ``?organization_id=`` o, sin ella,
    la personal. El principal de ``require_any_auth`` no la trae, y leerla de
    ahí dejaba el tope por organización sin aplicar en todas las rutas. `None`
    solo con un principal sin resolver: entonces aplican el global y el del
    usuario.
    """
    raw = user.get("organization_id")
    return str(raw) if raw is not None else None


async def _check_budget(user: Principal) -> None:
    """Check eager del presupuesto ANTES de abrir el SSE: con enforce y ventana
    agotada respondemos 429 sin llamar al proveedor ni hacer retrieval
    (RFC llm-dependencia-gestionada). En monitor solo instrumenta.

    Se verifica el tope global y el del propio usuario, para que una cuenta que
    agota su cuota no arrastre a las demás.

    ``check()`` habla con Redis (``INCRBYFLOAT``), así que va al threadpool: en
    el event loop dejaba esperando a todos los endpoints del proceso.
    """
    from llm.budget import LLMBudgetExceeded, get_budget_guard

    try:
        await run_io(get_budget_guard().check, sujeto_del_principal(user), _budget_org(user))
    except LLMBudgetExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc


def _validate_model(model: str) -> None:
    from llm.client import AVAILABLE_MODELS

    if model not in AVAILABLE_MODELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Modelo '{model}' no disponible. Usa GET /api/v1/ask/models.",
        )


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

    Cubre la pregunta, el historial y **la identidad de cada fragmento**, no su
    texto: los chunks ya están identificados por `(documento_id, chunk_index)` y
    hashear su contenido entero costaría megabytes de CPU por request para
    distinguir lo mismo. Un pliego re-indexado cambia los índices de sus chunks,
    así que la entrada se invalida sola.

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
                d.get("id_externo"),
                [
                    (c.get("documento_id"), c.get("chunk_index"), c.get("tipo"))
                    for c in (d.get("chunks") or [])
                ],
            )
            for d in docs
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


#: Un evento SSE de ``/ask``: solo se serializa a JSON, nadie lee sus valores.
type _EventoSse = dict[str, object]


def _sse_event(payload: Mapping[str, object]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _stream_sse(
    stream_factory: Callable[[threading.Event], Iterator[str]],
    degraded_docs: list[dict[str, Any]],
    pre_events: list[_EventoSse] | None = None,
    post_event: Callable[[str], _EventoSse | None] | None = None,
) -> AsyncGenerator[str]:
    """Generator SSE compartido por ``/ask`` y ``/resumen``.

    Envuelve el stream LLM síncrono con ``asyncio.wait_for`` + executor para
    evitar que un LLM colgado bloquee el worker. Ante fallo del proveedor,
    stream vacío (API key ausente) o timeout, degrada a los documentos del
    contexto sin síntesis (evento SSE ``degraded``, RFC llm-dependencia-
    gestionada).

    ``stream_factory`` recibe la señal de parada del stream y tiene que
    pasarla a ``stream_llm_response(stop=...)``. Cancelar la tarea de
    ``to_thread`` no detiene el hilo: sin la señal, tras un timeout o una
    desconexión el hilo seguía recorriendo reintentos y la cadena de fallback
    entera, gastando presupuesto en una respuesta que ya nadie iba a leer.

    ``post_event`` recibe la respuesta completa y devuelve un evento a emitir
    **antes** de ``[DONE]``; es lo que usa C5.3 para las citas, que solo se
    pueden validar cuando el texto ha terminado. Solo se llama en el camino de
    éxito: en una respuesta degradada no hay respuesta que citar, y emitir
    ``sin_fuentes`` ahí diría que el pliego no sostiene algo que el modelo nunca
    llegó a escribir.
    """

    async def _generate() -> AsyncGenerator[str]:
        timeout_seconds = float(settings.ASK_LLM_TIMEOUT_SECONDS)
        loop = asyncio.get_running_loop()
        # Cola thread-safe para pasar (kind, payload) del executor al event loop
        queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        # La activa el event loop cuando deja de leer la cola: timeout o
        # cliente desconectado (el ``finally`` de abajo).
        stop = threading.Event()

        def _run_sync() -> None:
            """Ejecuta el stream LLM en un thread y encola los chunks.

            Con ``stop`` activa el hilo no encola nada más y cierra el stream:
            el cierre corta la respuesta HTTP en curso, y ``stream_llm_response``
            ya no arranca intentos ni candidatos de fallback nuevos.
            """
            emitted = 0
            stream: Iterator[str] | None = None
            try:
                stream = stream_factory(stop)
                for chunk in stream:
                    if stop.is_set():
                        return
                    emitted += 1
                    loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
                if stop.is_set():
                    return
                if emitted == 0:
                    # Providers sin API key/paquete devuelven un iterador vacío
                    # sin lanzar: degradar en vez de cerrar en silencio.
                    loop.call_soon_threadsafe(queue.put_nowait, ("degraded", "empty_response"))
                else:
                    loop.call_soon_threadsafe(queue.put_nowait, ("done", ""))
            except Exception as exc:
                if stop.is_set():
                    # La respuesta ya se entregó degradada (o el cliente se
                    # fue): no hay a quién avisar.
                    log.info("ask.llm_stream_error_after_stop", error=str(exc))
                    return
                log.warning("ask.llm_stream_error_degrading", error=str(exc))
                loop.call_soon_threadsafe(queue.put_nowait, ("degraded", "provider_error"))
            finally:
                if isinstance(stream, Generator):
                    # Cierre explícito, sin esperar al recolector: llega al
                    # provider como GeneratorExit, que libera la conexión y
                    # estima el uso ya generado. Sobre un stream agotado es no-op.
                    stream.close()

        # Solo se acumula cuando hay algo que calcular al final: guardar la
        # respuesta entera en memoria para no usarla sería pagar por nada en el
        # camino más caliente de la API.
        respuesta: list[str] = []

        for event in pre_events or []:
            yield _sse_event(event)

        executor_task = asyncio.ensure_future(asyncio.to_thread(_run_sync))

        try:
            while True:
                # Esperar el siguiente chunk con timeout global
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=timeout_seconds)
                except TimeoutError:
                    # La señal va antes que los eventos: el hilo deja de arrancar
                    # trabajo desde ya, sin esperar a que se escriba la degradación.
                    stop.set()
                    log.error("ask.llm_timeout_degrading", timeout=timeout_seconds)
                    yield _sse_event({"degraded": True, "reason": "timeout", "docs": degraded_docs})
                    yield "data: [DONE]\n\n"
                    return

                if kind == "done":
                    if post_event is not None:
                        try:
                            evento = post_event("".join(respuesta))
                        except Exception:
                            # Un fallo calculando las citas no puede convertir
                            # una respuesta entregada en un stream roto.
                            log.warning("ask.post_event_failed", exc_info=True)
                            evento = None
                        if evento is not None:
                            yield _sse_event(evento)
                    yield "data: [DONE]\n\n"
                    return
                if kind == "degraded":
                    yield _sse_event({"degraded": True, "reason": payload, "docs": degraded_docs})
                    yield "data: [DONE]\n\n"
                    return
                respuesta.append(payload)
                yield f"data: {json.dumps({'text': payload})}\n\n"
        finally:
            # Al hilo que ya corre solo lo detiene ``stop``; la cancelación
            # desengancha la tarea y evita que arranque si aún esperaba hueco
            # en el threadpool.
            stop.set()
            if not executor_task.done():
                executor_task.cancel()

    return _generate()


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


type _EventoAsk = dict[str, Any]


class _CacheLLM(Protocol):
    async def aget(self, key: str) -> object: ...
    def set(self, key: str, value: object, ttl: float = ...) -> None: ...


@dataclass(frozen=True)
class _ContextoPreparadoAsk:
    """Resultado de la fase de recuperación y armado de pre-eventos de ``/ask``."""

    docs: list[_EventoAsk]
    mode: PromptMode
    history: list[ChatMessage]
    degraded_docs: list[_EventoAsk]
    pre_events: list[_EventoSse]
    recuperacion_fallida: bool
    #: Cifras contadas en la base (modo general); ``""`` si no las hay.
    datos_calculados: str = ""


@dataclass(frozen=True)
class _EstadoCacheAsk:
    """Resultado de la fase de consulta de caché de ``/ask``."""

    cache: _CacheLLM | None
    clave: str | None
    respuesta: str | None


async def _preparar_contexto_y_eventos_ask(
    request: AskRequest,
    *,
    semantica: bool,
    organizacion_citas: int | None,
) -> _ContextoPreparadoAsk:
    """Fase 1 de ``_stream_ask``: recuperación del contexto y pre-eventos SSE."""
    # Con la búsqueda por significado, codificar la pregunta es lo único que va
    # al pool de modelos (dos huecos); las consultas, al de la BD, como en
    # ``/search/semantic``.
    if semantica and not request.expedientes():
        from services.investigador.busqueda import codificar_pregunta

        await run_ml(
            codificar_pregunta,
            request.question,
            interpretar_filtros=request.interpretar,
            omitir=request.omitir,
        )
    docs, mode, declarados, recuperacion_fallida = await run_db(
        _prepare_ask_context, request, semantica
    )
    datos_calculados = ""
    if mode == "general" and docs:
        from services.investigador.cifras import cifras_para_ask

        datos_calculados = await run_db(
            cifras_para_ask,
            request.question,
            ccaa=request.ccaa,
            tecnologia=request.tecnologia,
            fecha_desde=request.fecha_desde,
            fecha_hasta=request.fecha_hasta,
            interpretar=request.interpretar,
            omitir=request.omitir,
        )

    history: list[ChatMessage] = [
        {"role": m.role, "content": m.content} for m in request.messages or []
    ]

    # Payload del fallback degradado: los mismos docs del contexto, sin campos
    # internos (_score). El usuario recibe las licitaciones aunque no la prosa.
    degraded_docs: list[_EventoAsk] = [{k: d.get(k) for k in _DEGRADED_DOC_FIELDS} for d in docs]
    fuentes = _fuentes_documentos(docs)

    # Evento aditivo ``ask_meta``: el ámbito EFECTIVO de la respuesta. Importa
    # cuando se pidió ``id_externo`` y el contexto de esa licitación no pudo
    # cargarse: sin este evento el fallback al corpus era silencioso y la UI
    # del detalle presentaba como "sobre este expediente" una respuesta que no
    # lo era.
    ask_meta: _EventoSse = {
        "contexto": mode,
        "id_externo": request.id_externo,
        # Lo que el modelo puede citar, con pliego o sin él: la UI enlaza solo
        # estos ids. `fuentes_documentos` no sirve, trae solo los que lo tienen.
        "ids_contexto": [d["id_externo"] for d in docs if d.get("id_externo")],
    }
    if declarados:
        # F2.8: qué expedientes entraron de verdad, con cuánto pliego cada uno
        # y si su parte del contexto se recortó. Sin esto, una comparación en
        # la que uno de los tres no cargó se leería como una de tres.
        ask_meta["ids_externos"] = [d["id_externo"] for d in declarados]
        ask_meta["expedientes"] = declarados
        ask_meta["truncado"] = any(d.get("truncado") for d in declarados)
    if recuperacion_fallida:
        # La respuesta no se apoya en el corpus porque buscar falló, no porque
        # el corpus no cubra la pregunta: la UI lo dice con esas palabras.
        ask_meta["recuperacion_fallida"] = True

    pre_events: list[_EventoSse] = [{"ask_meta": ask_meta}]
    if fuentes:
        pre_events.append({"fuentes_documentos": fuentes})
    if organizacion_citas is not None:
        propias = await run_db(_fuentes_organizacion, request.question, organizacion_citas)
        if propias is None:
            # `ask_meta` ya está en `pre_events` y aún no ha salido: se anota ahí.
            ask_meta["citas_propias_fallidas"] = True
        elif propias:
            pre_events.append({"fuentes_organizacion": propias})

    return _ContextoPreparadoAsk(
        docs=docs,
        mode=mode,
        history=history,
        degraded_docs=degraded_docs,
        pre_events=pre_events,
        recuperacion_fallida=recuperacion_fallida,
        datos_calculados=datos_calculados,
    )


async def _consultar_cache_ask(
    request: AskRequest,
    contexto: _ContextoPreparadoAsk,
    *,
    leer_cache: bool,
) -> _EstadoCacheAsk:
    """Fase 2 de ``_stream_ask``: consulta la caché de respuestas (C5.5)."""
    # Solo cuando NO hay historial ni recuperación fallida: cachear
    # conversaciones llenaría el almacén de entradas únicas, y cachear una
    # recuperación fallida serviría 24 h una respuesta sin corpus.
    from llm.prompts import prompt_version
    from observability.runtime_metrics import llm_cache_hit_total
    from shared.cache import LLM_NAMESPACE, aget_cache, llm_cache_key

    cacheable = not contexto.history and not contexto.recuperacion_fallida
    if not cacheable:
        return _EstadoCacheAsk(cache=None, clave=None, respuesta=None)

    # La lectura va con `aget`: este cuerpo corre en el event loop. La escritura
    # (`set`) vive en la fábrica de stream, que corre en un hilo.
    cache: _CacheLLM = await aget_cache(LLM_NAMESPACE)
    clave = llm_cache_key(
        modo=contexto.mode,
        modelo=request.model,
        prompt_version=prompt_version(contexto.mode, has_corpus_context=bool(contexto.docs)),
        contexto=_huella_contexto(
            request.question, contexto.history, contexto.docs, contexto.datos_calculados
        ),
    )

    cacheado: str | None = None
    if leer_cache:
        try:
            crudo = await cache.aget(clave)
        except Exception:
            log.debug("ask.cache_get_failed", exc_info=True)
            crudo = None
        if isinstance(crudo, str) and crudo.strip():
            cacheado = crudo

    llm_cache_hit_total.labels(
        modo=contexto.mode, resultado=("hit" if cacheado is not None else "miss")
    ).inc()
    return _EstadoCacheAsk(cache=cache, clave=clave, respuesta=cacheado)


def _abrir_stream_llm_ask(
    request: AskRequest,
    contexto: _ContextoPreparadoAsk,
    *,
    scope_key: str | None,
    org_key: str | None,
    stop: threading.Event,
) -> Iterator[str]:
    """Abre el stream del proveedor atribuyendo el presupuesto al principal y la organización."""
    from llm.budget import bind_budget_org, bind_budget_subject
    from llm.client import stream_llm_response

    keywords = [w for w in request.question.split() if len(w) > 3][:10]
    # El coste solo se conoce dentro de llm/client.py::_record_usage, que no
    # ve al usuario. Se corre en un thread con contexto propio (to_thread lo
    # copia), así que dejar ahí el sujeto lo atribuye sin filtrarlo a otras
    # requests.
    bind_budget_subject(scope_key)
    # C2.9: sin esto el cubo de la organización se comprueba pero nunca
    # se alimenta, y un tope que no acumula no corta nunca.
    bind_budget_org(org_key)
    return stream_llm_response(
        question=request.question,
        docs=contexto.docs,
        model=request.model,
        keywords=keywords,
        history=contexto.history,
        mode=contexto.mode,
        stop=stop,
        datos_calculados=contexto.datos_calculados,
    )


def _construir_post_event_ask(docs: list[_EventoAsk]) -> Callable[[str], _EventoSse | None]:
    """Fase 3b de ``_stream_ask``: validador de citas al terminar el stream (C5.3)."""
    chunks_del_contexto = [c for d in docs for c in (d.get("chunks") or [])]

    def _sources(texto: str) -> _EventoSse | None:
        from services.rag.citas import evento_sources

        return evento_sources(texto, chunks_del_contexto)

    return _sources


async def _stream_ask(
    request: AskRequest,
    scope_key: str | None,
    org_key: str | None = None,
    *,
    semantica: bool = False,
    organizacion_citas: int | None = None,
) -> AsyncGenerator[str]:
    """Prepara contexto + historial, consulta caché y devuelve el stream SSE del LLM."""
    from shared.cache import LLM_CACHE_TTL_SECONDS

    _validate_model(request.model)
    contexto = await _preparar_contexto_y_eventos_ask(
        request,
        semantica=semantica,
        organizacion_citas=organizacion_citas,
    )
    estado_cache = await _consultar_cache_ask(
        request,
        contexto,
        leer_cache=not request.force,
    )

    if estado_cache.respuesta is not None:
        texto_cacheado = estado_cache.respuesta

        def _factory(stop: threading.Event) -> Iterator[str]:
            del stop
            return iter([texto_cacheado])
    else:
        cache = estado_cache.cache
        clave = estado_cache.clave

        def _factory(stop: threading.Event) -> Iterator[str]:
            stream = _abrir_stream_llm_ask(
                request,
                contexto,
                scope_key=scope_key,
                org_key=org_key,
                stop=stop,
            )
            if cache is None or clave is None:
                return stream

            def _generar_y_cachear() -> Iterator[str]:
                partes: list[str] = []
                try:
                    for token in stream:
                        partes.append(token)
                        yield token
                finally:
                    if isinstance(stream, Generator):
                        stream.close()
                # Solo se cachea un stream completo con contenido: los caminos
                # degradados (vacío, excepción, timeout) no dejan entrada.
                texto = "".join(partes).strip()
                if texto:
                    try:
                        cache.set(clave, texto, ttl=LLM_CACHE_TTL_SECONDS)
                    except Exception:
                        log.debug("ask.cache_set_failed", exc_info=True)

            return _generar_y_cachear()

    mode = contexto.mode
    post_event: Callable[[str], _EventoSse | None] | None = None
    if mode in ("licitacion", "comparacion"):
        post_event = _construir_post_event_ask(contexto.docs)

    return _stream_sse(
        _factory,
        contexto.degraded_docs,
        pre_events=contexto.pre_events,
        post_event=post_event,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/ask",
    summary="Pregunta en lenguaje natural (chat multi-turno, RAG + LLM)",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Stream SSE con la respuesta del LLM"},
        400: {"description": "Modelo no disponible o parámetros inválidos"},
        401: {"description": "API key inválida o sin scope ask:read"},
        429: {"description": "Presupuesto LLM agotado (LLM_BUDGET_MODE=enforce)"},
    },
)
async def ask_question(
    body: AskRequest,
    user: Principal = Depends(require_organization()),
) -> StreamingResponse:
    """Responde preguntas con contexto del corpus o de una licitación concreta.

    Sin ``id_externo``: el contexto son los expedientes de la búsqueda del
    Investigador, con un fragmento de pliego cada uno; si el corpus no cubre la
    pregunta, el modelo responde con conocimiento general indicándolo. Con ``id_externo``: el contexto es esa
    licitación (anuncio + fragmentos de pliegos). ``messages`` habilita la
    conversación multi-turno.

    Requiere scope ``ask:read`` (API key) o sesión activa (cookie).
    """
    _check_ask_scope(user)

    # Un id anterior a una re-key pregunta por la licitación vigente. Sin
    # cabecera de aviso: la respuesta es un stream propio (ver `id_vigente`).
    if body.id_externo or body.ids_externos:
        body = body.model_copy(
            update={
                "id_externo": (
                    await id_vigente(body.id_externo, None) if body.id_externo else None
                ),
                "ids_externos": (
                    [await id_vigente(i, None) for i in body.ids_externos]
                    if body.ids_externos
                    else body.ids_externos
                ),
            }
        )

    log.info(
        "ask.request",
        model=body.model,
        top_k=body.top_k,
        question_len=len(body.question),
        n_messages=len(body.messages or []),
        id_externo=body.id_externo,
        n_expedientes=len(body.expedientes()),
        user_id=user.get("user_id"),
    )

    await _check_budget(user)

    # La misma flag que la lista del Investigador: si a quien pregunta le
    # responde la búsqueda por significado, al asistente también.
    semantica = False
    if not body.expedientes():
        from services.investigador.busqueda import semantica_activa

        semantica = await run_db(semantica_activa, user.get("email"))

    generator = await _stream_ask(
        body,
        sujeto_del_principal(user),
        _budget_org(user),
        semantica=semantica,
        organizacion_citas=organizacion_para_citas(user),
    )

    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    # ``:path`` y no el conversor por defecto: hay ``id_externo`` de PLACSP con
    # barras (p.ej. ``PA-S 2026/000058``). Con ``[^/]+`` esos expedientes
    # devolvían 404 en silencio, mientras sus rutas hermanas (/explain,
    # /documentos, /ficha-pliego, /tech-scores…) sí los aceptaban.
    "/licitaciones/{id_externo:path}/resumen",
    summary="Resumen IA de una licitación (oportunidad + pliegos)",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Stream SSE con el resumen generado"},
        400: {"description": "Modelo no disponible"},
        401: {"description": "API key inválida o sin scope ask:read"},
        404: {"description": "Licitación no encontrada"},
        429: {"description": "Presupuesto LLM agotado (LLM_BUDGET_MODE=enforce)"},
    },
)
async def resumen_licitacion(
    body: ResumenRequest,
    user: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> StreamingResponse:
    """Genera (o sirve cacheado) el resumen ejecutivo de la licitación.

    Secciones: qué se licita, órgano y contexto, importe y plazos, requisitos
    clave del pliego, y riesgos/avisos. El primer evento SSE es
    ``resumen_meta`` con ``has_pliego_text``, ``cached`` y el estado de los
    documentos — si no hay texto de pliegos procesado, el resumen se basa solo
    en los metadatos del anuncio y lo indica. Si existe una ficha estructurada
    verificada, sus hechos entran como contexto priorizado.

    El resumen generado se cachea con una firma del estado (documentos +
    ficha + metadatos): mismo estado → misma respuesta sin coste LLM.
    ``force=true`` regenera ignorando el caché.

    Requiere scope ``ask:read`` (API key) o sesión activa (cookie).
    """
    _check_ask_scope(user)
    _validate_model(body.model)

    log.info(
        "resumen.request",
        model=body.model,
        id_externo=id_externo,
        user_id=user.get("user_id"),
    )

    await _check_budget(user)

    from llm.budget import bind_budget_org, bind_budget_subject
    from llm.client import stream_llm_response
    from services.rag.resumen import (
        RESUMEN_CACHE_NAMESPACE,
        RESUMEN_CACHE_TTL_SECONDS,
        RESUMEN_MAX_TOKENS,
        RESUMEN_QUESTION,
        cargar_contexto_resumen,
        resumen_cache_key,
    )

    scope_key = sujeto_del_principal(user)
    org_key = _budget_org(user)

    # Igual que en `/ask`: el armado del contexto (anuncio, documento principal
    # y ficha) toca BD y no puede correr en el event loop.
    loaded_tuple = await run_db(cargar_contexto_resumen, id_externo)
    if loaded_tuple is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Licitación '{id_externo}' no encontrada.",
        )
    ctx, doc, ficha_at = loaded_tuple
    degraded_docs = [{k: doc.get(k) for k in _DEGRADED_DOC_FIELDS}]

    from shared.cache import aget_cache

    # Lectura con `aget` (event loop); la escritura sigue en `_factory`, en un hilo.
    cache = await aget_cache(RESUMEN_CACHE_NAMESPACE)
    cache_key = resumen_cache_key(id_externo, body.model, doc, ctx["documentos"], ficha_at)
    cached_raw = None if body.force else await cache.aget(cache_key)
    cached_text = str(cached_raw) if isinstance(cached_raw, str) and cached_raw.strip() else None

    from observability.runtime_metrics import llm_cache_hit_total

    llm_cache_hit_total.labels(
        modo="resumen", resultado=("hit" if cached_text is not None else "miss")
    ).inc()

    resumen_meta = {
        "has_pliego_text": ctx["has_pliego_text"],
        "truncated": ctx["truncated"],
        "cached": cached_text is not None,
        "documentos": [
            {"tipo": d.get("tipo"), "filename": d.get("filename"), "status": d.get("status")}
            for d in ctx["documentos"]
        ],
    }

    if cached_text is not None:
        # Hit: se sirve el texto persistido como un único evento, sin proveedor.
        def _factory(stop: threading.Event) -> Iterator[str]:
            return iter([cached_text])

    else:

        def _factory(stop: threading.Event) -> Iterator[str]:
            # Ver _stream_ask: sujeto y organización viajan por contexto hasta
            # _record_usage, que es donde se conoce el coste real.
            bind_budget_subject(scope_key)
            bind_budget_org(org_key)

            def _generate_and_cache() -> Iterator[str]:
                parts: list[str] = []
                for token in stream_llm_response(
                    question=RESUMEN_QUESTION,
                    docs=[doc],
                    model=body.model,
                    keywords=[],
                    mode="resumen",
                    max_tokens=RESUMEN_MAX_TOKENS,
                    stop=stop,
                ):
                    parts.append(token)
                    yield token
                # Solo se cachea un stream completo con contenido: los caminos
                # degradados (vacío, excepción, timeout) no dejan entrada.
                texto = "".join(parts).strip()
                if texto:
                    try:
                        cache.set(cache_key, texto, ttl=RESUMEN_CACHE_TTL_SECONDS)
                    except Exception:
                        log.debug("resumen.cache_set_failed", exc_info=True)

            return _generate_and_cache()

    generator = _stream_sse(
        _factory,
        degraded_docs,
        pre_events=[{"resumen_meta": resumen_meta}],
    )

    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/ask/models",
    summary="Modelos LLM disponibles para el endpoint /ask",
)
async def list_ask_models(
    _user: Principal = Depends(require_any_auth),
) -> AskModelInfo:
    """Lista los modelos LLM disponibles para usar en POST /api/v1/ask."""
    from llm.client import AVAILABLE_MODELS, DEFAULT_MODEL

    return AskModelInfo(models=AVAILABLE_MODELS, default=DEFAULT_MODEL)
