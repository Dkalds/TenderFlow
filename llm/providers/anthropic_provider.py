"""Proveedor Anthropic (Claude) para el cliente LLM unificado.

Usa la API de Messages con streaming. El catálogo está en ``llm/client.py``.

Requiere ``pip install anthropic`` y la variable ``ANTHROPIC_API_KEY``. El
paquete no está en ``requirements.txt``: sin él, este proveedor no contesta
aunque haya clave.

Los prompts se montan en ``llm/prompts.py`` (fuente única): este módulo recibe
``(system, messages)`` ya construidos y solo gestiona la mecánica de streaming.

Hardening (B11):
    - Timeout de 30 s en la llamada a la API.
    - Retry automático (3 intentos, backoff exponencial) ante errores transitorios.
      Es la única capa: el SDK se crea con ``max_retries=0``.
    - Log de API key missing como warning en vez de silencio.
    - Una key rechazada (HTTP 401/403) **lanza** ``LLMAuthError`` sin reintentar.
    - Un modelo que la API no conoce (HTTP 404/410) **lanza**
      ``LLMModelUnavailableError``, también sin reintentar.
    - Señal de parada (``stop``): con ella activa no se abre ningún intento
      nuevo y el backoff se corta.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator, MutableMapping

from llm.prompts import ChatMessage
from llm.providers import (
    AUTH_HTTP_CODES,
    MODEL_UNAVAILABLE_HTTP_CODES,
    LLMAuthError,
    LLMModelUnavailableError,
    backoff_wait,
    stop_requested,
)
from observability.logging import get_logger

log = get_logger(__name__)

_MAX_TOKENS = 1024
_TEMPERATURE = 0.2
_REQUEST_TIMEOUT = 30.0

# El 408 lo reintentaba el SDK antes de `max_retries=0`; ver `openai_provider`.
_RETRYABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})


def _is_retryable(exc: Exception) -> bool:
    """Determina si la excepción amerita un retry."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    code = getattr(exc, "status_code", None)
    if code in _RETRYABLE_HTTP_CODES:
        return True
    name = type(exc).__name__.lower()
    return any(k in name for k in ("ratelimit", "timeout", "connection", "overload"))


