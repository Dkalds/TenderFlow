"""Rastro en ``audit_log`` de lo que decide solo un paso del cierre.

El cierre corre en GitHub Actions, que a propósito no tiene ``AUDIT_HMAC_KEY``:
quien la tiene puede reescribir la cadena. Allí los eventos viajan por la cola y los
firma la API (``scheduler.custodia:ejecutar_auditar_automaticas``).
"""

from __future__ import annotations

from typing import TypedDict

from db.audit import log_event, puede_firmar
from observability.logging import get_logger
from services.jobs import TIPO_AUDITAR_AUTOMATICAS, enqueue
from shared.audit_events import (
    DLQ_DISCARDED,
    DLQ_REQUEUED,
    TECNOLOGIAS_KEYWORD_ADDED,
    TECNOLOGIAS_KEYWORD_REMOVED,
)

log = get_logger(__name__)

#: Lo único que se acepta por la cola: quien llegue a escribir en ella no puede
#: hacer pasar por firmado un evento de otra clase, ni a nombre de una persona.
EVENTOS_AUTOMATICOS = frozenset(
    {DLQ_DISCARDED, DLQ_REQUEUED, TECNOLOGIAS_KEYWORD_ADDED, TECNOLOGIAS_KEYWORD_REMOVED}
)


class EventoAutomatico(TypedDict):
    """Una decisión. ``regla`` es la que decidió, y sale como actor ``auto:<regla>``."""

    event_type: str
    regla: str
    resource: str
    detail: str | dict[str, object]


def firmar(eventos: list[EventoAutomatico]) -> int:
    """Escribe los eventos en la cadena. Solo donde está la clave."""
    escritos = 0
    for evento in eventos:
        if evento["event_type"] not in EVENTOS_AUTOMATICOS:
            log.warning("auditoria_automatica_rechazada", event_type=evento["event_type"])
            continue
        log_event(
            event_type=evento["event_type"],
            actor=f"auto:{evento['regla']}",
            resource=evento["resource"],
            detail=evento["detail"],
        )
        escritos += 1
    return escritos


def registrar(eventos: list[EventoAutomatico]) -> None:
    """Deja el rastro de una pasada. No lanza: la decisión ya está tomada y escrita."""
    if not eventos:
        return
    try:
        if puede_firmar():
            firmar(eventos)
        else:
            enqueue(TIPO_AUDITAR_AUTOMATICAS, {"eventos": eventos})
    except Exception:
        log.warning("auditoria_automatica_fallida", eventos=len(eventos), exc_info=True)
