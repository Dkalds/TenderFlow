"""Stream SSE compartido por ``/ask`` y ``/resumen`` (``api/routes/ask.py``)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncGenerator, Callable, Generator, Iterator, Mapping
from typing import Any

from config import settings
from observability.logging import get_logger

log = get_logger(__name__)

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
