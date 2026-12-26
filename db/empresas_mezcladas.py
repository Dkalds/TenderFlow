"""SQL de la separación de fichas mezcladas (``services.empresas_mezcladas``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from db.database import now_utc_iso
from shared.normalization import nif_de_relleno

if TYPE_CHECKING:
    from collections.abc import Sequence

    from db.connection import _PgConnAdapter


class ContratoDeFicha(NamedTuple):
    """Una adjudicación enlazada, con lo que hace falta para agruparla."""

    id: int
    empresa_id: int
    nombre: str
    nif: str | None
    es_pyme: int | None


class TrasladoAlias(NamedTuple):
    """Un nombre que cambia de ficha; sin ``destino``, solo se quita de ``origen``."""

    origen: int
    alias: str
    destino: int | None


def fichas_con_nif_de_relleno(conn: _PgConnAdapter) -> list[int]:
    """Fichas cuyo NIF canónico es de relleno o va enmascarado, por ``empresa_id``.

    El filtro es el de Python y no una copia en SQL: la lista de textos de relleno
    vive en ``shared.normalization``.
    """
    return [
        int(empresa_id)
        for empresa_id, nif in conn.execute(
            "SELECT empresa_id, nif_canonico FROM empresas "
            "WHERE nif_canonico IS NOT NULL ORDER BY empresa_id"
        ).fetchall()
        if nif_de_relleno(nif)
    ]


def contratos_de_fichas(conn: _PgConnAdapter, ids: Sequence[int]) -> list[ContratoDeFicha]:
    filas = conn.execute(
        "SELECT id, empresa_id, COALESCE(nombre, ''), nif, es_pyme FROM adjudicaciones "
        "WHERE empresa_id = ANY(%s) ORDER BY id",
        (list(ids),),
    ).fetchall()
    return [ContratoDeFicha(int(f[0]), int(f[1]), str(f[2]), f[3], f[4]) for f in filas]


def trasladar_alias(conn: _PgConnAdapter, traslados: Sequence[TrasladoAlias]) -> None:
    """Lleva cada nombre a su ficha, con el NIF, la fuente y la fecha que tenía.

    También las decisiones automáticas de la cola que apuntaban al origen: si no,
    deshacer una buscaría sus contratos donde ya no están.
    """
    if not traslados:
        return
    tabla = "unnest(%s::int[], %s::text[], %s::int[]) AS t(origen, alias, destino)"
    columnas = (
        [t.origen for t in traslados],
        [t.alias for t in traslados],
        [t.destino for t in traslados],
    )
    conn.execute(
        "INSERT INTO empresa_aliases "
        "(empresa_id, alias_normalizado, nif_variante, fuente, confianza, created_at) "
        "SELECT t.destino, a.alias_normalizado, a.nif_variante, a.fuente, a.confianza, a.created_at "
        f"FROM {tabla} "
        "JOIN empresa_aliases a ON a.empresa_id = t.origen AND a.alias_normalizado = t.alias "
        "WHERE t.destino IS NOT NULL "
        "ON CONFLICT (empresa_id, alias_normalizado, COALESCE(nif_variante, '')) DO NOTHING",
        columnas,
    )
    conn.execute(
        f"DELETE FROM empresa_aliases a USING {tabla} "
        "WHERE a.empresa_id = t.origen AND a.alias_normalizado = t.alias",
        columnas,
    )
    conn.execute(
        f"UPDATE empresa_review_queue q SET empresa_resuelta_id = t.destino FROM {tabla} "
        "WHERE t.destino IS NOT NULL AND q.empresa_resuelta_id = t.origen "
        "AND q.alias_normalizado = t.alias",
        columnas,
    )


def quitar_nif_canonico(conn: _PgConnAdapter, ids: Sequence[int]) -> None:
    conn.execute(
        "UPDATE empresas SET nif_canonico = NULL, updated_at = %s WHERE empresa_id = ANY(%s)",
        (now_utc_iso(), list(ids)),
    )
