"""Familias admitidas del catálogo de NVIDIA y cómo las trata el cliente."""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest

from llm import client as llm_client
from llm.catalogo import FAMILIAS, candidatos, es_candidato, familia_de

# El catálogo público del 2026-12-30, recortado a los casos que deciden algo.
_CATALOGO = [
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3.5-embed-1b",
    "nvidia/nemotron-3.5-decision-8b",
    "qwen/qwen4-35b-a3b",
    "google/gemma-3-12b-it",
    "minimaxai/minimax-m3.1-flash",
    "meta/llama-4-scout",
    "z-ai/glm-5.3-flash",
]


def test_solo_entran_las_familias_con_licencia_leida_y_de_chat() -> None:
    assert candidatos(_CATALOGO) == [
        "google/gemma-3-12b-it",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "qwen/qwen4-35b-a3b",
        "z-ai/glm-5.3-flash",
    ]


def test_minimax_queda_fuera_por_su_licencia() -> None:
    """Obliga a mostrar «Built with MiniMax» en un producto comercial."""
    assert familia_de("minimaxai/minimax-m3.1-flash") is None


def test_un_prefijo_parecido_no_cuela() -> None:
    assert not es_candidato("qwen-imitador/modelo")
    assert not es_candidato("otro/nvidia/nemotron-9")


def test_los_de_pago_no_son_candidatos() -> None:
    assert not any(es_candidato(m) for m in ("gpt-6-luna", "claude-haiku-5-5"))


@pytest.fixture
def cuerpos(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Cada petición que sale hacia el SDK, con el ``timeout`` de su cliente."""
    enviados: list[dict[str, Any]] = []

    class _OpenAIFalso:
        def __init__(self, **cliente: Any) -> None:
            def create(**kwargs: Any) -> Iterator[Any]:
                enviados.append({**kwargs, "_timeout": cliente["timeout"]})
                delta = types.SimpleNamespace(content="ok")
                yield types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta)])

            self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=create))

    modulo = types.ModuleType("openai")
    modulo.OpenAI = _OpenAIFalso  # type: ignore[attr-defined]  # doble de test
    monkeypatch.setitem(sys.modules, "openai", modulo)
    monkeypatch.setattr(llm_client, "_get_key", lambda _var: "clave-de-prueba")
    return enviados


def _preguntar(model: str, **kwargs: Any) -> str:
    return "".join(llm_client.stream_llm_response("¿Es TI?", [], model, [], **kwargs))


def test_un_candidato_se_puede_llamar_sin_estar_en_la_oferta(
    cuerpos: list[dict[str, Any]],
) -> None:
    assert _preguntar("qwen/qwen4-35b-a3b", fallback=False) == "ok"
    assert cuerpos[0]["extra_body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_un_modelo_de_fuera_de_la_lista_se_sigue_rechazando() -> None:
    with pytest.raises(ValueError, match="no disponible"):
        _preguntar("meta/llama-4-scout", fallback=False)


def test_la_familia_que_siempre_razona_lleva_esfuerzo_minimo_y_margen(
    cuerpos: list[dict[str, Any]],
) -> None:
    """Su razonamiento sale del mismo ``max_tokens`` que la respuesta."""
    _preguntar("z-ai/glm-5.3-flash", fallback=False, max_tokens=300)
    assert cuerpos[0]["extra_body"] == {"reasoning_effort": "low"}
    assert cuerpos[0]["max_tokens"] > 300


def test_sin_relevo_se_espera_mas_a_un_candidato(cuerpos: list[dict[str, Any]]) -> None:
    """Los lotes admiten modelos lentos; el chat y los modelos de siempre, no."""
    _preguntar("qwen/qwen4-35b-a3b", fallback=False)
    _preguntar("qwen/qwen4-35b-a3b")
    _preguntar(llm_client.DEFAULT_MODEL, fallback=False)
    lento, chat, titular = (c["_timeout"] for c in cuerpos)
    assert lento > chat == titular


def test_un_modelo_sin_precio_cuenta_con_el_mas_caro_de_nvidia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anotado: list[float] = []
    guardia = types.SimpleNamespace(record=anotado.append)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    llm_client._record_usage(
        "qwen/qwen4-35b-a3b", "nvidia", {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    )
    assert anotado == [pytest.approx(1.0)]


def test_las_reservas_van_detras_de_la_cadena(
    cuerpos: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    pedidos: list[str] = []

    def _falla_todo(model: str, *_a: object, **_k: object) -> Iterator[str]:
        pedidos.append(model)
        yield from ("ok",) if model.startswith("qwen/") else ()

    monkeypatch.setattr(llm_client, "_stream_single_model", _falla_todo)
    assert _preguntar(llm_client.DEFAULT_MODEL, reservas=["qwen/qwen4-35b-a3b"]) == "ok"
    assert pedidos == [*llm_client.FALLBACK_MODELS, "qwen/qwen4-35b-a3b"]


def test_cada_familia_dice_como_no_razona() -> None:
    """Gemma es la única que no lo necesita: solo razona si se le pide."""
    sin_decision = {f.prefijo for f in FAMILIAS if not f.kwargs and not f.esfuerzo}
    assert sin_decision == {"google/gemma"}
