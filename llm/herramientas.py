"""El modelo elige una herramienta y rellena sus argumentos; nadie la ejecuta aquí.

A diferencia de ``stream_llm_response``, no hay texto que enseñar: o llega una elección
válida dentro del plazo o :class:`SinEleccion`, y quien llama sigue sin la IA. Solo usa
NVIDIA NIM, el proveedor de siempre: no cae a los de pago aunque tengan clave. Lo que
escribe la persona no va a los logs, ni siquiera dentro del error del proveedor.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from llm import client
from llm.prompts import ChatMessage
from llm.providers import LLMAuthError, LLMModelUnavailableError
from llm.providers.openai_provider import elegir

_PROVEEDOR = "nvidia"


@dataclass(frozen=True)
class Herramienta:
    nombre: str
    descripcion: str
    #: JSON Schema de los argumentos.
    parametros: dict[str, object]


@dataclass(frozen=True)
class Eleccion:
    nombre: str
    argumentos: dict[str, object]


Motivo = Literal["proveedor", "plazo", "sin_herramienta", "herramienta_desconocida", "argumentos"]


class SinEleccion(RuntimeError):
    """No hay elección que usar. ``motivo`` se puede registrar: no lleva texto de nadie."""

    def __init__(self, motivo: Motivo) -> None:
        self.motivo: Motivo = motivo
        super().__init__(f"El modelo no eligió herramienta: {motivo}")


def elegir_herramienta(
    system: str,
    messages: list[ChatMessage],
    herramientas: Sequence[Herramienta],
    *,
    plazo_s: float,
    razonar: bool,
    tope_peticion_s: float | None = None,
    modelo: str | None = None,
    max_tokens: int = 4000,
) -> Eleccion:
    """Lanza :class:`SinEleccion` o ``LLMBudgetExceeded``. ``plazo_s`` cubre los reintentos
    y el cambio de modelo si el primero está retirado; ``tope_peticion_s``, cada petición.
    Con ``modelo`` (de NVIDIA) solo se le pregunta a ese."""
    from llm.budget import get_budget_guard

    get_budget_guard().check()
    limite = time.monotonic() + plazo_s
    clave = client._get_key("NVIDIA_API_KEY")
    if not clave:
        raise SinEleccion("proveedor")
    for candidato in [modelo] if modelo else client.FALLBACK_MODELS:
        if client.provider_for(candidato) != _PROVEEDOR:
            continue
        inicio = time.monotonic()
        estado = "error"
        uso: dict[str, int] = {}
        try:
            elegida = elegir(
                system,
                messages,
                candidato,
                clave,
                [
                    {
                        "type": "function",
                        "function": {
                            "name": h.nombre,
                            "description": h.descripcion,
                            "parameters": h.parametros,
                        },
                    }
                    for h in herramientas
                ],
                limite=limite,
                tope_peticion_s=tope_peticion_s,
                max_tokens=max_tokens,
                base_url=client._NVIDIA_BASE_URL,
                chat_template_kwargs=dict.fromkeys(
                    client.chat_template_kwargs_for(candidato) or (), razonar
                ),
                usage_sink=uso,
            )
            estado = "ok"
        except LLMModelUnavailableError:
            continue
        except TimeoutError:
            raise SinEleccion("plazo") from None
        except (LLMAuthError, ConnectionError):
            raise SinEleccion("proveedor") from None
        finally:
            client.anotar_llamada(candidato, _PROVEEDOR, estado, inicio, uso)
        return _validar(elegida, herramientas)
    raise SinEleccion("proveedor")


def _validar(elegida: tuple[str, str] | None, herramientas: Sequence[Herramienta]) -> Eleccion:
    if elegida is None:
        raise SinEleccion("sin_herramienta")
    nombre, texto = elegida
    if nombre not in {h.nombre for h in herramientas}:
        raise SinEleccion("herramienta_desconocida")
    try:
        argumentos = json.loads(texto)
    except ValueError:
        raise SinEleccion("argumentos") from None
    if not isinstance(argumentos, dict):
        raise SinEleccion("argumentos")
    return Eleccion(nombre, argumentos)
