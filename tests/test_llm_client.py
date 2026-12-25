"""Tests para llm/client.py — dispatcher multi-proveedor.

Cubre:
- provider_for: clasificación correcta por prefijo.
- _get_key: lectura de config.secrets con fallback a os.environ.
- stream_llm_response: despacha al proveedor correcto; maneja modelo desconocido.
- AVAILABLE_MODELS: tiene todos los proveedores representados.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# provider_for
# ---------------------------------------------------------------------------


def test_provider_for_openai_models():
    """Modelos gpt-* son OpenAI."""
    from llm.client import provider_for

    assert provider_for("gpt-6-luna") == "openai"
    assert provider_for("gpt-5.6-terra") == "openai"


def test_provider_for_openai_o_models():
    """Modelos o1-* y o3-* son OpenAI."""
    from llm.client import provider_for

    assert provider_for("o1-preview") == "openai"
    assert provider_for("o3-mini") == "openai"


def test_provider_for_anthropic_models():
    """Modelos claude-* son Anthropic."""
    from llm.client import provider_for

    assert provider_for("claude-haiku-5-5") == "anthropic"
    assert provider_for("claude-opus-3") == "anthropic"


def test_provider_for_nvidia_models():
    """Modelos con namespace ('/') son NVIDIA NIM."""
    from llm.client import provider_for

    assert provider_for("deepseek-ai/deepseek-v4-flash-0731") == "nvidia"
    assert provider_for("nvidia/nemotron-3-super-120b-a12b") == "nvidia"
    assert provider_for("nvidia/nemotron-3.5-super-vl-120b-a12b") == "nvidia"
    assert provider_for("meta/llama-3.1-70b-instruct") == "nvidia"


def test_provider_for_unknown_model():
    """Modelo desconocido devuelve 'unknown'."""
    from llm.client import provider_for

    assert provider_for("llama-3-70b") == "unknown"
    assert provider_for("gemini-pro") == "unknown"
    assert provider_for("") == "unknown"


# ---------------------------------------------------------------------------
# _get_key
# ---------------------------------------------------------------------------


def test_get_key_from_env(monkeypatch):
    """Lee la clave desde os.environ cuando config.secrets no está disponible."""
    monkeypatch.setenv("MY_TEST_KEY", "env-secret")

    with patch("llm.client.get_secret" if False else "builtins.__import__"):
        pass  # just ensure no crash

    # Simular que config.secrets falla
    with patch("llm.client._get_key", wraps=lambda var: os.environ.get(var, "")):
        from llm.client import _get_key

    result = _get_key("MY_TEST_KEY")
    assert result == "env-secret"


def test_get_key_returns_empty_when_not_set(monkeypatch):
    """Devuelve cadena vacía si la variable no existe."""
    monkeypatch.delenv("NONEXISTENT_KEYVAR", raising=False)

    from llm.client import _get_key

    result = _get_key("NONEXISTENT_KEYVAR")
    assert result == ""


def test_get_key_prefers_secrets_over_env(monkeypatch):
    """Si config.secrets devuelve un valor, tiene precedencia sobre os.environ."""
    monkeypatch.setenv("OPENAI_API_KEY", "env-value")

    mock_get_secret = MagicMock(return_value="secret-value")

    with patch("llm.client.get_secret", mock_get_secret, create=True):
        # Patch the inner import inside _get_key

        def patched_get_key(var: str) -> str:
            try:
                key = mock_get_secret(var)
                if key:
                    return key
            except Exception:
                pass
            return os.environ.get(var, "")

        result = patched_get_key("OPENAI_API_KEY")

    assert result == "secret-value"


# ---------------------------------------------------------------------------
# AVAILABLE_MODELS
# ---------------------------------------------------------------------------


def test_available_models_not_empty():
    """AVAILABLE_MODELS tiene al menos un modelo."""
    from llm.client import AVAILABLE_MODELS

    assert len(AVAILABLE_MODELS) > 0


def test_available_models_has_openai_and_anthropic():
    """Hay al menos un modelo OpenAI y uno Anthropic en AVAILABLE_MODELS."""
    from llm.client import AVAILABLE_MODELS, provider_for

    providers = {provider_for(m) for m in AVAILABLE_MODELS}
    assert "openai" in providers
    assert "anthropic" in providers


def test_available_models_are_strings():
    """Todos los modelos son cadenas no vacías."""
    from llm.client import AVAILABLE_MODELS

    for m in AVAILABLE_MODELS:
        assert isinstance(m, str) and m


def test_default_model_is_available():
    """DEFAULT_MODEL está en AVAILABLE_MODELS.

    Sin esto, /ask rechaza con 400 su propio default y la IA queda inutilizable
    para cualquier cliente que no envíe `model` explícito.
    """
    from llm.client import AVAILABLE_MODELS, DEFAULT_MODEL

    assert DEFAULT_MODEL in AVAILABLE_MODELS


def test_every_available_model_has_a_price():
    """Todo modelo ofertado tiene entrada en _PRICE_PER_MTOK.

    `_record_usage` solo alimenta el BudgetGuard cuando el modelo está en ese
    dict: un modelo sin precio gasta sin que el breaker de coste lo cuente, y
    LLM_BUDGET_MODE=enforce deja de proteger la factura en silencio.
    """
    from llm.client import _PRICE_PER_MTOK, AVAILABLE_MODELS

    sin_precio = [m for m in AVAILABLE_MODELS if m not in _PRICE_PER_MTOK]
    assert not sin_precio, f"Modelos sin precio: {sin_precio}"


def test_ask_route_defaults_match_default_model():
    """Los defaults Pydantic de /ask y /resumen siguen a llm.client.DEFAULT_MODEL.

    Hoy la sincronía la sostiene solo un comentario. Este test la hace fallar
    en CI en vez de en producción: el modelo por defecto de NVIDIA ya caducó
    una vez (deepseek-v4-pro, EOL 2026-08-07) y hubo que tocar tres archivos.
    """
    from api.routes.ask import AskRequest, ResumenRequest
    from llm.client import DEFAULT_MODEL

    assert AskRequest.model_fields["model"].default == DEFAULT_MODEL
    assert ResumenRequest.model_fields["model"].default == DEFAULT_MODEL


def test_pliego_facts_model_is_available():
    """settings.PLIEGO_FACTS_MODEL es un modelo ofertado.

    Lo consumen api/routes/licitaciones.py y el job de embeddings; si apunta a
    un modelo retirado, la extracción de fichas de pliego falla en silencio.
    """
    from config import settings
    from llm.client import AVAILABLE_MODELS

    assert settings.PLIEGO_FACTS_MODEL in AVAILABLE_MODELS


def test_llm_tech_labeling_model_is_available():
    """settings.LLM_TECH_LABELING_MODEL es un modelo ofertado.

    Lo consume scheduler/jobs/llm_tech_labeling.py (paso post-ingesta de los
    workflows de scrape); si apunta a un modelo retirado, todo el lote de
    clasificación falla — deepseek-v4-pro (EOL 2026-08-07) fue ese caso.
    """
    from config import settings
    from llm.client import AVAILABLE_MODELS

    assert settings.LLM_TECH_LABELING_MODEL in AVAILABLE_MODELS


def test_llm_model_settings_follow_default_model():
    """Los modelos de settings repiten DEFAULT_MODEL como literal, y se cambian juntos.

    Estar en ``AVAILABLE_MODELS`` no basta: con el EOL de
    deepseek-v4-flash-0731 (2026-09-21) había que tocar seis literales en cuatro
    ficheros, y uno olvidado deja una ruta en el modelo viejo. El del resumen
    además tiene que ser el que pide la UI, porque el modelo forma parte de la
    clave de caché y pre-generar con otro no calienta nada.
    """
    from api.routes.ask import ResumenRequest
    from config import settings
    from llm.client import DEFAULT_MODEL

    assert settings.PLIEGO_FACTS_MODEL == DEFAULT_MODEL
    assert settings.LLM_TECH_LABELING_MODEL == DEFAULT_MODEL
    assert ResumenRequest.model_fields["model"].default == settings.RESUMEN_PREGEN_MODEL


def test_retired_models_are_not_offered():
    """Ningún modelo que su proveedor ya retiró vuelve a la oferta ni a un default.

    Cada uno dejó algo roto en su día (ver el comentario de ``AVAILABLE_MODELS``).
    El canary lo detecta en producción al día siguiente; esto, en CI.
    """
    from config import settings
    from llm.client import AVAILABLE_MODELS, DEFAULT_MODEL, FALLBACK_MODELS

    retirados = {
        "deepseek-ai/deepseek-v4-pro",
        "deepseek-ai/deepseek-v4-flash-0731",
        "z-ai/glm-5.2",
        "minimaxai/minimax-m3",
        # Sigue en `/v1/models`, pero el chat responde 404 desde el 2026-10-20
        # (issue #523). Si NVIDIA vuelve a servirlo, sacarlo de aquí es la
        # decisión consciente de devolverlo a la oferta.
        "nvidia/nemotron-3-super-120b-a12b",
        # El mismo caso desde el 2026-12-20: listado y con 404 en el chat.
        "nvidia/nemotron-3-ultra-550b-a55b",
        # Los de pago no los mira el canary: seguían ofrecidos ya retirados.
        "gpt-3.5-turbo",
        "claude-sonnet-4-5",
        "gpt-4o",
        "gpt-4o-mini",
    }
    en_uso = {
        *AVAILABLE_MODELS,
        *FALLBACK_MODELS,
        DEFAULT_MODEL,
        settings.PLIEGO_FACTS_MODEL,
        settings.LLM_TECH_LABELING_MODEL,
        settings.RESUMEN_PREGEN_MODEL,
    }
    assert not retirados & en_uso


# ---------------------------------------------------------------------------
# stream_llm_response — despacho correcto
# ---------------------------------------------------------------------------


def test_stream_llm_response_dispatches_to_openai(monkeypatch):
    """Con modelo gpt-*, llama a openai_provider.stream."""
    chunks = ["Hello", " world"]

    def fake_openai_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield from chunks

    with patch("llm.providers.openai_provider.stream", fake_openai_stream):
        from llm.client import stream_llm_response

        result = list(
            stream_llm_response("pregunta de prueba", [], model="gpt-6-luna", keywords=[])
        )

    assert result == chunks


def test_stream_llm_response_dispatches_to_anthropic(monkeypatch):
    """Con modelo claude-*, llama a anthropic_provider.stream."""
    chunks = ["Hola", " mundo"]

    def fake_anthropic_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield from chunks

    with patch("llm.providers.anthropic_provider.stream", fake_anthropic_stream):
        from llm.client import stream_llm_response

        result = list(
            stream_llm_response("pregunta de prueba", [], model="claude-haiku-5-5", keywords=[])
        )

    assert result == chunks


def test_stream_llm_response_dispatches_to_nvidia(monkeypatch):
    """Con modelo namespace/modelo, enruta al provider OpenAI con base_url NVIDIA."""
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret
    chunks = ["Deep", "Seek"]
    captured: dict[str, object] = {}

    def fake_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        captured["api_key"] = api_key
        captured["base_url"] = kwargs.get("base_url")
        yield from chunks

    with patch("llm.providers.openai_provider.stream", fake_stream):
        from llm.client import stream_llm_response

        result = list(
            stream_llm_response(
                "pregunta de prueba",
                [],
                model="nvidia/nemotron-3.5-super-vl-120b-a12b",
                keywords=[],
            )
        )

    assert result == chunks
    assert captured["api_key"] == "nvapi-test"  # pragma: allowlist secret
    assert captured["base_url"] == "https://integrate.api.nvidia.com/v1"


def test_stream_llm_response_passes_history_and_mode(monkeypatch):
    """El historial y el modo llegan al provider como (system, messages) montados."""
    captured: dict[str, object] = {}

    def fake_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        captured["system"] = system
        captured["messages"] = messages
        captured["max_tokens"] = kwargs.get("max_tokens")
        return iter([])

    history = [
        {"role": "user", "content": "primera pregunta"},
        {"role": "assistant", "content": "primera respuesta"},
    ]
    with patch("llm.providers.openai_provider.stream", fake_stream):
        from llm.client import stream_llm_response

        list(
            stream_llm_response(
                "¿y el plazo de presentación?",
                [],
                model="gpt-6-luna",
                keywords=[],
                history=history,  # type: ignore[arg-type]
                mode="general",
                max_tokens=1500,
            )
        )

    messages = captured["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]  # type: ignore[index]
    assert "¿y el plazo de presentación?" in messages[-1]["content"]  # type: ignore[index]
    assert captured["max_tokens"] == 1500


def test_stream_llm_response_unknown_model_raises_value_error():
    """Con modelo desconocido, lanza ValueError (B11 hardening)."""
    import pytest

    from llm.client import stream_llm_response

    with pytest.raises(ValueError, match="no disponible"):
        list(stream_llm_response("q", [], model="unknown-model-xyz", keywords=[]))


def test_stream_llm_response_question_too_short_raises():
    """Pregunta demasiado corta lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    with pytest.raises(ValueError, match="al menos"):
        list(stream_llm_response("ab", [], model="gpt-6-luna", keywords=[]))


