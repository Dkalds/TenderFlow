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

Los cuerpos viven en ``_ask_schemas.py``, la recuperación del contexto en
``_ask_contexto.py`` y el generador SSE en ``_ask_sse.py``.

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

import threading
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from api.concurrency import run_db, run_io, run_ml
from api.cupo_busqueda import cupo_de_busqueda, textos_de_ficha
from api.identidad import id_vigente, resolver_id_externo
from api.routes._ask_contexto import (
    _contexto_de_la_ficha,
    _fuentes_documentos,
    _fuentes_organizacion,
    _huella_contexto,
    _prepare_ask_context,
)
from api.routes._ask_schemas import AskModelInfo, AskRequest, ResumenRequest
from api.routes._ask_sse import _EventoSse, _stream_sse
from api.routes.dual_auth import require_any_auth
from api.scopes import organizacion_para_citas, scopes_del_principal
from api.tenancy import require_organization
from config.settings import settings
from db.connection import fijar_techo_de_sentencia
from llm.prompts import ChatMessage, PromptMode
from observability.logging import get_logger
from shared.identity import Principal, sujeto_del_principal

log = get_logger(__name__)

router = APIRouter(tags=["ask"])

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
    "fecha_limite",
    "url",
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
    agotada, o con la IA apagada, respondemos 429 (``api/errors.py``) sin llamar
    al proveedor ni hacer retrieval (RFC llm-dependencia-gestionada). En monitor
    los topes solo instrumentan.

    Se verifica el tope global y el del propio usuario, para que una cuenta que
    agota su cuota no arrastre a las demás.

    ``check()`` habla con Redis (``INCRBYFLOAT``), así que va al threadpool: en
    el event loop dejaba esperando a todos los endpoints del proceso.
    """
    from llm.budget import get_budget_guard

    await run_io(get_budget_guard().check, sujeto_del_principal(user), _budget_org(user))


def _validate_model(model: str) -> None:
    from llm.client import AVAILABLE_MODELS

    if model not in AVAILABLE_MODELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Modelo '{model}' no disponible. Usa GET /api/v1/ask/models.",
        )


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
    datos_calculados = ""
    if request.ficha is not None and not request.expedientes():
        mode: PromptMode = "general"
        declarados: list[_EventoAsk] = []
        docs, datos_calculados, recuperacion_fallida = await run_db(
            _contexto_de_la_ficha, request.ficha, request.question, request.top_k
        )
    else:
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
    if mode in ("licitacion", "comparacion"):
        ask_meta["cobertura"] = [fila for doc in docs for fila in doc.get("cobertura", [])]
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
        prompt_version=prompt_version(
            contexto.mode, has_corpus_context=bool(contexto.docs or contexto.datos_calculados)
        ),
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
    from llm.client import MAX_QUESTION_LEN, stream_llm_response
    from services.modelos_llm import aptos
    from services.rag.citas import INSTRUCCIONES_CITAS

    keywords = [w for w in request.question.split() if len(w) > 3][:10]
    # El coste solo se conoce dentro de llm/client.py::_record_usage, que no
    # ve al usuario. Se corre en un thread con contexto propio (to_thread lo
    # copia), así que dejar ahí el sujeto lo atribuye sin filtrarlo a otras
    # requests.
    bind_budget_subject(scope_key)
    # C2.9: sin esto el cubo de la organización se comprueba pero nunca
    # se alimenta, y un tope que no acumula no corta nunca.
    bind_budget_org(org_key)
    pregunta = request.question
    if contexto.mode in ("licitacion", "comparacion"):
        con_instrucciones = f"{pregunta}\n\n{INSTRUCCIONES_CITAS}"
        if len(con_instrucciones) <= MAX_QUESTION_LEN:
            pregunta = con_instrucciones
    return stream_llm_response(
        question=pregunta,
        docs=contexto.docs,
        model=request.model,
        keywords=keywords,
        history=contexto.history,
        mode=contexto.mode,
        stop=stop,
        datos_calculados=contexto.datos_calculados,
        reservas=aptos("etiquetado"),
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
    from services.rag.citas import SIN_RESPALDO, con_respaldo, requiere_cita
    from shared.cache import LLM_CACHE_TTL_SECONDS

    _validate_model(request.model)
    contexto = await _preparar_contexto_y_eventos_ask(
        request,
        semantica=semantica,
        organizacion_citas=organizacion_citas,
    )
    documental = contexto.mode in ("licitacion", "comparacion")
    validar = documental or bool(request.expedientes())
    exigir = validar and await run_io(requiere_cita, request.question)
    # El corpus general de una recuperación degradada no acredita el expediente pedido.
    chunks = [c for doc in contexto.docs for c in doc.get("chunks") or []] if documental else []
    if exigir and documental and not chunks:
        estado_cache = _EstadoCacheAsk(cache=None, clave=None, respuesta=SIN_RESPALDO)
    else:
        estado_cache = await _consultar_cache_ask(request, contexto, leer_cache=not request.force)

    if estado_cache.respuesta is not None:
        texto_cacheado = estado_cache.respuesta

        def _factory(stop: threading.Event) -> Iterator[str]:
            del stop
            respuesta = iter([texto_cacheado])
            return con_respaldo(respuesta, chunks, exigir=exigir) if validar else respuesta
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
            if validar:
                stream = con_respaldo(stream, chunks, exigir=exigir)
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
                    if texto == SIN_RESPALDO:
                        return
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
        429: {
            "description": "Presupuesto LLM agotado (LLM_BUDGET_MODE=enforce) o, con `ficha`, "
            "varias búsquedas de la cuenta a la vez"
        },
    },
)
async def ask_question(
    request: Request,
    body: AskRequest,
    user: Principal = Depends(require_organization()),
) -> StreamingResponse:
    """Responde preguntas con contexto del corpus o de una licitación concreta.

    Sin ``id_externo``: el contexto son los expedientes de la búsqueda del
    Investigador, con un fragmento de pliego cada uno; si el corpus no cubre la
    pregunta, el modelo responde con conocimiento general indicándolo. Con ``ficha``: los
    contratos que cumplen esos filtros y sus cifras, sin buscar la pregunta. Con
    ``id_externo``: el contexto es esa licitación (anuncio + fragmentos de pliegos).
    ``messages`` habilita la conversación multi-turno.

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

    ficha = None if body.expedientes() else body.ficha
    if ficha is not None:
        # Son las consultas de la lista del Investigador: con su techo y su cupo.
        fijar_techo_de_sentencia(settings.API_ANALYTICS_STATEMENT_TIMEOUT_MS or 15_000)
    async with cupo_de_busqueda(request, user, *textos_de_ficha(ficha)):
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
    # devolvían 404 en silencio, mientras sus rutas hermanas
    # (/documentos, /ficha-pliego…) sí los aceptaban.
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
    from services.modelos_llm import aptos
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

    from services.rag.citas import SIN_RESPALDO, con_respaldo
    from shared.cache import aget_cache

    chunks = doc.get("chunks") or []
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
        "cobertura": ctx.get("cobertura", []),
        "documentos": [
            {"tipo": d.get("tipo"), "filename": d.get("filename"), "status": d.get("status")}
            for d in ctx["documentos"]
        ],
    }

    if cached_text is not None:
        # Hit: se sirve el texto persistido como un único evento, sin proveedor.
        def _factory(stop: threading.Event) -> Iterator[str]:
            return con_respaldo(iter([cached_text]), chunks, exigir=False)

    else:

        def _factory(stop: threading.Event) -> Iterator[str]:
            # Ver _stream_ask: sujeto y organización viajan por contexto hasta
            # _record_usage, que es donde se conoce el coste real.
            bind_budget_subject(scope_key)
            bind_budget_org(org_key)

            def _generate_and_cache() -> Iterator[str]:
                parts: list[str] = []
                stream = stream_llm_response(
                    question=RESUMEN_QUESTION,
                    docs=[doc],
                    model=body.model,
                    keywords=[],
                    mode="resumen",
                    max_tokens=RESUMEN_MAX_TOKENS,
                    stop=stop,
                    reservas=aptos("etiquetado"),
                )
                for token in con_respaldo(stream, chunks, exigir=False):
                    parts.append(token)
                    yield token
                # Solo se cachea un stream completo con contenido: los caminos
                # degradados (vacío, excepción, timeout) no dejan entrada.
                texto = "".join(parts).strip()
                if texto and texto != SIN_RESPALDO:
                    try:
                        cache.set(cache_key, texto, ttl=RESUMEN_CACHE_TTL_SECONDS)
                    except Exception:
                        log.debug("resumen.cache_set_failed", exc_info=True)

            return _generate_and_cache()

    generator = _stream_sse(
        _factory,
        degraded_docs,
        pre_events=[{"resumen_meta": resumen_meta}],
        post_event=_construir_post_event_ask([doc]),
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
