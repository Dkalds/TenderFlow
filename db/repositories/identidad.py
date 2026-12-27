"""Identidad de una licitación: resolución de los ids anteriores a una re-key.

:func:`resolver_id_licitacion` devuelve el id exacto si existe y, si no, la fila
a la que su alias de ``licitaciones_id_anterior`` (v163) redirige. Es la única
función que las rutas de la API, la ficha pública y el MCP usan para aceptar un
``id_externo`` que un cliente guardó antes de una re-key.

Las consultas de la re-key de PLACSP (relleno del órgano, colisiones, inventario
de pisadas y limpieza de hijas) se retiraron al darla por terminada: lo que se
hizo está en ``docs/runbooks/rekey-placsp-organo.md``.
"""

from __future__ import annotations

from typing import NamedTuple

from db.database import connect_read

__all__ = ["IdResuelto", "resolver_id_licitacion"]


class IdResuelto(NamedTuple):
    """El ``id_externo`` vigente de una licitación y cómo se llegó a él."""

    id_externo: str
    #: ``True`` si el id pedido era un alias de ``licitaciones_id_anterior``.
    via_alias: bool


def resolver_id_licitacion(id_externo: str) -> IdResuelto | None:
    """El id exacto si la fila existe; si no, el destino de su alias; si no, ``None``.

    Dos consultas por la clave primaria de cada tabla. El orden importa: una
    fila que exista con ese id manda aunque también haya un alias con el mismo
    texto (no debería pasar —la re-key inserta el alias al borrar la vieja—,
    pero si pasara, el dato real gana a la redirección).
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT id_externo FROM licitaciones WHERE id_externo = %s", (id_externo,)
        ).fetchone()
        if fila is not None:
            return IdResuelto(str(fila[0]), via_alias=False)
        alias = c.execute(
            "SELECT id_externo FROM licitaciones_id_anterior WHERE id_anterior = %s",
            (id_externo,),
        ).fetchone()
    if alias is None:
        return None
    return IdResuelto(str(alias[0]), via_alias=True)
