"""SQL de la resolución automática de la cola de duplicados (ADR-022, ADR-026).

Lo que decide cada par —qué cuenta como señal y qué como contradicción— es la
función pura de ``services/dedupe_revision.py``; aquí solo se leen los pares con
lo que esa regla compara y se escribe lo que decidió. Va aparte de
``db/repositories/dedupe.py``, que es el SQL de los detectores.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import (
    PREFIJO_AUTO,
    decision_automatica_sql,
    rows_to_dicts,
    typed_rows,
)

# Privado a propósito, como `_publicable_sql` en el detector: la misma definición
# de «fila con sustancia» con la que la superficie pública decide si la publica.
from db.repositories.publico import _sustancia_sql
from db.sql_fragments import universo_producto_sql

if TYPE_CHECKING:
    from collections.abc import Sequence


class LadoDelPar(TypedDict):
    """Una de las dos filas de un par, con lo que compara la regla."""

    id_externo: str
    fuente: str | None
    titulo: str | None
    cpv: str | None
    estado: str | None
    importe: float | None
    importe_tipo: str | None
    valor_estimado: float | None
    fecha_publicacion: str | None
    fecha_limite: str | None


class ParPorDecidir(TypedDict):
    """Un par de :func:`pares_por_decidir`: la fila que se esconde y la que se queda."""

    clave_match: str
    duplicada: LadoDelPar
    canonica: LadoDelPar
    #: La duplicada se publicaría y la canónica no: confirmar borraría el contrato.
    canonica_sin_sustancia: bool
    #: Nadie lo ha decidido todavía; ``False`` si vuelve porque su fuente releyó una fila.
    sin_decidir: bool


class AdjudicatarioDelPar(TypedDict):
    """Una adjudicación de una de las dos filas."""

    licitacion_id: str
    nif: str | None
    nombre: str | None
    empresa_id: int | None
    importe: float | None


_COLUMNAS_LADO: tuple[str, ...] = tuple(LadoDelPar.__annotations__)


def _con_sustancia_sql(alias: str) -> str:
    return f"coalesce({_sustancia_sql(alias)} AND {universo_producto_sql(alias)}, false)"


#: Lo que una regla puede decidir: un par que nadie ha mirado, o uno que ya
#: decidió ella y cuyas filas se han vuelto a leer de la fuente desde entonces. El que
#: rechazó porque la canónica no se publica vuelve en cuanto se publica: la etiqueta de
#: tecnología que lo permite llega sin releer la fuente.
_POR_DECIDIR = (
    "((d.status = 'pending' AND d.resolved_at IS NULL) "
    f"OR ({decision_automatica_sql('d')} "
    "AND (greatest(l.fecha_extraccion, lc.fecha_extraccion) > d.resolved_at "
    f"OR (d.status = 'rejected' AND d.resolved_by = '{PREFIJO_AUTO}canonica_no_publicable' "
    f"AND {_con_sustancia_sql('lc')}))))"
)


def pares_por_decidir(limit: int) -> list[ParPorDecidir]:
    """Los pares que toca decidir, los que nunca se decidieron primero.

    ``fecha_extraccion`` cambia en cada relectura de la fuente, así que un par
    ya decidido vuelve a salir una vez por relectura; al escribirse la decisión,
    ``resolved_at`` lo saca hasta la siguiente. ``idx_lic_dup_status`` acota la
    tabla de marcas y las dos filas van por clave primaria.
    """
    lados = ", ".join(
        f"{alias}.{col} AS {prefijo}_{col}"
        for alias, prefijo in (("l", "dup"), ("lc", "can"))
        for col in _COLUMNAS_LADO
    )
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"SELECT coalesce(d.clave_match, '') AS clave_match, {lados}, "
                f"{_con_sustancia_sql('l')} AND NOT {_con_sustancia_sql('lc')} "
                "AS canonica_sin_sustancia, d.resolved_at IS NULL AS sin_decidir "
                "FROM licitaciones_duplicados d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "JOIN licitaciones lc ON lc.id_externo = d.canonical_id "
                f"WHERE {_POR_DECIDIR} "
                "ORDER BY d.resolved_at NULLS FIRST, d.licitacion_id LIMIT %s",
                (limit,),
            )
        )

    def _lado(fila: dict[str, object], prefijo: str) -> LadoDelPar:
        return typed_rows(LadoDelPar, [{c: fila[f"{prefijo}_{c}"] for c in _COLUMNAS_LADO}])[0]

    return [
        ParPorDecidir(
            clave_match=str(f["clave_match"]),
            duplicada=_lado(f, "dup"),
            canonica=_lado(f, "can"),
            canonica_sin_sustancia=bool(f["canonica_sin_sustancia"]),
            sin_decidir=bool(f["sin_decidir"]),
        )
        for f in filas
    ]


def adjudicatarios_de(ids: Sequence[str]) -> dict[str, list[AdjudicatarioDelPar]]:
    """Las adjudicaciones de *ids*, agrupadas por expediente."""
    if not ids:
        return {}
    with connect_read() as c:
        filas = typed_rows(
            AdjudicatarioDelPar,
            rows_to_dicts(
                c.execute(
                    "SELECT a.licitacion_id, a.nif, a.nombre, a.empresa_id, "
                    "a.importe_adjudicado AS importe "
                    "FROM adjudicaciones a WHERE a.licitacion_id = ANY(%s)",
                    (list(ids),),
                )
            ),
        )
    por_id: dict[str, list[AdjudicatarioDelPar]] = {}
    for fila in filas:
        por_id.setdefault(fila["licitacion_id"], []).append(fila)
    return por_id


def aplicar_decisiones(decisiones: Sequence[tuple[str, str, str, str]]) -> int:
    """Escribe ``(licitacion_id, canonical_id, estado, regla)`` y devuelve cuántas aplicó.

    El ``WHERE`` repite que la marca siga sin decidir por una persona y apunte a
    la misma canónica: entre la lectura y esta escritura alguien pudo resolverla
    desde la consola, o una referencia explícita cambiarla de pareja.
    """
    if not decisiones:
        return 0
    ids, canonicas, estados, reglas = zip(*decisiones, strict=True)
    with connect() as c:
        cur = c.execute(
            "UPDATE licitaciones_duplicados d "
            "SET status = v.estado, resolved_at = %s, resolved_by = v.regla "
            "FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[]) "
            "AS v(licitacion_id, canonical_id, estado, regla) "
            "WHERE d.licitacion_id = v.licitacion_id AND d.canonical_id = v.canonical_id "
            f"AND ((d.status = 'pending' AND d.resolved_at IS NULL) OR {decision_automatica_sql('d')})",
            (now_utc_iso(), list(ids), list(canonicas), list(estados), list(reglas)),
        )
        return int(cur.rowcount or 0)
