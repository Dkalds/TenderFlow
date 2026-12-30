"""Canary del catálogo de modelos NVIDIA NIM.

NVIDIA retira modelos sin aviso: ``deepseek-ai/deepseek-v4-pro`` (el default
anterior de ``llm/client.py``) llegó a su EOL el 2026-08-07 y devolvió 410
durante seis días antes de que nadie lo notara — la IA entera degradada en
silencio. La cadena de fallback de ``stream_llm_response`` mitiga el impacto;
este canary avisa ANTES con dos comprobaciones por modelo NIM de
``AVAILABLE_MODELS`` y por el de reserva del Investigador:

1. **Catálogo** (``GET /v1/models``, público, sin auth): el modelo sigue
   listado. Es lo que dio la alerta del EOL de deepseek.
2. **Servicio** (una petición de chat mínima, con ``NVIDIA_API_KEY``): el
   modelo contesta. Estar en el catálogo no prueba que se sirva: el
   2026-10-20 ``nvidia/nemotron-3-super-120b-a12b`` seguía listado y el chat
   devolvía 404, y el canary dio ``llm_models_canary_ok``.

La petición de chat pasa por ``llm.client.stream_llm_response`` (sin fallback,
``max_tokens`` mínimo, modo non-thinking por el registro del cliente), así que
respeta el ``BudgetGuard`` y su coste se registra como el de cualquier llamada
LLM. Solo un 404/410 cuenta como modelo no servido; un stream vacío (timeout o
5xx tras los reintentos del provider) es inconcluso y se reporta aparte, sin
tumbar el paso. Sin key o con el presupuesto agotado en ``enforce`` se queda
en el catálogo y lo dice en el log.

Job ligero: una petición al catálogo y una de pocos tokens por modelo NIM; no
toca BD.
"""

from __future__ import annotations

import os
from typing import Any

from observability.logging import get_logger

log = get_logger(__name__)

# Mismo default (y misma variable de entorno) que ``llm/client.py``.
_CATALOG_TIMEOUT_SECONDS = 20


def _catalog_url() -> str:
    base = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    return f"{base.rstrip('/')}/models"


def leer_catalogo() -> set[str]:
    """Los modelos que lista NVIDIA. Estar aquí no prueba que se sirvan."""
    import requests

    resp = requests.get(_catalog_url(), timeout=_CATALOG_TIMEOUT_SECONDS)
    resp.raise_for_status()
    return {str(item.get("id")) for item in resp.json().get("data", [])}


def run() -> dict[str, Any]:
    """Devuelve el resultado del canary como un dict.

    Claves:

    - ``checked``: modelos NIM de ``AVAILABLE_MODELS`` y el de reserva.
    - ``missing``: modelos que ya no se pueden usar, ausentes del catálogo o
      listados pero con el chat en 404/410 (``unserved`` es el segundo grupo).
    - ``unserved``: listados en el catálogo cuyo chat responde 404/410.
    - ``unverified``: la petición de chat no concluyó (stream vacío o error
      inesperado); no cuentan como ausentes.
    - ``chat_checked``: modelos a los que sí se les hizo la petición de chat.
    - ``chat_skipped``: ``None`` si se hicieron las peticiones de chat, o el
      motivo por el que no (``no_key``, ``auth_rejected``, ``budget``).
    - ``error``: fallo de red al leer el catálogo.

    Un fallo de red no es un hallazgo: se reporta como ``error`` y no marca
    modelos como ausentes (fail-open, igual que el resto del scraper).
    """
    from llm.client import AVAILABLE_MODELS, provider_for, provider_key_available
    from llm.disponibilidad import sondear
    from services.investigador.preguntas import RESERVA

    nim_models = [*(m for m in AVAILABLE_MODELS if provider_for(m) == "nvidia"), RESERVA]
    result: dict[str, Any] = {
        "checked": len(nim_models),
        "missing": [],
        "unserved": [],
        "unverified": [],
        "chat_checked": 0,
        "chat_skipped": None,
        "error": None,
    }

    try:
        catalog = leer_catalogo()
    except Exception as exc:
        log.warning("llm_models_canary_fetch_failed", error=str(exc))
        result["error"] = str(exc)
        return result

    missing = [m for m in nim_models if m not in catalog]
    listed = [m for m in nim_models if m in catalog]

    if listed and not provider_key_available("nvidia"):
        result["chat_skipped"] = "no_key"
        log.info("llm_models_canary_chat_skipped", reason="no_key", models=len(listed))
    elif listed:
        for model in listed:
            outcome = sondear(model)
            if outcome in ("auth", "budget"):
                # La key (o el presupuesto) es la misma para todos los modelos:
                # insistir solo repetiría el rechazo o gastaría de más.
                result["chat_skipped"] = "auth_rejected" if outcome == "auth" else "budget"
                break
            result["chat_checked"] += 1
            if outcome == "unserved":
                result["unserved"].append(model)
            elif outcome == "inconclusive":
                result["unverified"].append(model)

    missing += result["unserved"]
    result["missing"] = missing
    if missing:
        # Nivel error a propósito: es la alerta accionable de "actualizá
        # AVAILABLE_MODELS antes de que el 410 lo haga por vos".
        log.error(
            "llm_models_canary_models_missing",
            models=missing,
            unserved=result["unserved"],
        )
    else:
        log.info(
            "llm_models_canary_ok",
            checked=len(nim_models),
            chat_checked=result["chat_checked"],
            chat_skipped=result["chat_skipped"],
            unverified=result["unverified"],
        )
    return result
