"""Reparaciones de datos guardados que quitan lo que nunca fue cierto.

Tres, todas por ``scheduler/reparacion_protegida.py`` (ensayo, comprobación de cada
lote y diario para deshacer):

- **Historial de importe**: las filas que solo guardan el ruido de cuando la columna
  era ``real`` (``db/historial_ruido.py``), con sus eventos de «modificación».
- **Eventos de plazo**: los que nacieron porque un plazo llegó por primera vez. Se
  borran: ningún tipo de evento los describe y el código actual ya no los crea.
- **Filas fuera del radar**: avisos de modificación de TED guardados como licitación,
  fichas que PSCP dejó de publicar y avisos cuyo CPV principal es de otro sector. Se
  conservan con su universo, no se borran.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from db.historial_ruido import candidatos_ruido_importe
from db.reparaciones_datos import (
    CAMPOS_DE_PLAZO,
    COLUMNAS_AL_RETIRAR,
    borrar_eventos,
    borrar_historial_de_importe,
    eventos_de_historial,
    mismos_totales,
    retirar,
    siguen_en_el_radar,
)
from shared.numeric import FLOAT_REL_TOL_HISTORIAL, values_equal

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter
    from db.diario_reparaciones import Cambio

_LOTE_LECTURA: Final = 2000


def _motivos(conn: _PgConnAdapter, licitaciones: Sequence[str], ajenos: int) -> list[str]:
    """Lo que ninguna de las tres puede hacer."""
    motivos = [f"{ajenos} cambios que la reparación no hace"] if ajenos else []
    if not mismos_totales(conn, licitaciones):
        motivos.append("cambian los contratos o los importes")
    return motivos


# ── Historial de importe ─────────────────────────────────────────────────────


def es_ruido(antes: float | None, despues: float | None) -> bool:
    """True si el «cambio» de importe cabe en el ruido de float4.

    Sin uno de los dos valores (snapshot truncado, licitación borrada) la fila
    no se juzga. Los iguales en bits también son ruido: el snapshot siguiente
    se leyó de la misma columna float4 que el anterior.
    """
    if antes is None or despues is None:
        return False
    return values_equal(antes, despues, rel_tol=FLOAT_REL_TOL_HISTORIAL)


def historial_de_ruido() -> list[int]:
    """Los ids de ``licitaciones_history`` que son solo ruido de importe."""
    ids: list[int] = []
    desde = 0
    while lote := candidatos_ruido_importe(desde, _LOTE_LECTURA):
        desde = lote[-1]["history_id"]
        ids += [c["history_id"] for c in lote if es_ruido(c["antes"], c["despues"])]
    return ids


def borrar_historial(conn: _PgConnAdapter, ids: list[int]) -> dict[str, int]:
    eventos, historial = borrar_historial_de_importe(conn, ids)
    return {"historial": historial, "eventos": eventos}


def comprobar_historial(conn: _PgConnAdapter, ids: list[int], hechos: list[Cambio]) -> list[str]:
    """Solo se fueron las filas pedidas y sus eventos, y ninguno se quedó sin su fila."""
    pedidas = set(ids)
    borradas: set[object] = set()
    licitaciones: set[str] = set()
    ajenos = 0
    for c in hechos:
        antes = c.antes or {}
        if c.op == "D" and c.tabla == "licitaciones_history" and antes["id"] in pedidas:
            borradas.add(antes["id"])
            licitaciones.add(str(antes["id_externo"]))
        elif c.op == "D" and c.tabla == "contrato_eventos" and antes["history_id"] in pedidas:
            licitaciones.add(str(antes["licitacion_id"]))
        else:
            ajenos += 1
    motivos = _motivos(conn, sorted(licitaciones), ajenos)
    if borradas != pedidas:
        motivos.append(f"faltan {len(pedidas - borradas)} filas de historial por borrar")
    if sueltos := eventos_de_historial(conn, ids):
        motivos.append(f"{sueltos} eventos se quedan sin su fila de historial")
    return motivos


# ── Eventos de plazo ─────────────────────────────────────────────────────────


def borrar_eventos_de_plazo(conn: _PgConnAdapter, ids: list[int]) -> dict[str, int]:
    return {"eventos": borrar_eventos(conn, ids)}


def comprobar_eventos_de_plazo(
    conn: _PgConnAdapter, ids: list[int], hechos: list[Cambio]
) -> list[str]:
    """Solo se fueron esos eventos, y cada uno era un plazo sin valor anterior."""
    propios = {
        (c.antes or {})["id"]: str((c.antes or {})["licitacion_id"])
        for c in hechos
        if c.op == "D"
        and c.tabla == "contrato_eventos"
        and (c.antes or {})["campo"] in CAMPOS_DE_PLAZO
        and not (c.antes or {})["valor_antes"]
    }
    motivos = _motivos(conn, sorted(set(propios.values())), len(hechos) - len(propios))
    if set(propios) != set(ids):
        motivos.append("no se borraron exactamente los eventos pedidos")
    return motivos


# ── Filas fuera del radar ────────────────────────────────────────────────────


def sacar_del_radar(conn: _PgConnAdapter, ids: list[str], universo: str) -> dict[str, int]:
    return {"licitaciones": retirar(conn, ids, universo)}


def comprobar_fuera_del_radar(
    conn: _PgConnAdapter, ids: list[str], hechos: list[Cambio]
) -> list[str]:
    """Las pedidas siguen en la base, sin cambiar otra cosa, y ya no se enseñan."""
    pedidas = set(ids)
    marcadas = {
        (c.antes or {})["id_externo"]
        for c in hechos
        if c.op == "U" and c.tabla == "licitaciones" and c.columnas() <= COLUMNAS_AL_RETIRAR
    }
    scores = sum(
        c.op == "D"
        and c.tabla == "licitacion_tecnologia_score"
        and (c.antes or {})["licitacion_id"] in pedidas
        for c in hechos
    )
    motivos = _motivos(conn, ids, len(hechos) - len(marcadas) - scores)
    if marcadas != pedidas:
        motivos.append("no se marcaron exactamente las licitaciones pedidas")
    if siguen := siguen_en_el_radar(conn, ids):
        motivos.append(f"{len(siguen)} licitaciones siguen en el radar")
    return motivos
