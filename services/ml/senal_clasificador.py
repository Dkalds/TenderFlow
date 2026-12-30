"""¿Se puede usar o enseñar la probabilidad del clasificador «es TI»? (D55, ADR-045)

``licitaciones.ml_proba`` es P(es TI) del modelo ``nivel1``. La decisión D55 del plan
2026-10 es que, sin una versión activa que haya pasado su gate, esa probabilidad **no
ordena ni puntúa** nada y **no se enseña** como señal. Este módulo es la única
definición de «ha pasado»: hay versión activa y su registro dice ``promocionable``,
que es lo que escribe ``services.ml.nivel1_ciclo.entrenar`` con el resultado del gate.
Activar a mano una que no lo pasó no la convierte en validada.

Lo que NO cubre: ``ml_tecnologias``/``ml_proba_max``/``ml_tech_principal`` y
``licitacion_tecnologia_score``. Esas las derivan el clasificador multi-etiqueta
(``tech_classifier``, otro modelo), el etiquetado LLM y la señal del pliego (ADR-026,
addendum de ``v136``).

Es barato a propósito: una consulta a ``model_versions`` y ninguna carga de modelo ni
llamada de red, así que se puede preguntar en una petición HTTP.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from observability.logging import get_logger

log = get_logger(__name__)

#: Nombre en ``model_versions``. No es ``sap_classifier``: a una versión de aquel
#: modelo, que daba P(SAP), no se puede volver desde este. Vive aquí y no en
#: ``services/ml/nivel1.py`` porque la imagen de la API no lleva scikit-learn.
MODEL_NAME: Final = "nivel1"

MOTIVO_SIN_VERSION_ACTIVA = "sin_version_activa"
MOTIVO_NO_PASA_EL_GATE = "no_pasa_el_gate"
MOTIVO_REGISTRY_ILEGIBLE = "registry_ilegible"


@dataclass(frozen=True)
class EstadoSenal:
    """Si la probabilidad del clasificador es utilizable y, si no, por qué."""

    validada: bool
    #: ``None`` si está validada; si no, uno de los ``MOTIVO_*``.
    motivo: str | None = None
    #: Versión activa que se evaluó, si la hay.
    version: int | None = None


NO_VALIDADA_SIN_VERSION = EstadoSenal(validada=False, motivo=MOTIVO_SIN_VERSION_ACTIVA)


def estado_senal() -> EstadoSenal:
    """Estado de la señal según el registro.

    Un registro ilegible cuenta como **no validada**: la duda se resuelve
    escondiendo la probabilidad, no enseñándola.
    """
    from db.model_registry import get_active

    try:
        activa = get_active(MODEL_NAME)
    except Exception as exc:
        log.warning("senal_clasificador.registry_ilegible", error=str(exc))
        return EstadoSenal(validada=False, motivo=MOTIVO_REGISTRY_ILEGIBLE)
    if activa is None:
        return NO_VALIDADA_SIN_VERSION
    if activa["metrics"].get("promocionable") is not True:
        return EstadoSenal(False, MOTIVO_NO_PASA_EL_GATE, activa["version"])
    return EstadoSenal(validada=True, version=activa["version"])
