"""Cliente LLM unificado — despacha al proveedor correcto según el modelo.

Interfaz pública:
    stream_llm_response(question, docs, model, keywords, *,
                        history=None, mode="general", max_tokens=None,
                        fallback=True, stop=None) -> Iterator[str]
    provider_for(model) -> str  # "openai" | "anthropic" | "nvidia" | "unknown"

Los prompts y el montaje de mensajes (system + historial + contexto) viven en
``llm/prompts.py``; los providers solo reciben ``(system, messages)``.

Hardening (B11):
    - Valida ``model`` contra ``AVAILABLE_MODELS`` — lanza ``ValueError`` si desconocido.
    - Valida longitud de ``question`` (3-2000 chars), cantidad de docs (<=50)
      y el historial de conversación (<=20 mensajes de <=4000 chars).
    - Prometheus histogram ``llm_request_duration_seconds`` para latencia end-to-end.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING

from llm.catalogo import MARGEN_RAZONAMIENTO, es_candidato, familia_de
from llm.prompts import ChatMessage, PromptMode, build_messages
from llm.providers import LLMAuthError, LLMModelUnavailableError
from observability.errores import ContadorDeErrores
from observability.logging import get_logger
from observability.runtime_metrics import llm_client_errores_total

if TYPE_CHECKING:
    from prometheus_client import Counter, Histogram

log = get_logger(__name__)

#: ``llm_client_errores_total{paso}``: lo que este módulo captura sin propagar
#: (un candidato de la cadena que falla, el presupuesto que no se alimenta).
#: ``LlmClientErroresCapturados`` en alert_rules.yml.
_contar_error = ContadorDeErrores("llm_client", llm_client_errores_total)

#: Lo que lanza ``prometheus_client`` al registrar una métrica: ``ImportError``
#: sin la librería (D2: la instalación mínima no la trae) y ``ValueError`` si el
#: nombre ya está registrado en el ``REGISTRY`` (un ``importlib.reload``).
_FALLOS_DE_REGISTRO = (ImportError, ValueError)

# ── Configuración de modelos ───────────────────────────────────────────────────

# Prefijos para despacho de proveedor
_OPENAI_PREFIXES = ("gpt-", "o1-", "o3-")
_ANTHROPIC_PREFIXES = ("claude-",)

# NVIDIA NIM expone una API compatible con OpenAI. Los modelos llegan con formato
# "namespace/modelo" (p. ej. "nvidia/nemotron-3.5-super-vl-120b-a12b"), y el "/" en
# el nombre actúa como discriminador frente a los modelos OpenAI/Anthropic.
# El endpoint es configurable vía NVIDIA_BASE_URL para apuntar a un gateway propio.
_NVIDIA_BASE_URL = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

# Modelos mostrados en el selectbox del dashboard y aceptados por el endpoint /ask.
#
# Los modelos NVIDIA NIM se validaron contra el catálogo vivo
# (GET https://integrate.api.nvidia.com/v1/models, público, sin auth) el
# 2026-09-24. NVIDIA retira modelos sin aviso: `deepseek-ai/deepseek-v4-pro` —
# el default anterior — llegó a su end-of-life el 2026-08-07T09:00Z y desde
# entonces devuelve 410, lo que dejó la IA caída seis días en silencio. Antes de
# tocar esta lista, verificá contra ese endpoint que el id sigue existiendo.
#
# Segundo caso, esta vez detectado por el canary y no por usuarios:
# `z-ai/glm-5.2` desapareció del catálogo el 2026-09-02 (con él, el namespace
# `z-ai` entero: no queda ningún GLM que ofertar). Era el segundo eslabón de
# `FALLBACK_MODELS`, así que se sustituyó allí — ver el comentario de esa lista.
#
# Tercero, también por el canary: `minimaxai/minimax-m3` ya no está en el
# catálogo el 2026-09-10 (el 2026-09-05 seguía; tampoco queda otro MiniMax). No
# estaba en `FALLBACK_MODELS`, así que solo sale de la oferta.
#
# Cuarto, y esta vez se llevó el default: `deepseek-ai/deepseek-v4-flash-0731`
# llegó a su EOL el 2026-09-21T08:00Z y desde entonces devuelve 410. `/ask`
# tiene `FALLBACK_MODELS` y pasa al eslabón siguiente, pero la ficha del
# pliego, el etiquetado de tecnologías y el guion de oferta van sin fallback
# (persisten el modelo que los generó) y fallaron en todas las llamadas. Su
# sucesor en el catálogo, `deepseek-ai/deepseek-v4.1-flash`, no devolvió ni las
# cabeceras en 150 s en dos intentos del 2026-09-24, así que no entra en la
# oferta hasta que responda: un modelo colgado es peor que uno retirado, que al
# menos falla rápido.
#
# Quinto, y otra vez el default, pero con otra forma: `nvidia/nemotron-3-super-
# 120b-a12b` respondía 200 el 2026-10-20 a las 05:00 y desde ese mediodía el
# endpoint de chat devuelve 404, mientras `/v1/models` lo sigue listando (el
# canary dio `ok` el 2026-10-21, cuatro minutos después de un 404). La ficha
# del pliego y el etiquetado de tecnologías fallaron enteros (issue #523);
# `/ask` siguió viva porque su fallback pasó a `nemotron-3-ultra`, que
# respondió 200 en producción ese mismo día. Estar en el catálogo no prueba
# que el modelo se sirva.
#
# Sexto, y otra vez el default con la misma forma: `nvidia/nemotron-3-ultra-
# 550b-a55b` da 404 en el chat desde el 2026-12-20 ~13:47Z y sigue listado. Se
# llevó también la cadena, porque era el único NIM. El 2026-12-21 se probaron
# con una extracción real los ocho candidatos del catálogo: responden bien
# `nemotron-3.5-super-vl` (2,1 s) y `nemotron-3.5-lightning` (1,2 s);
# `qwen/qwen4-35b-a3b` acierta pero tarda ~30 s; los de z-ai, minimax, moonshot
# y stepfun no contestaron en 50 s. Desde entonces hay dos NIM, y la ficha, el
# etiquetado y el guion piden el que se sirve (`llm/disponibilidad.py`).
#
# Los modelos NIM marcados abajo como "razonamiento" generan una traza de
# reasoning ANTES de la respuesta final, y esa traza consume el presupuesto de
# `max_tokens` del provider (900 en /ask, 1500 en /resumen). Si la traza se lo
# come entero, el stream llega vacío y /ask degrada — mismo síntoma que un
# proveedor caído. Se controla con `chat_template_kwargs`, que este cliente SÍ
# envía desde 2026-09-06 (ver `REASONING_TEMPLATE_KWARGS` más abajo).
AVAILABLE_MODELS: list[str] = [
    # ── NVIDIA NIM (free tier: sin coste, limitado por RPM/créditos de la key) ─
    # 120B / 12B activos. Razonamiento.
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    # 30B / 3B activos: el respaldo rápido. Razonamiento.
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    # ── Proveedores de pago (requieren OPENAI_API_KEY / ANTHROPIC_API_KEY) ────
    # Los más baratos de cada uno. Los dos razonan por defecto y aquí van sin
    # razonar (`OPENAI_REASONING_EFFORT`, `ANTHROPIC_THINKING`). Sustituyen desde
    # el 2026-12-25 a gpt-3.5-turbo (retirado el 2026-10-23), claude-sonnet-4-5
    # (el 2026-11-30), gpt-4o y gpt-4o-mini (se retiran el 2027-01-14).
    "gpt-6-luna",
    "claude-haiku-5-5",
]

# Modelo por defecto cuando el cliente no especifica uno.
# Criterio: el NIM más capaz de los que responden (ver el sexto caso, arriba).
# Los prompts de `llm/prompts.py` se afinaron contra DeepSeek y después contra
# `nemotron-3-super`: la calidad con este modelo se mide con `make eval-llm`,
# no se da por hecha.
#
# `config/settings.py` (PLIEGO_FACTS_MODEL, LLM_TECH_LABELING_MODEL),
# `config/settings_resumen.py` y `api/routes/_ask_schemas.py` repiten este valor como
# literal; `tests/test_llm_client.py` comprueba que no se desincronizan.
DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

# Cadena de fallback cuando el modelo pedido falla ANTES de emitir el primer
# token (excepción del provider o stream vacío — el síntoma exacto del EOL de
# deepseek-v4-pro, que dejó la IA caída seis días devolviendo 410 en silencio).
# Solo se intentan los modelos cuyo proveedor tiene API key configurada, y
# nunca se cambia de modelo a mitad de respuesta: con tokens ya emitidos el
# error se propaga tal cual. El orden es coste ascendente dentro de "fiable":
# segundo NIM gratuito primero, después los de pago baratos.
#
# Los dos NIM comparten proveedor y key: cubren la retirada de un modelo, no una
# caída de NVIDIA. Eso solo lo cubre poner OPENAI_API_KEY o ANTHROPIC_API_KEY, y
# solo para el chat y los resúmenes: la ficha, el etiquetado y el guion usan
# siempre un modelo de NVIDIA (ADR-044).
FALLBACK_MODELS: list[str] = [
    DEFAULT_MODEL,
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "gpt-6-luna",
    "claude-haiku-5-5",
]

_PROVIDER_KEY_ENV: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
}

# ── Modo non-thinking de los NIM de razonamiento ───────────────────────────
#
# Registro EXPLÍCITO, no una heurística sobre el nombre. Un `"nemotron" in
# model` funcionaría hoy y mentiría el día que NVIDIA publique un nemotron sin
# traza de razonamiento, o un modelo de razonamiento con otro nombre: el fallo
# sería un stream vacío intermitente, que es exactamente el síntoma que este
# diccionario existe para eliminar. Cada entrada se apunta a mano al añadir un
# modelo a `AVAILABLE_MODELS`, y `tests/test_llm_chat_template_kwargs.py`
# comprueba que ningún modelo del catálogo se queda sin decisión consciente.
#
# El valor es el que espera la plantilla de chat del servidor NIM; `thinking:
# False` suprime la traza y deja el `max_tokens` entero para la respuesta.
# Verificado contra las model cards de NVIDIA el 2026-09-06: si NVIDIA cambia
# la clave, el síntoma vuelve a ser el stream vacío, no un 400, así que
# `make eval-llm` con uno de estos modelos es la comprobación real.
REASONING_TEMPLATE_KWARGS: dict[str, dict[str, bool]] = {
    # Comprobado contra el endpoint el 2026-12-21: sin la clave, la misma
    # extracción gasta 835 tokens en vez de 135, y lightning agota los 900 y
    # devuelve vacío.
    "nvidia/nemotron-3.5-super-vl-120b-a12b": {"thinking": False},
    "nvidia/nemotron-3.5-lightning-30b-a3b": {"thinking": False},
}

# Lo mismo en los proveedores de pago, cada uno con su parámetro: razonan por
# defecto y el razonamiento sale del mismo `max_tokens`.
OPENAI_REASONING_EFFORT: dict[str, str] = {"gpt-6-luna": "none"}
ANTHROPIC_THINKING: dict[str, dict[str, str]] = {"claude-haiku-5-5": {"type": "disabled"}}


def chat_template_kwargs_for(model: str) -> dict[str, bool] | None:
    """Argumentos de plantilla de chat para ``model``, o ``None``.

    Devuelve algo distinto de ``None`` **solo** para los modelos NIM de
    razonamiento: `chat_template_kwargs` es una extensión de NIM/vLLM y
    mandársela a OpenAI o a Anthropic es un 400.
    """
    kwargs = REASONING_TEMPLATE_KWARGS.get(model)
    if kwargs is None and (familia := familia_de(model)):
        kwargs = familia.kwargs or None
    return dict(kwargs) if kwargs is not None else None


#: Lo que se espera a un candidato de ``llm/catalogo.py`` cuando nadie puede
#: contestar por él (los trabajos por lotes): los hay que tardan 30 s en empezar.
_ESPERA_CANDIDATO = 90.0


# Límites de entrada
#
# ``MAX_QUESTION_LEN`` acota lo que teclea un usuario en /ask. Las plantillas
# internas (ficha de pliego, clasificación, resumen) NO son input de usuario y
# viajan por los modos de ``_INTERNAL_PROMPT_MODES`` con su propio tope,
# ``MAX_INTERNAL_QUESTION_LEN``: cuando compartían el límite de usuario, el
# crecimiento de la plantilla de extracción (v3) rompió la ficha entera en
# silencio con «La pregunta excede el máximo de 2000 caracteres». El tope
# interno existe igualmente —una plantilla desbocada debe fallar en tests, no
# facturarse— pero deja holgura real. Ver
# ``tests/test_tender_fact_sheet.py::test_extraction_question_fits_llm_limit``.
MAX_QUESTION_LEN = 2000
MAX_INTERNAL_QUESTION_LEN = 12_000
_INTERNAL_PROMPT_MODES: frozenset[str] = frozenset({"extraction", "clasificacion", "resumen"})
_MIN_QUESTION_LEN = 3
_MAX_DOCS = 50
_MAX_HISTORY_MESSAGES = 20
_MAX_HISTORY_CONTENT_LEN = 4000

# ── Precio por millón de tokens (USD): (input, output) ────────────────────────
_PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    # NVIDIA NIM — en el free tier de build.nvidia.com estas llamadas no se
    # facturan (el límite son los créditos y el RPM de la key). Aun así llevan
    # precio NOCIONAL de referencia, por dos motivos: `_record_usage` solo
    # alimenta el BudgetGuard si el modelo está en este dict, así que un 0.0
    # dejaría el breaker de coste sin contar nada; y si algún día se pasa a un
    # plan de pago el control ya está puesto. Son estimaciones por clase de
    # modelo, no tarifas publicadas: ajustar al plan real que se contrate.
    "nvidia/nemotron-3.5-super-vl-120b-a12b": (0.20, 0.80),
    "nvidia/nemotron-3.5-lightning-30b-a3b": (0.06, 0.24),
    # Tarifas publicadas, consultadas el 2026-12-25. Claude Haiku 5.5 sube a
    # (0.50, 2.50) con más de 100.000 tokens de entrada, que aquí no se alcanzan.
    "gpt-6-luna": (0.10, 0.50),
    "claude-haiku-5-5": (0.10, 0.50),
}


def _precio_de(model: str) -> tuple[float, float] | None:
    """Precio de ``model``; un NIM sin declarar cuenta con el más caro de NVIDIA.

    Los estrena ``services/modelos_llm.py`` sin que nadie toque esta tabla, y uno
    sin precio no alimentaba el presupuesto: gastaba sin que el tope lo viera.
    """
    if model in _PRICE_PER_MTOK:
        return _PRICE_PER_MTOK[model]
    if provider_for(model) != "nvidia":
        return None
    return max(p for m, p in _PRICE_PER_MTOK.items() if provider_for(m) == "nvidia")


# ── Prometheus histogram (opcional — no falla si prometheus no está instalado) ─


def _get_llm_histogram() -> Histogram | None:
    """Devuelve el histogram Prometheus para latencia LLM, o un stub si no disponible."""
    try:
        from prometheus_client import Histogram

        return Histogram(
            "llm_request_duration_seconds",
            "Latencia end-to-end de peticiones LLM (desde llamada hasta primer token)",
            ["model", "provider", "status"],
            buckets=[0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0, 60.0],
        )
    except _FALLOS_DE_REGISTRO:
        log.debug("llm_histogram_init_failed", exc_info=True)
        return None


# Inicialización lazy del histogram para evitar errores en imports tempranos
_llm_histogram: Histogram | None = None
_llm_histogram_init = False

_llm_tokens_counter: Counter | None = None
_llm_cost_counter: Counter | None = None
_llm_counters_init = False


def _histogram() -> Histogram | None:
    global _llm_histogram, _llm_histogram_init
    if not _llm_histogram_init:
        _llm_histogram_init = True
        _llm_histogram = _get_llm_histogram()
    return _llm_histogram


def _get_token_counters() -> tuple[Counter | None, Counter | None]:
    """Devuelve (tokens_counter, cost_counter) o (None, None)."""
    global _llm_tokens_counter, _llm_cost_counter, _llm_counters_init
    if not _llm_counters_init:
        _llm_counters_init = True
        try:
            from prometheus_client import Counter

            _llm_tokens_counter = Counter(
                "llm_tokens_total",
                "Tokens consumidos por el cliente LLM",
                ["model", "provider", "direction", "source"],
            )
            _llm_cost_counter = Counter(
                "llm_cost_usd_total",
                "Coste estimado en USD por llamadas LLM",
                ["model", "provider"],
            )
        except _FALLOS_DE_REGISTRO:
            log.debug("llm_counters_init_failed", exc_info=True)
    return _llm_tokens_counter, _llm_cost_counter


def _record_usage(model: str, provider: str, usage: dict[str, int]) -> None:
    """Registra tokens y coste en Prometheus si hay datos."""
    if not usage:
        return
    tokens_c, cost_c = _get_token_counters()
    input_tokens = usage.get("input_tokens", 0)
    output_tokens = usage.get("output_tokens", 0)
    source_label = "reported" if usage.get("source", 1) == 0 else "estimated"

    if tokens_c is not None:
        try:
            tokens_c.labels(
                model=model, provider=provider, direction="input", source=source_label
            ).inc(input_tokens)
            tokens_c.labels(
                model=model, provider=provider, direction="output", source=source_label
            ).inc(output_tokens)
        except ValueError:
            # `Counter.inc` rechaza cantidades negativas: un proveedor que
            # reporta un uso negativo no puede romper el stream ya servido.
            log.warning(
                "llm_tokens_metric_rejected",
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                exc_info=True,
            )

    precio = _precio_de(model)
    if precio is not None:
        price_in, price_out = precio
        cost = (input_tokens * price_in + output_tokens * price_out) / 1_000_000
        if cost_c is not None:
            try:
                cost_c.labels(model=model, provider=provider).inc(cost)
            except ValueError:
                log.warning("llm_cost_metric_rejected", model=model, cost=cost, exc_info=True)
        # Alimenta el presupuesto (RFC llm-dependencia-gestionada) con el mismo
        # cálculo que nutre llm_cost_usd_total. Best-effort: nunca rompe el stream.
        try:
            from llm.budget import get_budget_guard

            get_budget_guard().record(cost)
        except Exception:
            # Best-effort a propósito (nunca rompe un stream ya servido), pero a
            # warning y contado: un acumulador que no se alimenta deja el tope
            # de LLM_BUDGET_* sin poder cortar nunca, y en silencio.
            _contar_error("presupuesto")
            log.warning("llm_budget_record_failed", model=model, exc_info=True)
    else:
        log.debug("llm_cost_unknown_model", model=model)


# ── Helpers ────────────────────────────────────────────────────────────────────


def provider_for(model: str) -> str:
    """Devuelve el nombre del proveedor para un modelo dado."""
    if any(model.startswith(p) for p in _OPENAI_PREFIXES):
        return "openai"
    if any(model.startswith(p) for p in _ANTHROPIC_PREFIXES):
        return "anthropic"
    # Los modelos de NVIDIA NIM usan la convención "namespace/modelo".
    if "/" in model:
        return "nvidia"
    return "unknown"


def _get_key(env_var: str) -> str:
    """La clave del entorno, o ``""`` si no está."""
    val = os.environ.get(env_var, "")
    if not val:
        log.debug("llm_client.api_key_empty", env_var=env_var)
    return val


def _validate_request(
    question: str,
    docs: Sequence[Mapping[str, object]],
    model: str,
    history: list[ChatMessage] | None = None,
    mode: PromptMode = "general",
) -> None:
    """Valida los parámetros de entrada antes de llamar al proveedor.

    Los modos internos (``_INTERNAL_PROMPT_MODES``) usan el tope de plantilla
    ``MAX_INTERNAL_QUESTION_LEN`` en vez del de usuario: su ``question`` la
    escribe este repo, no un humano en /ask.

    Raises:
        ValueError: Si alguno de los parámetros es inválido.
    """
    if model not in AVAILABLE_MODELS and not es_candidato(model):
        raise ValueError(
            f"Modelo '{model}' no disponible. Modelos soportados: {', '.join(AVAILABLE_MODELS)}"
        )
    max_question_len = (
        MAX_INTERNAL_QUESTION_LEN if mode in _INTERNAL_PROMPT_MODES else MAX_QUESTION_LEN
    )
    if not question or len(question) < _MIN_QUESTION_LEN:
        raise ValueError(f"La pregunta debe tener al menos {_MIN_QUESTION_LEN} caracteres.")
    if len(question) > max_question_len:
        raise ValueError(
            f"La pregunta excede el máximo de {max_question_len} caracteres "
            f"(recibido: {len(question)})."
        )
    if len(docs) > _MAX_DOCS:
        raise ValueError(f"Se proporcionaron {len(docs)} documentos; el máximo es {_MAX_DOCS}.")
    if history:
        # Defensa en profundidad: la API ya limita esto vía Pydantic.
        if len(history) > _MAX_HISTORY_MESSAGES:
            raise ValueError(
                f"El historial tiene {len(history)} mensajes; el máximo es {_MAX_HISTORY_MESSAGES}."
            )
        for msg in history:
            if msg.get("role") not in ("user", "assistant"):
                raise ValueError(f"Rol de historial inválido: {msg.get('role')!r}.")
            if len(msg.get("content", "")) > _MAX_HISTORY_CONTENT_LEN:
                raise ValueError(
                    f"Un mensaje del historial excede {_MAX_HISTORY_CONTENT_LEN} caracteres."
                )


# ── Fallback de proveedor ──────────────────────────────────────────────────────


def provider_key_available(provider: str) -> bool:
    """True si el proveedor tiene API key configurada en el entorno."""
    env_var = _PROVIDER_KEY_ENV.get(provider)
    return bool(env_var and _get_key(env_var))


_llm_fallback_counter: Counter | None = None
_llm_fallback_counter_init = False


def _note_fallback(model: str, reason: str) -> None:
    """Log + métrica cuando un modelo falla sin emitir y se intenta el siguiente."""
    global _llm_fallback_counter, _llm_fallback_counter_init
    log.warning("llm_client.model_failed_trying_fallback", model=model, reason=reason)
    if not _llm_fallback_counter_init:
        _llm_fallback_counter_init = True
        try:
            from prometheus_client import Counter

            _llm_fallback_counter = Counter(
                "llm_fallback_total",
                "Intentos de modelo LLM fallidos antes del primer token",
                ["model", "reason"],
            )
        except _FALLOS_DE_REGISTRO:
            log.debug("llm_fallback_counter_init_failed", exc_info=True)
    if _llm_fallback_counter is not None:
        try:
            _llm_fallback_counter.labels(model=model, reason=reason).inc()
        except ValueError:
            log.warning("llm_fallback_metric_failed", model=model, exc_info=True)


def anotar_llamada(
    model: str, provider: str, status: str, t0: float, usage: dict[str, int]
) -> None:
    """Latencia desde ``t0`` (``time.monotonic``), tokens, coste y presupuesto de una llamada."""
    elapsed = time.monotonic() - t0
    hist = _histogram()
    if hist is not None:
        try:
            hist.labels(model=model, provider=provider, status=status).observe(elapsed)
        except ValueError:
            # Etiquetas que no casan con la declaración: un bug de este
            # módulo, pero en un `finally` no puede tapar la excepción real.
            log.warning("llm_histogram_observe_failed", model=model, exc_info=True)
    _record_usage(model, provider, usage)
    log.debug(
        "llm_client.stream_done",
        model=model,
        provider=provider,
        elapsed_ms=int(elapsed * 1000),
        status=status,
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
    )


def _stream_single_model(
    model: str,
    system: str,
    messages: list[ChatMessage],
    max_tokens: int | None,
    stop: threading.Event | None = None,
    timeout: float | None = None,
) -> Iterator[str]:
    """Stream de UN modelo concreto, con instrumentación de latencia/uso.

    ``timeout`` solo llega a los NIM; ``None`` deja el del provider.
    """
    p = provider_for(model)
    t0 = time.monotonic()
    status = "ok"
    usage: dict[str, int] = {}

    try:
        if p == "openai":
            from llm.providers.openai_provider import stream as _stream_openai

            yield from _stream_openai(
                system,
                messages,
                model,
                _get_key("OPENAI_API_KEY"),
                usage_sink=usage,
                max_tokens=max_tokens,
                reasoning_effort=OPENAI_REASONING_EFFORT.get(model),
                stop=stop,
            )
        elif p == "anthropic":
            from llm.providers.anthropic_provider import stream as _stream_anthropic

            yield from _stream_anthropic(
                system,
                messages,
                model,
                _get_key("ANTHROPIC_API_KEY"),
                usage_sink=usage,
                max_tokens=max_tokens,
                thinking=ANTHROPIC_THINKING.get(model),
                stop=stop,
            )
        elif p == "nvidia":
            # NVIDIA NIM reutiliza el proveedor OpenAI con su base_url propio.
            from llm.providers.openai_provider import _MAX_TOKENS
            from llm.providers.openai_provider import stream as _stream_nvidia

            familia = familia_de(model)
            esfuerzo = familia.esfuerzo if familia else None
            if esfuerzo:
                max_tokens = (max_tokens or _MAX_TOKENS) + MARGEN_RAZONAMIENTO
            yield from _stream_nvidia(
                system,
                messages,
                model,
                _get_key("NVIDIA_API_KEY"),
                usage_sink=usage,
                base_url=_NVIDIA_BASE_URL,
                max_tokens=max_tokens,
                chat_template_kwargs=chat_template_kwargs_for(model),
                stop=stop,
                esfuerzo_nim=esfuerzo,
                timeout=timeout,
            )
        else:
            raise ValueError(f"Proveedor desconocido para modelo '{model}'")
    except Exception:
        status = "error"
        raise
    finally:
        anotar_llamada(model, p, status, t0, usage)


# ── API pública ────────────────────────────────────────────────────────────────


def stream_llm_response(
    question: str,
    docs: Sequence[Mapping[str, object]],
    model: str,
    keywords: list[str],
    *,
    history: list[ChatMessage] | None = None,
    mode: PromptMode = "general",
    max_tokens: int | None = None,
    fallback: bool = True,
    stop: threading.Event | None = None,
    datos_calculados: str = "",
    reservas: Sequence[str] = (),
) -> Iterator[str]:
    """Genera tokens LLM en streaming delegando al proveedor correcto.

    Args:
        question: Pregunta del usuario (3-2000 caracteres).
        docs: Lista de dicts con claves ``id_externo``, ``titulo``,
              ``organo_contratacion``, ``importe``, ``estado``, ``descripcion``
              y opcionalmente ``chunks`` (fragmentos de pliego). Máximo 50.
        model: Nombre del modelo. Debe estar en ``AVAILABLE_MODELS`` o ser de una
            familia admitida (``llm/catalogo.py``).
        keywords: Palabras clave para el extracto contextual.
        history: Historial previo de la conversación (no incluye ``question``).
            Máximo 20 mensajes de 4000 chars; se sanea y trunca en
            ``llm/prompts.py``. No se persiste.
        mode: Modo de prompt — ``general`` (corpus + conocimiento general),
            ``licitacion`` (un expediente con sus pliegos) o ``resumen``.
        max_tokens: Límite de tokens de salida; ``None`` usa el default del
            provider.
        fallback: Con ``True`` (default), si ``model`` falla ANTES de emitir el
            primer token (excepción o stream vacío) se intentan en orden los
            ``FALLBACK_MODELS`` cuyo proveedor tenga API key. Nunca se cambia
            de modelo con tokens ya emitidos. Tras un ``LLMAuthError`` se
            saltan los demás modelos de ese proveedor: comparten la key. Un
            ``LLMModelUnavailableError`` solo descarta ese modelo.
        stop: Señal de parada del consumidor (``/ask`` la activa al vencer su
            timeout o desconectarse el cliente). Con ella activa no se arranca
            ningún intento nuevo del provider ni candidato nuevo del fallback,
            y el generador termina sin tokens y sin propagar el último error:
            quien paró ya no espera respuesta. La lectura HTTP en curso no se
            interrumpe, así que el hilo acaba como mucho un timeout de provider
            (30 s) después. No corta un stream que ya emite: para eso el
            consumidor deja de iterar y cierra el generador. ``None`` (jobs sin
            timeout) conserva el comportamiento de siempre.
        datos_calculados: Cifras contadas en la base que acompañan a ``docs``
            en modo general (``services.investigador.cifras``).
        reservas: Modelos que se intentan detrás de ``FALLBACK_MODELS``, con
            ``fallback=True`` (``services.modelos_llm.aptos``).

    Yields:
        Fragmentos de texto del modelo a medida que llegan.

    Raises:
        ValueError: Si ``model`` no es uno de los anteriores, o si
                    ``question``/``docs``/``history`` están fuera de rango.
        LLMBudgetExceeded: Si el presupuesto está agotado y
                    ``LLM_BUDGET_MODE=enforce`` (RFC llm-dependencia-gestionada).
        LLMAuthError: Si el proveedor rechazó la key (401/403) y ningún
                    candidato posterior emitió nada.
        LLMModelUnavailableError: Si el proveedor ya no sirve el modelo
                    (404/410) y ningún candidato posterior emitió nada. Con
                    ``fallback=False`` es lo que ve quien llama: el nombre del
                    modelo retirado en vez de una respuesta vacía.
    """
    _validate_request(question, docs, model, history, mode)

    # Breaker de coste ANTES de llamar al proveedor: en enforce corta el gasto,
    # en monitor solo instrumenta. Nota: al ser esto un generador, el check corre
    # en la primera iteración; /ask hace además un check eager pre-stream para
    # poder responder 429 antes de abrir el SSE.
    from llm.budget import get_budget_guard

    get_budget_guard().check()

    system, messages = build_messages(
        question,
        docs,
        keywords,
        mode=mode,
        history=history,
        datos_calculados=datos_calculados,
    )

    candidates = [model]
    if fallback:
        candidates = list(dict.fromkeys([model, *FALLBACK_MODELS, *reservas]))
    timeout = None if fallback or model in AVAILABLE_MODELS else _ESPERA_CANDIDATO

    last_error: Exception | None = None
    # Proveedores cuya key ya rechazó un candidato de esta misma petición: la
    # rechazará igual para cualquier otro de sus modelos, así que la cadena salta
    # directamente al siguiente proveedor en vez de gastar otra llamada.
    rechazados: set[str] = set()
    for position, candidate in enumerate(candidates):
        proveedor = provider_for(candidate)
        if proveedor in rechazados:
            continue
        # El modelo pedido se intenta siempre (si le falta la key, su stream
        # vacío activa el fallback); los de la cadena solo si tienen key.
        if position > 0 and not provider_key_available(proveedor):
            continue
        emitted = False
        try:
            for chunk in _stream_single_model(
                candidate, system, messages, max_tokens, stop, timeout
            ):
                emitted = True
                yield chunk
        except Exception as exc:
            if emitted:
                # Con tokens ya entregados no hay fallback limpio: propagar.
                raise
            # Si el siguiente candidato responde, esta excepción no llega a nadie:
            # sin el traceback aquí, un proveedor roto por un bug propio (no por
            # la red) solo se vería como `reason=error` en llm_fallback_total.
            _contar_error("modelo_fallido")
            log.warning("llm_client.model_raised", model=candidate, exc_info=True)
            last_error = exc
            if isinstance(exc, LLMAuthError):
                rechazados.add(proveedor)
                reason = "auth"
            elif isinstance(exc, LLMModelUnavailableError):
                # A diferencia de la key, el retiro es de ese modelo: los demás
                # del mismo proveedor siguen siendo candidatos.
                reason = "unavailable"
            else:
                reason = "error"
        else:
            if emitted:
                return
            reason = "empty"
        if stop is not None and stop.is_set():
            # Antes de `_note_fallback`: un candidato que acaba vacío porque su
            # provider vio la parada no es un modelo roto, y contarlo en
            # `llm_fallback_total` ensuciaría la señal que vigila la cadena.
            log.info("llm_client.stopped", model=candidate, reason=reason)
            return
        _note_fallback(candidate, reason)

    # Ningún candidato emitió: si hubo excepción se propaga la última; si todos
    # devolvieron vacío se termina sin tokens (los consumidores ya degradan
    # ese caso — evento SSE ``degraded`` en /ask, error explícito en los jobs).
    if last_error is not None:
        raise last_error
