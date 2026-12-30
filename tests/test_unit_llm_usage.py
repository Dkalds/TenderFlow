"""Tests para observabilidad de tokens y coste LLM (RFC observabilidad-tokens-coste)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from llm.budget import BudgetGuard


def _guard_en_memoria() -> BudgetGuard:
    return BudgetGuard(daily_limit_usd=100.0, monthly_limit_usd=1000.0)


def test_record_usage_increments_counters():
    """_record_usage incrementa tokens y coste cuando prometheus está disponible."""
    from llm.client import _PRICE_PER_MTOK, _record_usage

    mock_tokens = MagicMock()
    mock_cost = MagicMock()

    with (
        patch("llm.client._llm_counters_init", True),
        patch("llm.client._llm_tokens_counter", mock_tokens),
        patch("llm.client._llm_cost_counter", mock_cost),
    ):
        usage = {"input_tokens": 100, "output_tokens": 50, "source": 0}
        _record_usage("gpt-6-luna", "openai", usage)

    # Tokens counter called for input and output
    calls = mock_tokens.labels.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs == {
        "model": "gpt-6-luna",
        "provider": "openai",
        "direction": "input",
        "source": "reported",
    }
    assert calls[1].kwargs == {
        "model": "gpt-6-luna",
        "provider": "openai",
        "direction": "output",
        "source": "reported",
    }
    mock_tokens.labels().inc.assert_called()

    # Cost counter called
    mock_cost.labels.assert_called_once_with(model="gpt-6-luna", provider="openai")
    price_in, price_out = _PRICE_PER_MTOK["gpt-6-luna"]
    expected_cost = (100 * price_in + 50 * price_out) / 1_000_000
    mock_cost.labels().inc.assert_called_once_with(expected_cost)


def test_record_usage_estimated_source_label():
    """source=1 se traduce a label 'estimated'."""
    from llm.client import _record_usage

    mock_tokens = MagicMock()

    with (
        patch("llm.client._llm_counters_init", True),
        patch("llm.client._llm_tokens_counter", mock_tokens),
        patch("llm.client._llm_cost_counter", MagicMock()),
    ):
        usage = {"input_tokens": 200, "output_tokens": 0, "source": 1}
        _record_usage("claude-haiku-5-5", "anthropic", usage)

    call = mock_tokens.labels.call_args_list[0]
    assert call.kwargs["source"] == "estimated"


def test_record_usage_unknown_model_no_cost():
    """Modelo sin precio conocido: tokens sí se cuentan, coste no."""
    from llm.client import _record_usage

    mock_tokens = MagicMock()
    mock_cost = MagicMock()

    with (
        patch("llm.client._llm_counters_init", True),
        patch("llm.client._llm_tokens_counter", mock_tokens),
        patch("llm.client._llm_cost_counter", mock_cost),
    ):
        usage = {"input_tokens": 50, "output_tokens": 30, "source": 0}
        _record_usage("unknown-model-xyz", "openai", usage)

    # Tokens sí se registran
    assert mock_tokens.labels.call_count == 2
    # Coste NO se registra (modelo sin precio)
    mock_cost.labels.assert_not_called()


def test_record_usage_empty_dict_noop():
    """Usage vacío no registra nada."""
    from llm.client import _record_usage

    mock_tokens = MagicMock()

    with (
        patch("llm.client._llm_counters_init", True),
        patch("llm.client._llm_tokens_counter", mock_tokens),
        patch("llm.client._llm_cost_counter", MagicMock()),
    ):
        _record_usage("gpt-4o", "openai", {})

    mock_tokens.labels.assert_not_called()


def test_record_usage_no_prometheus():
    """Sin prometheus_client, el gasto sigue llegando al presupuesto."""
    from llm.client import _PRICE_PER_MTOK, _record_usage

    guard = _guard_en_memoria()
    with (
        patch("llm.client._llm_counters_init", True),
        patch("llm.client._llm_tokens_counter", None),
        patch("llm.client._llm_cost_counter", None),
        patch("llm.budget.get_budget_guard", return_value=guard),
    ):
        _record_usage(
            "gpt-6-luna", "openai", {"input_tokens": 100, "output_tokens": 50, "source": 0}
        )

    price_in, price_out = _PRICE_PER_MTOK["gpt-6-luna"]
    assert guard.spent("daily") == pytest.approx((100 * price_in + 50 * price_out) / 1_000_000)


def test_anthropic_usage_sink_populated():
    """El proveedor Anthropic rellena usage_sink tras stream exitoso."""
    usage: dict[str, int] = {}

    # Mock del SDK anthropic
    mock_message = MagicMock()
    mock_message.usage.input_tokens = 42
    mock_message.usage.output_tokens = 18

    mock_stream_obj = MagicMock()
    mock_stream_obj.text_stream = iter(["Hello", " world"])
    mock_stream_obj.get_final_message.return_value = mock_message
    mock_stream_obj.__enter__ = MagicMock(return_value=mock_stream_obj)
    mock_stream_obj.__exit__ = MagicMock(return_value=False)

    mock_client = MagicMock()
    mock_client.messages.stream.return_value = mock_stream_obj

    mock_anthropic_mod = MagicMock()
    mock_anthropic_mod.Anthropic.return_value = mock_client

    with patch.dict("sys.modules", {"anthropic": mock_anthropic_mod}):
        from llm.providers.anthropic_provider import stream

        result = list(
            stream(
                "system prompt",
                [{"role": "user", "content": "test?"}],
                "claude-haiku-5-5",
                "key123",
                usage_sink=usage,
            )
        )

    assert result == ["Hello", " world"]
    assert usage["input_tokens"] == 42
    assert usage["output_tokens"] == 18
    assert usage["source"] == 0


def test_openai_usage_sink_populated():
    """El proveedor OpenAI rellena usage_sink del chunk final."""
    usage: dict[str, int] = {}

    # Mock de chunks
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock()]
    chunk1.choices[0].delta.content = "Hi"

    chunk2 = MagicMock()
    chunk2.choices = [MagicMock()]
    chunk2.choices[0].delta.content = " there"

    # Chunk final de usage (choices vacío)
    chunk_usage = MagicMock()
    chunk_usage.choices = []
    chunk_usage.usage = MagicMock()
    chunk_usage.usage.prompt_tokens = 55
    chunk_usage.usage.completion_tokens = 12

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = iter([chunk1, chunk2, chunk_usage])

    mock_openai_mod = MagicMock()
    mock_openai_mod.OpenAI.return_value = mock_client

    with patch.dict("sys.modules", {"openai": mock_openai_mod}):
        from llm.providers.openai_provider import stream

        result = list(
            stream(
                "system prompt",
                [{"role": "user", "content": "test?"}],
                "gpt-6-luna",
                "key123",
                usage_sink=usage,
            )
        )

    assert result == ["Hi", " there"]
    assert usage["input_tokens"] == 55
    assert usage["output_tokens"] == 12
    assert usage["source"] == 0


def test_openai_usage_sink_estimation_fallback():
    """Sin chunk de usage del SDK, el provider OpenAI estima y marca source=1."""
    usage: dict[str, int] = {}

    # Único chunk de texto, sin chunk final de usage (proxies/endpoints viejos).
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock()]
    chunk1.choices[0].delta.content = "abcd"  # 4 chars → 1 token estimado de output

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = iter([chunk1])

    mock_openai_mod = MagicMock()
    mock_openai_mod.OpenAI.return_value = mock_client

    with patch.dict("sys.modules", {"openai": mock_openai_mod}):
        from llm.providers.openai_provider import stream

        result = list(
            stream(
                "system prompt",
                [{"role": "user", "content": "test?"}],
                "gpt-6-luna",
                "key123",
                usage_sink=usage,
            )
        )

    assert result == ["abcd"]
    # Fallback de estimación: marcado como estimated, nunca falla la request.
    assert usage["source"] == 1
    assert usage["input_tokens"] > 0  # len(prompt) // 4
    assert usage["output_tokens"] == 1  # 4 chars // 4


def test_cortar_el_stream_registra_el_uso_estimado(monkeypatch: pytest.MonkeyPatch):
    """Lo ya generado se factura aunque el lector se vaya: tiene que llegar al presupuesto.

    ``/ask`` cierra el stream al vencer su timeout o desconectarse el cliente. El
    provider es el real, con solo el SDK simulado: es él quien estima el uso al
    cerrarse, y el cliente quien lo registra.
    """
    from llm.client import stream_llm_response

    trozos = [MagicMock(), MagicMock()]
    trozos[0].choices[0].delta.content = "primero"
    trozos[1].choices[0].delta.content = "segundo"
    mock_openai_mod = MagicMock()
    mock_openai_mod.OpenAI.return_value.chat.completions.create.return_value = iter(trozos)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pragma: allowlist secret
    guard = _guard_en_memoria()

    with (
        patch.dict("sys.modules", {"openai": mock_openai_mod}),
        patch("llm.budget.get_budget_guard", return_value=guard),
    ):
        gen = stream_llm_response("pregunta válida", [], model="gpt-6-luna", keywords=[])
        first = next(gen)  # consumir solo el primer chunk
        assert guard.spent("daily") == 0
        gen.close()  # abandonar antes de agotar

    assert first == "primero"
    assert guard.spent("daily") > 0
