"""Cada proveedor recibe lo que apaga su razonamiento, y ningún otro parámetro.

Los NIM de razonamiento generan una traza ANTES de la respuesta que consume el
presupuesto de ``max_tokens``: si se lo come entero, el stream llega vacío y
``/ask`` degrada con el mismo síntoma que un proveedor caído.
``chat_template_kwargs`` la suprime; a OpenAI o Anthropic mandárselo es un 400.

Los tests miran el cuerpo real de la petición interceptando el SDK, no la
intención del código.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest

from llm import client as llm_client
from llm.client import REASONING_TEMPLATE_KWARGS, chat_template_kwargs_for

_DE_PAGO = {*llm_client.OPENAI_REASONING_EFFORT, *llm_client.ANTHROPIC_THINKING}


@pytest.fixture
def cuerpo(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], dict[str, Any]]:
    """Los kwargs que recibe el SDK al pedir por el cliente entero.

    ``openai`` y ``anthropic`` son dependencias opcionales (extra ``[llm]``) que
    el proveedor importa dentro de la función: por eso se inyecta el módulo doble
    en ``sys.modules`` en vez de parchear el real.
    """
    openai, anthropic = MagicMock(), MagicMock()
    crear = openai.OpenAI.return_value.chat.completions.create
    crear.return_value = [MagicMock(choices=[], usage=None)]
    mensajes = anthropic.Anthropic.return_value.messages.stream
    respuesta = mensajes.return_value.__enter__.return_value
    respuesta.text_stream = iter(["ok"])
    respuesta.get_final_message.return_value.usage = MagicMock(input_tokens=5, output_tokens=1)
    monkeypatch.setitem(sys.modules, "openai", openai)
    monkeypatch.setitem(sys.modules, "anthropic", anthropic)
    monkeypatch.setattr(llm_client, "_get_key", lambda _var: "clave-de-prueba")

    def _pedir(model: str) -> dict[str, Any]:
        hola = [{"role": "user", "content": "hola"}]
        list(llm_client._stream_single_model(model, "system", hola, 700))
        [llamada] = [*crear.call_args_list, *mensajes.call_args_list]
        return dict(llamada.kwargs)

    return _pedir


@pytest.mark.parametrize("model", sorted(REASONING_TEMPLATE_KWARGS))
def test_los_nim_de_razonamiento_envian_chat_template_kwargs(cuerpo, model: str) -> None:
    enviado = cuerpo(model)
    assert enviado["extra_body"] == {"chat_template_kwargs": REASONING_TEMPLATE_KWARGS[model]}
    assert (enviado["max_tokens"], enviado["temperature"]) == (700, 0.2)
    assert "reasoning_effort" not in enviado


@pytest.mark.parametrize("model", sorted(_DE_PAGO))
def test_ningun_otro_modelo_lo_envia(cuerpo, model: str) -> None:
    assert chat_template_kwargs_for(model) is None
    assert "extra_body" not in cuerpo(model)


def test_openai_va_sin_razonar_y_con_los_parametros_que_acepta(cuerpo) -> None:
    """`max_tokens` y `temperature` serían un 400."""
    enviado = cuerpo("gpt-6-luna")
    assert enviado["reasoning_effort"] == "none"
    assert enviado["max_completion_tokens"] == 700
    assert not {"max_tokens", "temperature"} & enviado.keys()


def test_anthropic_va_sin_razonar(cuerpo) -> None:
    enviado = cuerpo("claude-haiku-5-5")
    assert enviado["thinking"] == {"type": "disabled"}
    assert "temperature" not in enviado


def test_el_catalogo_no_tiene_modelos_sin_clasificar() -> None:
    """Un modelo nuevo en AVAILABLE_MODELS obliga a decidir cómo se le apaga el
    razonamiento: fuera del registro, el fallo sería un stream vacío intermitente."""
    sin_clasificar = set(llm_client.AVAILABLE_MODELS) - set(REASONING_TEMPLATE_KWARGS) - _DE_PAGO
    assert not sin_clasificar, "Añadilos al registro de su proveedor en llm/client.py."
    assert not set(REASONING_TEMPLATE_KWARGS) & _DE_PAGO


def test_chat_template_kwargs_for_devuelve_una_copia() -> None:
    """Mutar la respuesta no puede contaminar el registro compartido del módulo."""
    model = next(iter(REASONING_TEMPLATE_KWARGS))
    devuelto = chat_template_kwargs_for(model)
    assert devuelto is not None
    devuelto["thinking"] = "contaminado"
    assert REASONING_TEMPLATE_KWARGS[model]["thinking"] is False


def test_modelo_desconocido_no_recibe_nada() -> None:
    assert chat_template_kwargs_for("proveedor/modelo-que-no-existe") is None