def stream(
    system: str,
    messages: list[ChatMessage],
    model: str,
    api_key: str,
    usage_sink: MutableMapping[str, int] | None = None,
    max_tokens: int | None = None,
    stop: threading.Event | None = None,
    thinking: dict[str, str] | None = None,
) -> Iterator[str]:
    """Streaming Anthropic Messages API con retry y timeout.

    Args:
        system: System prompt ya montado (ver ``llm/prompts.py``).
        messages: Conversación en formato canónico (roles user/assistant
            alternados, primero user — garantizado por ``build_messages``).
        model: Nombre del modelo Anthropic.
        api_key: Clave de API de Anthropic.
        usage_sink: Si se provee, se rellena con input_tokens, output_tokens, source.
        max_tokens: Límite de tokens de salida; ``None`` usa el default del módulo.
        stop: Señal de parada del consumidor; mismo contrato que en
            ``openai_provider.stream``.
        thinking: Parámetro ``thinking`` de la API (``ANTHROPIC_THINKING``);
            ``None`` no lo manda.

    Yields:
        Fragmentos de texto del modelo.
    """
    if not api_key:
        log.warning("llm_anthropic.api_key_missing", model=model)
        return

    try:
        import anthropic  # type: ignore[import-not-found]  # extra opcional `llm` de pyproject, fuera de requirements
    except ImportError:
        log.warning("llm_anthropic.package_not_installed", hint="pip install anthropic")
        return

    prompt_chars = len(system) + sum(len(m["content"]) for m in messages)
    log.debug(
        "llm_anthropic.start",
        model=model,
        n_messages=len(messages),
        estimated_tokens=prompt_chars // 4,
    )

    max_attempts = 3
    last_exc: Exception | None = None
    # Una vez emitido el primer token, un retry re-arranca el stream desde cero y
    # el consumidor recibiría la respuesta parcial y la completa concatenadas: el
    # reintento solo es seguro ANTES del primer chunk emitido.
    yielded = False

    for attempt in range(1, max_attempts + 1):
        if stop_requested(stop):
            # Ver openai_provider: otro intento sería gasto sin lector.
            log.info("llm_anthropic.stopped", model=model, attempt=attempt)
            return
        try:
            # `max_retries=0` por lo mismo que en `openai_provider`: el SDK
            # reintenta 2 veces por defecto dentro de cada llamada y este bucle
            # ya es la capa de retry. Con las dos, un timeout persistente eran
            # 9 peticiones de 30 s (~4,5 min) en vez de 3 (~93 s).
            client = anthropic.Anthropic(
                api_key=api_key,
                timeout=_REQUEST_TIMEOUT,
                max_retries=0,
            )
            with client.messages.stream(
                model=model,
                max_tokens=max_tokens or _MAX_TOKENS,
                system=system,
                messages=list(messages),
                **({"thinking": thinking} if thinking else {}),
            ) as stream_obj:
                output_chars = 0
                try:
                    for text in stream_obj.text_stream:
                        if text:
                            output_chars += len(text)
                            yielded = True  # a partir de aquí el retry ya no es seguro
                            yield text
                except GeneratorExit:
                    # El consumidor cerró a mitad de respuesta (ver
                    # openai_provider). El `with` cierra la respuesta HTTP al
                    # salir; el uso se estima porque `get_final_message()` ya no
                    # se va a llamar y lo generado se factura igual.
                    if usage_sink is not None:
                        usage_sink["input_tokens"] = prompt_chars // 4
                        usage_sink["output_tokens"] = output_chars // 4
                        usage_sink["source"] = 1  # estimated
                    raise
                # Capturar usage real del SDK
                if usage_sink is not None:
                    try:
                        final_msg = stream_obj.get_final_message()
                        usage_sink["input_tokens"] = final_msg.usage.input_tokens
                        usage_sink["output_tokens"] = final_msg.usage.output_tokens
                        usage_sink["source"] = 0  # reported by SDK
                    except Exception:
                        # Fallback: estimar
                        usage_sink["input_tokens"] = prompt_chars // 4
                        usage_sink["output_tokens"] = 0
                        usage_sink["source"] = 1  # estimated
            return  # éxito
        except Exception as exc:
            last_exc = exc
            # Si ya emitimos tokens no reintentamos (duplicaría la respuesta):
            # re-lanzamos para que el consumidor perciba el corte del stream.
            if yielded:
                raise
            status_code = getattr(exc, "status_code", None)
            if status_code in AUTH_HTTP_CODES:
                # Ver `LLMAuthError`: reintentar no arregla una key rechazada, y
                # devolver vacío escondería la causa.
                log.error("llm_anthropic.auth_rejected", model=model, status_code=status_code)
                raise LLMAuthError(model=model, status_code=int(status_code)) from exc
            if status_code in MODEL_UNAVAILABLE_HTTP_CODES:
                # Ver `LLMModelUnavailableError`: un id de modelo que la API ya
                # no conoce falla igual en cada intento.
                log.error("llm_anthropic.model_unavailable", model=model, status_code=status_code)
                raise LLMModelUnavailableError(model=model, status_code=int(status_code)) from exc
            if attempt < max_attempts and _is_retryable(exc):
                wait = 2 ** (attempt - 1)
                log.warning(
                    "llm_anthropic.retry",
                    model=model,
                    attempt=attempt,
                    wait_s=wait,
                    error=str(exc),
                )
                backoff_wait(wait, stop)
            else:
                break

    log.warning(
        "llm_anthropic.failed",
        model=model,
        attempts=max_attempts,
        error=str(last_exc),
    )
