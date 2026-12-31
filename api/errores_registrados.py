"""Guarda en ``client_errors`` los fallos de la API, sin retrasar la respuesta.

De cada uno queda la clase de la excepción, el método, la plantilla de la ruta y el
commit. Ni el texto de la excepción ni la URL: pueden traer valores de una consulta o
datos de quien la hizo, y esos solo van al log.

El manejador del error solo deja una nota en una cola; un hilo la escribe. Con la base
caída espera ese hilo, no la petición, y lo que no cabe en la cola se pierde: el log ya
lo tiene. Lo que falla al escribir no se vuelve a anotar.
"""

from __future__ import annotations

import contextlib
import queue
import threading

from starlette.types import Scope

from api.rutas import plantilla_de_ruta
from config.settings_entorno import commit_corto, commit_desplegado
from db.repositories.client_errors import ORIGEN_API, registrar
from observability.logging import get_logger

log = get_logger(__name__)

_EN_COLA = 200
#: Corta: sale del mismo plazo de apagado que la cola de trabajo (``api/app.py``).
_ESPERA_AL_PARAR_S = 1.0

_cola: queue.Queue[tuple[str, str] | None] = queue.Queue(maxsize=_EN_COLA)
_hilo: threading.Thread | None = None


def anotar(scope: Scope, exc: Exception) -> None:
    """Deja el fallo para el hilo que escribe; sin él no hace nada. Nunca lanza."""
    if _hilo is None:
        return
    try:
        plantilla = plantilla_de_ruta(scope)
        # Sin ruta que casara, el método es el texto que mandó quien pregunta.
        ruta = f"{scope['method']} {plantilla}" if plantilla else "sin ruta"
        _cola.put_nowait((type(exc).__name__, ruta))
    except Exception as fallo:
        log.warning("error_de_la_api_sin_anotar", error=type(fallo).__name__)


def _escribir() -> None:
    while (nota := _cola.get()) is not None:
        clase, ruta = nota
        try:
            registrar(
                mensaje=clase,
                ruta=ruta,
                origen=ORIGEN_API,
                build=commit_corto(commit_desplegado()),
            )
        except Exception as fallo:
            log.warning("error_de_la_api_sin_guardar", error=type(fallo).__name__)


def arrancar() -> None:
    global _hilo
    _hilo = threading.Thread(target=_escribir, name="errores-api", daemon=True)
    _hilo.start()


def detener() -> None:
    """Escribe lo pendiente si da tiempo; con la base caída el hilo muere con el proceso."""
    global _hilo
    hilo, _hilo = _hilo, None
    if hilo is None:
        return
    with contextlib.suppress(queue.Full):
        _cola.put_nowait(None)
    hilo.join(timeout=_ESPERA_AL_PARAR_S)
