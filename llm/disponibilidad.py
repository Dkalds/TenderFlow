"""Qué modelo del catálogo se sirve ahora mismo.

NVIDIA retira modelos sin aviso (seis veces entre agosto y diciembre de 2026) y
los deja listados: solo una petición de chat prueba que contestan. ``/ask`` y el
resumen cambian de modelo dentro de ``stream_llm_response``; la ficha del
pliego, el etiquetado, el guion y la lectura de actas **no pueden**, porque
persisten qué modelo respondió. Para ellos el cambio se decide aquí, antes de la
llamada: quien llama pide el modelo servido, lo usa y lo guarda con su nombre.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from typing import Literal

from observability.logging import get_logger

log = get_logger(__name__)

_PREGUNTA = "Responde solo: ok"
_MAX_TOKENS = 8

#: Cuánto vale la respuesta de un sondeo dentro del proceso. Una hora: un lote
#: de fichas hace una petición extra, no una por expediente.
_TTL_SEGUNDOS = 3600.0

#: Respuestas vacías seguidas con las que un modelo deja de estar caído un rato.
#: Del 17 al 20 de diciembre de 2026 el principal devolvió 77 seguidas: cuatro
#: noches sin fichas, con el siguiente de la cadena disponible.
_VACIAS_PARA_RELEVO = 3

Sondeo = Literal["ok", "unserved", "inconclusive", "auth", "budget", "saturado"]

_sondeos: dict[str, tuple[float, Sondeo]] = {}
_vacias_seguidas: dict[str, int] = {}
#: Cuándo se contó la última vacía de cada modelo.
_ultima_vacia: dict[str, float] = {}
_cerrojo_vacias = threading.Lock()


def anotar_respuesta(model: str, *, vacia: bool, desde: float | None = None) -> None:
    """Cuenta las respuestas vacías seguidas de ``model`` en llamadas reales.

    Al llegar a ``_VACIAS_PARA_RELEVO``, ``modelo_servido`` lo salta hasta que
    caduque el sondeo; entonces se le vuelve a preguntar.

    ``desde`` (``time.monotonic``) es cuándo empezó la llamada. Las vacías que
    coinciden en el tiempo cuentan como una: con varias lecturas a la vez, un corte
    de unos segundos no puede cambiar de modelo una hora.
    """
    with _cerrojo_vacias:
        if not vacia:
            _vacias_seguidas.pop(model, None)
            return
        if desde is not None and desde < _ultima_vacia.get(model, desde):
            return
        _ultima_vacia[model] = time.monotonic()
        vacias = _vacias_seguidas.get(model, 0) + 1
        _vacias_seguidas[model] = vacias
        if vacias >= _VACIAS_PARA_RELEVO:
            _vacias_seguidas.pop(model, None)
            log.error("llm_modelo_saturado", model=model, vacias=vacias)
            _sondeos[model] = (time.monotonic(), "saturado")


def sondear(model: str) -> Sondeo:
    """Una petición de chat mínima a ``model``, por el cliente LLM del repo.

    ``fallback=False``: si el modelo falla hay que saberlo, no que otro
    conteste por él. El ``check()`` del ``BudgetGuard`` corre dentro de
    ``stream_llm_response`` y el coste se registra en ``_record_usage``.
    """
    from llm.budget import LLMBudgetExceeded
    from llm.client import stream_llm_response
    from llm.providers import LLMAuthError, LLMModelUnavailableError

    try:
        emitted = any(
            True
            for _ in stream_llm_response(
                _PREGUNTA, [], model, [], max_tokens=_MAX_TOKENS, fallback=False
            )
        )
    except LLMModelUnavailableError as exc:
        log.error("llm_sondeo_modelo_no_servido", model=model, status_code=exc.status_code)
        return "unserved"
    except LLMAuthError as exc:
        log.error("llm_sondeo_credencial_rechazada", model=model, status_code=exc.status_code)
        return "auth"
    except LLMBudgetExceeded as exc:
        log.warning("llm_sondeo_sin_presupuesto", model=model, error=str(exc))
        return "budget"
    except Exception as exc:
        log.warning("llm_sondeo_fallido", model=model, error=str(exc))
        return "inconclusive"
    if not emitted:
        # El provider se traga timeouts y 5xx tras sus reintentos y devuelve un
        # stream vacío: no distingue «caído un rato» de «no responde».
        log.warning("llm_sondeo_vacio", model=model)
        return "inconclusive"
    return "ok"


def modelo_servido(model: str) -> str:
    """``model`` o, si su proveedor ya no lo sirve, el siguiente de la cadena.

    Cambian de modelo un 404/410, una credencial rechazada y varias respuestas
    vacías seguidas (``anotar_respuesta``). Una caída pasajera no: se reintenta
    con el mismo, y así un proveedor saturado un rato no mezcla modelos en el
    corpus. Uno que ya no está en ``AVAILABLE_MODELS`` se releva sin preguntar:
    lo traen los jobs encolados antes de retirarlo y las variables de entorno
    sin actualizar. Si nadie más está disponible devuelve ``model``, y la
    llamada real falla con su error de siempre.

    El relevo es siempre de NVIDIA, aunque haya clave de otro proveedor: es el
    único que usan los trabajos por lotes (ADR-044).
    """
    from llm.client import (
        AVAILABLE_MODELS,
        FALLBACK_MODELS,
        provider_for,
        provider_key_available,
    )

    ofrecido = model in AVAILABLE_MODELS
    if ofrecido and not provider_key_available(provider_for(model)):
        return model
    cadena = [m for m in FALLBACK_MODELS if m != model and provider_for(m) == "nvidia"]
    servido = primero_servido([model, *cadena] if ofrecido else cadena)
    if servido is None:
        return model
    if servido != model:
        log.error("llm_modelo_sustituido", pedido=model, usado=servido)
    return servido


def primero_servido(modelos: Iterable[str]) -> str | None:
    """El primero de ``modelos`` que se puede usar ahora, o ``None``.

    Pregunta a cada uno como mucho una vez por hora y proceso.
    """
    from llm.client import provider_for, provider_key_available

    for candidato in modelos:
        if not provider_key_available(provider_for(candidato)):
            continue
        previo = _sondeos.get(candidato)
        if previo is None or time.monotonic() - previo[0] >= _TTL_SEGUNDOS:
            previo = (time.monotonic(), sondear(candidato))
            _sondeos[candidato] = previo
        if previo[1] not in ("unserved", "auth", "saturado"):
            return candidato
    return None
