"""Tokens y coste del LLM en Prometheus y en el presupuesto (``llm.client._record_usage``).

El uso que reporta o estima cada proveedor es de ``tests/test_llm_providers.py``.
"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, call

import pytest

import llm.client as cliente
from llm.budget import BudgetGuard


@pytest.fixture
def contadores(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    """Los contadores de tokens y de coste, sustituidos."""
    tokens, coste = MagicMock(), MagicMock()
    monkeypatch.setattr(cliente, "_metricas", MagicMock(tokens=tokens, coste=coste))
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


@pytest.fixture
def presupuesto(monkeypatch: pytest.MonkeyPatch) -> BudgetGuard:
    """El presupuesto al que llega el gasto, en memoria."""
    guard = BudgetGuard(daily_limit_usd=100.0, monthly_limit_usd=1000.0)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guard)
    return guard


def test_sin_prometheus_el_gasto_sigue_llegando_al_presupuesto(
    monkeypatch: pytest.MonkeyPatch, presupuesto: BudgetGuard
) -> None:
    monkeypatch.setattr(cliente, "_metricas", None)

    cliente._record_usage(
        "gpt-6-luna", "openai", {"input_tokens": 100, "output_tokens": 50, "source": 0}
    )

    precio_in, precio_out = cliente._PRICE_PER_MTOK["gpt-6-luna"]
    assert presupuesto.spent("daily") == pytest.approx(
        (100 * precio_in + 50 * precio_out) / 1_000_000
    )


def test_cortar_el_stream_registra_el_uso_estimado(
    monkeypatch: pytest.MonkeyPatch, presupuesto: BudgetGuard
) -> None:
    """Lo ya generado se factura aunque el lector se vaya: tiene que llegar al presupuesto.

    ``/ask`` cierra el stream al vencer su timeout o desconectarse el cliente. El
    provider es el real, con solo el SDK simulado: es él quien estima el uso al
    cerrarse, y el cliente quien lo registra.
    """
    trozos = [MagicMock(), MagicMock()]
    trozos[0].choices[0].delta.content = "primero"
    trozos[1].choices[0].delta.content = "segundo"
    sdk = MagicMock()
    sdk.OpenAI.return_value.chat.completions.create.return_value = iter(trozos)
    monkeypatch.setitem(sys.modules, "openai", sdk)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pragma: allowlist secret

    gen = cliente.stream_llm_response("pregunta válida", [], model="gpt-6-luna", keywords=[])
    assert next(gen) == "primero"
    assert presupuesto.spent("daily") == 0
    gen.close()

    assert presupuesto.spent("daily") > 0
