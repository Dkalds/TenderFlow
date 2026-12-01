"""El corte por día de una lectura con tope (ADR-026, camino 2).

Una superficie que no puede agregar en SQL lee como mucho ``tope`` filas,
ordenadas por una fecha descendente, y pide una de más para saber si cortó.
Si cortó, este corte saca entero el día de la fila sobrante: así la respuesta
puede declarar una frontera limpia —están todas las de después de ese día y
ninguna de ese día o anterior— en vez de un día a medias.

Por día y no por cadena porque en las columnas de fecha conviven
``2026-05-01`` y ``2026-05-01T10:00:00+00:00``: comparando el texto entero, el
corte dejaba dentro parte del día que dice excluir.

El orden de texto es cronológico solo si toda fecha empieza por
``YYYY-MM-DD``: un ``31/12/2016`` legado ordenaría por encima de cualquier
``20xx``. Lo garantizan el CHECK de formato de ``v59`` en toda escritura nueva y
la medición del 2026-12-01 en producción: cero valores no ISO en
``licitaciones.fecha_publicacion`` y en ``adjudicaciones.fecha_adjudicacion``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeVar

_Fila = TypeVar("_Fila", bound=Mapping[str, object])


def _dia(valor: object) -> str | None:
    return str(valor)[:10] if valor else None


def recortar_por_dia(leidas: list[_Fila], clave: str, tope: int) -> tuple[list[_Fila], str | None]:
    """``(filas, corte)``: las leídas hasta ``tope``, sin el día que el tope parte.

    ``leidas`` viene ordenada por ``clave`` descendente con las sin fecha al
    final, y con hasta ``tope + 1`` filas. Sin la fila de más no hay corte:
    vuelve ``(leidas, None)``. Con el corte en las sin fecha, salen esas y el
    corte es ``None``: están todas las fechadas y ninguna sin fecha (quien
    llama distingue ese caso por su propio flag de truncado).
    """
    if len(leidas) <= tope:
        return leidas, None
    corte = _dia(leidas[tope][clave])
    return [f for f in leidas[:tope] if _dia(f[clave]) != corte], corte
