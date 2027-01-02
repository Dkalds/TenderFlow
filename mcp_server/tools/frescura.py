"""Hasta cuándo llegan los datos: lo que acompaña a cada respuesta sobre el mercado.

Sin ello el asistente contesta «no hay nada nuevo» con la misma seguridad tanto si no
lo hay como si la ingesta lleva tres días parada. Es lo mismo que avisa la web
(``GET /api/v1/meta/last-extraction``).
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Mapping
from typing import NotRequired, ParamSpec, TypedDict

from cachetools import TTLCache

from db.consulta_libre import JSONValue
from db.repositories.licitaciones import LicitacionRepository
from observability.logging import get_logger
from services.source_health import fuentes_paradas

P = ParamSpec("P")
log = get_logger(__name__)

#: Cinco minutos: solo cambia cuando termina una ingesta.
_reciente: TTLCache[str, dict[str, JSONValue]] = TTLCache(1, ttl=300)
_cerrojo = threading.Lock()


class _FuenteParada(TypedDict):
    nombre: str
    ultimo_dato: str


class SalidaDeMercado(TypedDict):
    """Lo que puede llevar, además de lo suyo, cualquier respuesta con datos del mercado."""

    #: La última vez que la ingesta leyó un anuncio, nuevo o ya conocido, de la fuente que sea.
    datos_hasta: NotRequired[str]
    #: Solo si las hay: fuentes que llevan demasiado sin traer datos nuevos.
    fuentes_paradas: NotRequired[list[_FuenteParada]]
    contenido_no_confiable: NotRequired[bool]


def olvidar() -> None:
    with _cerrojo:
        _reciente.clear()


def _frescura() -> dict[str, JSONValue]:
    """Las dos lecturas o ninguna: la fecha sola diría que no hay fuentes paradas."""
    with _cerrojo:
        guardada = _reciente.get("")
    if guardada is not None:
        return guardada
    frescura: dict[str, JSONValue] = {}
    if ultima := LicitacionRepository().get_last_extraction_date():
        frescura["datos_hasta"] = ultima
    if paradas := fuentes_paradas():
        frescura["fuentes_paradas"] = [
            {"nombre": p.nombre, "ultimo_dato": p.ultimo_dato} for p in paradas
        ]
    with _cerrojo:
        _reciente[""] = frescura
    return frescura


def con_frescura(
    fn: Callable[P, Mapping[str, JSONValue]],
) -> Callable[P, Mapping[str, JSONValue]]:
    """La tool ``fn``, con hasta cuándo llegan los datos al final de su respuesta."""

    @functools.wraps(fn)
    def fechada(*args: P.args, **kwargs: P.kwargs) -> Mapping[str, JSONValue]:
        salida = fn(*args, **kwargs)
        try:
            return {**salida, **_frescura()}
        except Exception as exc:
            # Es un añadido: falle lo que falle, no tira una respuesta que ya está.
            log.warning("mcp_frescura_no_disponible", error=str(exc))
            return salida

    return fechada
