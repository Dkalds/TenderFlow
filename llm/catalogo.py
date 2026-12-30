"""Qué modelos del catálogo de NVIDIA puede estrenar el sistema sin preguntar.

NVIDIA retiró seis veces el modelo en uso en cinco meses, y cada relevo fue una
persona probando candidatos. Ahora los prueba ``services/modelos_llm.py``, y esta
lista cerrada dice de qué familias pueden salir. Es código a propósito: entrar
exige haber leído la licencia y saber cómo se le pide que no razone.

Licencias leídas el 2026-12-30: Nemotron (NVIDIA Open Model), Qwen e Inkling
(Apache 2.0), GLM Flash (MIT), Laguna (OpenMDW), Gemma 3 (Gemma Terms), Kimi y
Step (propias, con condiciones solo a partir de 20 M USD de ingresos o al revender
el modelo). **MiniMax queda fuera**: su licencia obliga a un producto comercial a
mostrar «Built with MiniMax» y a notificarles el uso.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Familia:
    """Un espacio de nombres del catálogo y cómo se le apaga el razonamiento."""

    prefijo: str
    #: Argumentos de la plantilla de chat que suprimen la traza.
    kwargs: dict[str, bool] = field(default_factory=dict)
    #: Las que no se pueden apagar: el esfuerzo más bajo que aceptan.
    esfuerzo: str | None = None


#: Lo que gasta de más una familia que siempre razona, antes de contestar.
MARGEN_RAZONAMIENTO = 2_000

FAMILIAS: tuple[Familia, ...] = (
    # Según el modelo lee una clave o la otra; la plantilla ignora la que no conoce.
    Familia("nvidia/nemotron", {"thinking": False, "enable_thinking": False}),
    Familia("qwen/", {"enable_thinking": False}),
    # Gemma solo razona si se le pide.
    Familia("google/gemma"),
    Familia("poolside/", {"enable_thinking": False}),
    # Estas no se apagan (NIM 2.1.4 y la documentación de cada modelo). El
    # 2026-12-21 z-ai, moonshotai y stepfun no contestaron en 50 s: entran porque
    # la batería ya descarta a la que no llega, y mañana puede llegar.
    Familia("z-ai/", esfuerzo="low"),
    Familia("moonshotai/", esfuerzo="low"),
    Familia("stepfun-ai/", esfuerzo="low"),
    Familia("thinkingmachines/", esfuerzo="low"),
)

#: Comparten espacio de nombres con los de chat y no contestan preguntas.
_NO_ES_DE_CHAT = re.compile(
    r"embed|rerank|retrieval|retriever|decision|guard|safety|reward|parse|ocr|asr|tts|speech|voice",
    re.I,
)


def familia_de(model: str) -> Familia | None:
    """La familia admitida de ``model``, o ``None`` si no está en la lista."""
    return next((f for f in FAMILIAS if model.startswith(f.prefijo)), None)


def es_candidato(model: str) -> bool:
    """Si ``model`` es de una familia admitida y contesta a un chat."""
    return familia_de(model) is not None and not _NO_ES_DE_CHAT.search(model)


def candidatos(catalogo: Iterable[str]) -> list[str]:
    """Los modelos de ``catalogo`` que se pueden probar, en orden estable."""
    return sorted({m for m in catalogo if es_candidato(m)})
