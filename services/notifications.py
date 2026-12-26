"""Servicio de notificaciones -- wrapper sobre db.notifications + user_notifications.

ADR-022: todo el SQL (lecturas de novedades, alertas in-app y preferencias de
correo) vive en ``db/notifications.py``. Aquí queda la regla: el modo de correo
por defecto de cada evento y el fail-safe de la lectura de preferencias.

La preferencia de correo que la persona elige en Ajustes vive en
``notification_preferences`` y el despachador la mira primero. Lo de aquí es su
respaldo para los eventos con ``preferencia_email`` (S4.6): la tabla
``user_event_prefs``, que ya nadie escribe desde el 2026-11-16, y si no hay fila
el modo por defecto del catálogo. Quitar la tabla es una migración aparte.

Desde v129 (ADR-030 fase 2) ``user_notifications`` y ``user_event_prefs``
llevan ``user_id`` además de la clave legada. Aquí todo se pide por
``user_id``: la clave de las filas sin id la resuelve ``db/notifications.py``
en la base. El borrado GDPR, que aún borra por clave lo que no tiene id, llama
a ``db/notifications.py`` directamente desde ``services/gdpr.py``.
"""

from __future__ import annotations

from typing import Literal

# ADR-024: la ruta de notificaciones llama directamente a ``db.notifications``
# para CRUD simple. Estos tres re-exports se conservan mientras queden
# llamadores/tests que los importen desde aquí (``services/gdpr.py`` y tests de
# integración).
from db.notifications import alertas_de_usuario as get_user_alerts
from db.notifications import contar_alertas_sin_leer as get_alerts_unread_count
from db.notifications import leer_modo_email as _leer_modo_email
from db.notifications import marcar_alertas_leidas as mark_alerts_read
from observability.logging import get_logger
from shared.events import CATALOGO

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Preferencia de correo por usuario y tipo de evento (S4.6)
# ---------------------------------------------------------------------------

ModoEmail = Literal["immediate", "daily", "off"]

__all__ = [
    "ModoEmail",
    "get_alerts_unread_count",
    "get_user_alerts",
    "mark_alerts_read",
    "modo_email_de",
]


def _modo_por_defecto(event_type: str) -> ModoEmail:
    """El del catálogo, que es también el que pinta Ajustes."""
    spec = CATALOGO.get(event_type)
    return spec.email_por_defecto if spec else "daily"


def _normalizar_modo(valor: object) -> ModoEmail | None:
    """Literal válido a partir de lo que traiga la columna, o ``None``."""
    if valor == "immediate":
        return "immediate"
    if valor == "daily":
        return "daily"
    if valor == "off":
        return "off"
    return None


def modo_email_de(event_type: str, *, user_id: int | None) -> ModoEmail:
    """Cómo quiere este usuario recibir por correo este tipo de evento.

    Sin ``user_id`` no hay fila que leer (la tabla no tiene escritor desde el
    2026-11-16): manda el defecto.

    Fail-safe hacia el defecto y no hacia ``off``: si la tabla no está (base a
    medio migrar) el aviso sale igual. Silenciar por un fallo de lectura sería
    el peor modo de fallo posible — nadie se entera de que no se entera.
    """
    if user_id is None:
        return _modo_por_defecto(event_type)
    try:
        guardado = _leer_modo_email(event_type, user_id=user_id)
    except Exception:
        log.warning("user_event_prefs_lectura_fallida", event_type=event_type, exc_info=True)
        return _modo_por_defecto(event_type)
    return _normalizar_modo(guardado) or _modo_por_defecto(event_type)