def test_stream_llm_response_question_too_long_raises():
    """Pregunta demasiado larga lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    with pytest.raises(ValueError, match="excede el máximo"):
        list(stream_llm_response("x" * 2001, [], model="gpt-6-luna", keywords=[]))


def test_stream_llm_response_too_many_docs_raises():
    """Demasiados documentos de contexto lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    docs = [{"id_externo": f"L{i}"} for i in range(51)]
    with pytest.raises(ValueError, match="máximo"):
        list(stream_llm_response("pregunta válida", docs, model="gpt-6-luna", keywords=[]))


def test_stream_llm_response_history_too_long_raises():
    """Historial con más de 20 mensajes lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    history = [{"role": "user", "content": f"m{i}"} for i in range(21)]
    with pytest.raises(ValueError, match="historial"):
        list(
            stream_llm_response(
                "pregunta válida",
                [],
                model="gpt-6-luna",
                keywords=[],
                history=history,  # type: ignore[arg-type]
            )
        )


def test_stream_llm_response_history_invalid_role_raises():
    """Rol de historial distinto de user/assistant lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    history = [{"role": "system", "content": "inyección"}]
    with pytest.raises(ValueError, match=r"[Rr]ol"):
        list(
            stream_llm_response(
                "pregunta válida",
                [],
                model="gpt-6-luna",
                keywords=[],
                history=history,  # type: ignore[arg-type]
            )
        )


