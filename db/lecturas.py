"""De qué columna o tabla se lee mientras conviven la antigua y la nueva.

Tres cambios de lectura escriben en los dos sitios y eligen de cuál leer. Lo decide su
flag de ``feature_flags``, que enciende y apaga ``scheduler/jobs/cambios_solos.py``; la
variable de entorno del mismo nombre, si está puesta, manda sobre ella.

La flag no se lee al construir la consulta: varias se construyen con una conexión del
pool ya tomada, y pedir otra ahí puede agotarlo. La API la refresca aparte
(``api/app.py``), cada :data:`REFRESCO_S`. Los procesos que no la refrescan —la
pipeline, el servidor MCP— leen de lo antiguo, que sigue escribiéndose entero.
"""

from __future__ import annotations

from typing import Final

from observability.logging import get_logger

log = get_logger(__name__)

#: Cada cuánto relee la API las flags.
REFRESCO_S: Final = 60

#: La variable de entorno de cada uno; su flag se llama igual, en minúsculas.
AJUSTES: Final = ("FOLLOWS_LECTURA", "FECHAS_TS_LECTURA", "NUCLEO_TIPADO_LECTURA")

_vigentes: dict[str, bool] = {}


def activa(ajuste: str) -> bool:
    """¿Se lee ya de lo nuevo? Sin variable ni flag, no."""
    from config import settings

    forzada: bool | None = getattr(settings, ajuste)
    # shortcut: un refresco entre dos fragmentos de la misma consulta los mezclaría y esa
    # petición podría fallar; son microsegundos en un cambio que ocurre un par de veces.
    # Si pasa a cambiar a menudo, fijar el valor al entrar la petición.
    return _vigentes.get(ajuste, False) if forzada is None else forzada


def refrescar() -> None:
    """Relee las flags. Si la base no responde, sigue lo último leído."""
    from db.feature_flags import is_enabled

    try:
        _vigentes.update({ajuste: is_enabled(ajuste.lower()) for ajuste in AJUSTES})
    except Exception as exc:
        log.warning("lecturas_sin_refrescar", error=str(exc)[:200])
