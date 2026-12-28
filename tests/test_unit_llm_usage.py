"""Tokens y coste del LLM en Prometheus (``llm.client._record_usage``).

El uso que reporta o estima cada proveedor es de ``tests/test_llm_providers.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, call, patch

import pytest

import llm.client as cliente


@pytest.fixture
def contadores(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    """Los contadores de tokens y de coste, sustituidos."""
    tokens, coste = MagicMock(), MagicMock()
    monkeypatch.setattr(cliente, "_llm_counters_init", True)
    monkeypatch.setattr(cliente, "_llm_tokens_counter", tokens)
    monkeypatch.setattr(cliente, "_llm_cost_counter", coste)
    return tokens, coste


@pytest.mark.parametrize(("source", "etiqueta"), [(0, "reported"), (1, "estimated")])
def test_record_usage_increments_counters(contadores, source: int, etiqueta: str) -> None:
    tokens, coste = contadores
    modelo = {"model": "gpt-6-luna", "provider": "openai"}

    cliente._record_usage(
        "gpt-6-luna", "openai", {"input_tokens": 100, "output_tokens": 50, "source": source}
    )

    assert tokens.mock_calls == [
        call.labels(**modelo, direction="input", source=etiqueta),
        call.labels().inc(100),
        call.labels(**modelo, direction="output", source=etiqueta),
        call.labels().inc(50),
    ]
    precio_in, precio_out = cliente._PRICE_PER_MTOK["gpt-6-luna"]
    assert coste.mock_calls == [
        call.labels(**modelo),
        call.labels().inc((100 * precio_in + 50 * precio_out) / 1_000_000),
    ]


def test_record_usage_unknown_model_no_cost(contadores) -> None:
    tokens, coste = contadores
    cliente._record_usage(
        "unknown-model-xyz", "openai", {"input_tokens": 50, "output_tokens": 30, "source": 0}
    )

    assert tokens.labels.call_count == 2
    coste.labels.assert_not_called()


def test_record_usage_empty_dict_noop(contadores) -> None:
    cliente._record_usage("gpt-4o", "openai", {})

    contadores[0].labels.assert_not_called()


def test_record_usage_no_prometheus(contadores, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin prometheus_client no hay contadores: no debe lanzar."""
    monkeypatch.setattr(cliente, "_llm_tokens_counter", None)
    monkeypatch.setattr(cliente, "_llm_cost_counter", None)

    cliente._record_usage(
        "gpt-4o", "openai", {"input_tokens": 100, "output_tokens": 50, "source": 0}
    )


def test_partial_consumption_does_not_record_tokens() -> None:
    """Si el provider no puebla el uso antes del cierre, el cliente no lo inventa."""

    def fake_stream(*_args: object, usage_sink: dict[str, int], **_kw: object) -> Iterator[str]:
        yield "primero"
        yield "segundo"
        usage_sink["input_tokens"] = 100  # inalcanzable si se abandona antes

    recorded: list[dict[str, int]] = []

    with (
        patch("llm.providers.openai_provider.stream", fake_stream),
        patch("llm.client._record_usage", lambda _m, _p, usage: recorded.append(dict(usage))),
    ):
        gen = cliente.stream_llm_response("pregunta válida", [], model="gpt-6-luna", keywords=[])
        assert next(gen) == "primero"
        gen.close()

    # Se registra en el `finally`, con el uso vacío.
    assert recorded == [{}]