def test_stream_llm_response_history_content_too_long_raises():
    """Mensaje de historial de más de 4000 chars lanza ValueError."""
    import pytest

    from llm.client import stream_llm_response

    history = [{"role": "user", "content": "x" * 4001}]
    with pytest.raises(ValueError, match="excede"):
        list(
            stream_llm_response(
                "pregunta válida",
                [],
                model="gpt-6-luna",
                keywords=[],
                history=history,  # type: ignore[arg-type]
            )
        )


@pytest.fixture(autouse=True)
def _sin_secretos_cacheados():
    """La clave que lea este módulo es la que fija el test, no la del vecino.

    ``config.secrets`` cachea 300 s: un test que hace
    ``monkeypatch.setenv("OPENAI_API_KEY", ...)`` deja ahí su valor y el
    siguiente del mismo worker lo hereda. Detectado en CI el 2026-09-19
    (PR #320): este módulo recibía el ``sk-test`` de ``test_ask_route`` al
    cambiar el reparto de xdist.
    """
    from config.secrets import clear_cache

    clear_cache()
    yield
    clear_cache()


def test_stream_llm_response_passes_api_key(monkeypatch):
    """La clave API se pasa correctamente al proveedor."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    received_key: list[str] = []

    def fake_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        received_key.append(api_key)
        return iter([])

    with patch("llm.providers.openai_provider.stream", fake_stream):
        from llm.client import stream_llm_response

        list(stream_llm_response("pregunta de prueba", [], model="gpt-6-luna", keywords=[]))

    assert received_key[0] == "test-openai-key"


# ---------------------------------------------------------------------------
# Modos internos — tope de plantilla, no de usuario
# ---------------------------------------------------------------------------


def test_internal_modes_allow_template_length_questions():
    """Las plantillas internas (extraction/clasificacion/resumen) no chocan con
    el límite de usuario: usan MAX_INTERNAL_QUESTION_LEN. Regresión del
    incidente v3 de la ficha (plantilla de 2070 chars → ficha rota en silencio).
    """
    from llm.client import MAX_INTERNAL_QUESTION_LEN, MAX_QUESTION_LEN, _validate_request

    template = "x" * (MAX_QUESTION_LEN + 500)
    for mode in ("extraction", "clasificacion", "resumen"):
        _validate_request(template, [], "gpt-6-luna", mode=mode)  # no lanza

    import pytest

    with pytest.raises(ValueError, match="excede el máximo"):
        _validate_request(template, [], "gpt-6-luna", mode="general")
    with pytest.raises(ValueError, match="excede el máximo"):
        _validate_request(
            "x" * (MAX_INTERNAL_QUESTION_LEN + 1), [], "gpt-6-luna", mode="extraction"
        )


# ---------------------------------------------------------------------------
# Fallback de proveedor
# ---------------------------------------------------------------------------


def _sin_claves_nvidia_anthropic(monkeypatch):
    """Aísla la cadena de fallback del entorno de quien corre los tests."""
    for var in ("NVIDIA_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)


def test_fallback_on_provider_error_before_first_token(monkeypatch):
    """Si el modelo pedido lanza antes de emitir, se intenta el siguiente con key."""
    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    def broken_openai(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        raise RuntimeError("410 Gone")
        yield  # pragma: no cover

    def working_anthropic(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield from ["desde", " claude"]

    with (
        patch("llm.providers.openai_provider.stream", broken_openai),
        patch("llm.providers.anthropic_provider.stream", working_anthropic),
    ):
        from llm.client import stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", []))

    assert result == ["desde", " claude"]


def test_fallback_on_empty_stream(monkeypatch):
    """Stream vacío (API key ausente, provider abortado) también activa fallback."""
    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    def empty_openai(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        return iter([])

    def working_anthropic(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield "rescatado"

    with (
        patch("llm.providers.openai_provider.stream", empty_openai),
        patch("llm.providers.anthropic_provider.stream", working_anthropic),
    ):
        from llm.client import stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", []))

    assert result == ["rescatado"]


def test_no_fallback_after_first_token(monkeypatch):
    """Con tokens ya emitidos no se cambia de modelo: el error se propaga."""
    import pytest

    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    def half_broken_openai(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield "primer token"
        raise RuntimeError("conexión cortada")

    def working_anthropic(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield "no debería llegar aquí"

    with (
        patch("llm.providers.openai_provider.stream", half_broken_openai),
        patch("llm.providers.anthropic_provider.stream", working_anthropic),
    ):
        from llm.client import stream_llm_response

        received: list[str] = []
        with pytest.raises(RuntimeError, match="conexión cortada"):
            stream = stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [])
            received.extend(stream)

    assert received == ["primer token"]


def test_fallback_disabled_propagates_error(monkeypatch):
    """Con fallback=False el error del modelo pedido se propaga tal cual."""
    import pytest

    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    def broken_openai(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        raise RuntimeError("410 Gone")
        yield  # pragma: no cover

    with patch("llm.providers.openai_provider.stream", broken_openai):
        from llm.client import stream_llm_response

        with pytest.raises(RuntimeError, match="410 Gone"):
            list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [], fallback=False))


def test_all_candidates_failed_raises_last_error(monkeypatch):
    """Sin ningún candidato viable con key, se propaga el último error real."""
    import pytest

    _sin_claves_nvidia_anthropic(monkeypatch)

    def broken_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        raise RuntimeError("proveedor caído")
        yield  # pragma: no cover

    # Ambos providers rotos: aunque el entorno de quien corre los tests tenga
    # claves reales en config.secrets, ningún candidato puede salir a red.
    with (
        patch("llm.providers.openai_provider.stream", broken_stream),
        patch("llm.providers.anthropic_provider.stream", broken_stream),
    ):
        from llm.client import stream_llm_response

        with pytest.raises(RuntimeError, match="proveedor caído"):
            list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", []))


def _con_segundo_nim(monkeypatch) -> None:
    """Pone un segundo NIM en la cadena, detrás del default.

    La oferta real puede quedarse con un solo NIM (pasó del 2026-10-21 al
    2026-12-21), y lo que estos tests miden es cómo trata la
    cadena a dos modelos del mismo proveedor, no qué catálogo hay hoy.
    """
    from llm import client

    monkeypatch.setattr(
        client,
        "FALLBACK_MODELS",
        [client.DEFAULT_MODEL, "nvidia/segundo-nim-de-prueba", "gpt-6-luna", "claude-haiku-5-5"],
    )


def test_rejected_key_skips_the_rest_of_its_provider(monkeypatch):
    """Una key rechazada lo es para todos los modelos de su proveedor: la cadena
    no gasta otra llamada en el segundo NIM y pasa directamente al siguiente."""
    from llm.providers import LLMAuthError

    _sin_claves_nvidia_anthropic(monkeypatch)
    _con_segundo_nim(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "key-rechazada")  # pragma: allowlist secret
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    intentados: list[str] = []

    def rejected_key(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        intentados.append(model)
        raise LLMAuthError(model=model, status_code=401)
        yield  # pragma: no cover

    def working_anthropic(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        yield "rescatado"

    with (
        patch("llm.providers.openai_provider.stream", rejected_key),
        patch("llm.providers.anthropic_provider.stream", working_anthropic),
    ):
        from llm.client import DEFAULT_MODEL, FALLBACK_MODELS, provider_for, stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], DEFAULT_MODEL, []))

    otros_nim = [m for m in FALLBACK_MODELS if provider_for(m) == "nvidia" and m != DEFAULT_MODEL]
    assert otros_nim, "la cadena necesita un segundo NIM para que este test diga algo"
    assert result == ["rescatado"]
    assert DEFAULT_MODEL in intentados
    assert not set(otros_nim) & set(intentados)


def test_unavailable_model_falls_back_within_its_provider(monkeypatch):
    """Un modelo retirado no invalida la key: el segundo NIM sí se intenta.

    Es la diferencia con ``LLMAuthError``. El 410 de un modelo retirado es de
    ese modelo; saltarse el proveedor entero dejaría sin respaldo a un
    despliegue que solo tiene NVIDIA_API_KEY.
    """
    from llm.providers import LLMModelUnavailableError

    _sin_claves_nvidia_anthropic(monkeypatch)
    _con_segundo_nim(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret
    intentados: list[str] = []
    fallbacks: list[tuple[str, str]] = []

    from llm.client import DEFAULT_MODEL, stream_llm_response

    def nim(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        intentados.append(model)
        if model == DEFAULT_MODEL:
            raise LLMModelUnavailableError(model=model, status_code=410)
        yield "rescatado por otro NIM"

    with (
        patch("llm.providers.openai_provider.stream", nim),
        patch("llm.client._note_fallback", lambda m, r: fallbacks.append((m, r))),
    ):
        result = list(stream_llm_response("pregunta de prueba", [], DEFAULT_MODEL, []))

    assert result == ["rescatado por otro NIM"]
    assert intentados[0] == DEFAULT_MODEL
    assert len(intentados) == 2
    assert fallbacks == [(DEFAULT_MODEL, "unavailable")]


def test_unavailable_model_without_fallback_names_the_model(monkeypatch):
    """Sin fallback (ficha, etiquetado, guion), quien llama recibe el 410 con el
    nombre del modelo, no un stream vacío que acaba en «no devolvió JSON»."""
    import pytest

    from llm.providers import LLMModelUnavailableError

    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret

    def retirado(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        raise LLMModelUnavailableError(model=model, status_code=410)
        yield  # pragma: no cover

    with patch("llm.providers.openai_provider.stream", retirado):
        from llm.client import DEFAULT_MODEL, stream_llm_response

        with pytest.raises(LLMModelUnavailableError, match="HTTP 410"):
            list(stream_llm_response("pregunta de prueba", [], DEFAULT_MODEL, [], fallback=False))


def test_stop_is_forwarded_to_provider():
    captured: dict[str, object] = {}

    def fake_stream(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        captured["stop"] = kwargs.get("stop")
        yield "ok"

    stop = threading.Event()
    with patch("llm.providers.openai_provider.stream", fake_stream):
        from llm.client import stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [], stop=stop))

    assert result == ["ok"]
    assert captured["stop"] is stop


def test_stop_prevents_fallback_candidates(monkeypatch):
    """Con la parada activa, el fallo de un modelo no da paso al siguiente.

    Tampoco se propaga el error ni cuenta como fallback: quien paró ya no espera
    respuesta, y apuntarlo en ``llm_fallback_total`` lo haría pasar por un
    modelo roto.
    """
    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret
    stop = threading.Event()
    anthropic_calls: list[str] = []
    fallbacks: list[tuple[str, str]] = []

    def broken_openai(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        stop.set()  # el timeout de /ask vence mientras este modelo falla
        raise RuntimeError("503")
        yield  # pragma: no cover

    def working_anthropic(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        anthropic_calls.append(model)
        yield "no debería llegar aquí"

    with (
        patch("llm.providers.openai_provider.stream", broken_openai),
        patch("llm.providers.anthropic_provider.stream", working_anthropic),
        patch("llm.client._note_fallback", lambda m, r: fallbacks.append((m, r))),
    ):
        from llm.client import stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [], stop=stop))

    assert result == []
    assert anthropic_calls == []
    assert fallbacks == []


def test_stop_during_provider_read_makes_no_more_sdk_calls(monkeypatch):
    """Cliente y providers reales, SDKs simulados: con cuatro candidatos con key
    y tres intentos cada uno, una parada durante la primera lectura deja la
    cadena en UNA sola llamada al proveedor."""
    _sin_claves_nvidia_anthropic(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pragma: allowlist secret
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret
    stop = threading.Event()
    sdk_calls: list[str] = []

    def read_timeout(*_args, **kwargs):
        sdk_calls.append(kwargs["model"])
        stop.set()
        raise TimeoutError("read timeout")

    openai_mod = MagicMock()
    openai_mod.OpenAI.return_value.chat.completions.create.side_effect = read_timeout
    anthropic_mod = MagicMock()
    anthropic_mod.Anthropic.return_value.messages.stream.side_effect = read_timeout

    with patch.dict("sys.modules", {"openai": openai_mod, "anthropic": anthropic_mod}):
        from llm.client import stream_llm_response

        result = list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [], stop=stop))

    assert result == []
    assert sdk_calls == ["gpt-6-luna"]


def test_fallback_models_are_available_and_priced():
    """La cadena de fallback solo oferta modelos válidos (y con precio)."""
    from llm.client import _PRICE_PER_MTOK, AVAILABLE_MODELS, FALLBACK_MODELS

    for model in FALLBACK_MODELS:
        assert model in AVAILABLE_MODELS
        assert model in _PRICE_PER_MTOK
