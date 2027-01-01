"""SQL de la separación de fichas mezcladas (``services.empresas_mezcladas``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from db.database import now_utc_iso
from db.sql_fragments import nif_de_ute_sql
from shared.normalization import nif_de_relleno

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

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


def utes_por_revisar(conn: _PgConnAdapter, ids: Sequence[int]) -> dict[int, set[str]]:
    """Esas fichas y las UTE que tienen a alguna de miembro, con los nombres que firman.

    De una ficha con NIF de empresa cuenta solo su nombre: un contrato publicado a
    nombre de una UTE con ese NIF no la convierte en ella.
    """
    nombres: dict[int, set[str]] = {}
    for empresa_id, nombre in conn.execute(
        "WITH v AS (SELECT unnest(%s::int[]) AS empresa_id UNION "
        "           SELECT ute_empresa_id FROM ute_miembros WHERE miembro_empresa_id = ANY(%s)) "
        "SELECT e.empresa_id, e.nombre_canonico FROM v JOIN empresas e USING (empresa_id) "
        "UNION SELECT a.empresa_id, a.nombre FROM v JOIN adjudicaciones a USING (empresa_id) "
        "JOIN empresas e ON e.empresa_id = a.empresa_id "
        f"WHERE a.nombre IS NOT NULL AND (e.nif_canonico IS NULL OR {nif_de_ute_sql('e')})",
        (list(ids), list(ids)),
    ).fetchall():
        nombres.setdefault(int(empresa_id), set()).add(str(nombre))
    return nombres


def alias_de_miembros(conn: _PgConnAdapter, utes: Sequence[int]) -> dict[int, dict[int, set[str]]]:
    """``{ute: {miembro: sus nombres normalizados}}``."""
    miembros: dict[int, dict[int, set[str]]] = {}
    for ute, miembro, alias in conn.execute(
        "SELECT u.ute_empresa_id, u.miembro_empresa_id, a.alias_normalizado "
        "FROM ute_miembros u LEFT JOIN empresa_aliases a ON a.empresa_id = u.miembro_empresa_id "
        "WHERE u.ute_empresa_id = ANY(%s)",
        (list(utes),),
    ).fetchall():
        nombres = miembros.setdefault(int(ute), {}).setdefault(int(miembro), set())
        if alias:
            nombres.add(str(alias))
    return miembros


def fijar_miembros(conn: _PgConnAdapter, utes: Mapping[int, Collection[int]]) -> None:
    """Deja a cada ficha con esos miembros y ninguno más; sin miembros ni NIF de UTE no lo es."""
    pares = [(ute, miembro) for ute, miembros in utes.items() for miembro in miembros]
    columnas = ([ute for ute, _ in pares], [miembro for _, miembro in pares])
    conn.execute(
        "DELETE FROM ute_miembros u WHERE u.ute_empresa_id = ANY(%s) AND NOT EXISTS ("
        "  SELECT 1 FROM unnest(%s::int[], %s::int[]) AS v(ute, miembro) "
        "   WHERE v.ute = u.ute_empresa_id AND v.miembro = u.miembro_empresa_id)",
        (list(utes), *columnas),
    )
    conn.execute(
        "INSERT INTO ute_miembros (ute_empresa_id, miembro_empresa_id) "
        "SELECT * FROM unnest(%s::int[], %s::int[]) ON CONFLICT DO NOTHING",
        columnas,
    )
    conn.execute(
        "UPDATE empresas e SET es_ute = v.es_ute, updated_at = %s "
        "FROM unnest(%s::int[], %s::int[]) AS v(empresa_id, es_ute) "
        "WHERE e.empresa_id = v.empresa_id AND e.es_ute IS DISTINCT FROM v.es_ute "
        f"AND (v.es_ute = 1 OR NOT {nif_de_ute_sql('e')})",
        (now_utc_iso(), list(utes), [int(bool(m)) for m in utes.values()]),
    )


def quitar_nif_canonico(conn: _PgConnAdapter, ids: Sequence[int]) -> None:
    conn.execute(
        "UPDATE empresas SET nif_canonico = NULL, updated_at = %s WHERE empresa_id = ANY(%s)",
        (now_utc_iso(), list(ids)),
    )


def empresas_vacias(conn: _PgConnAdapter, ids: Sequence[int]) -> list[int]:
    """De esas fichas, las que no tienen contratos ni son socias de una UTE."""
    return [
        int(f[0])
        for f in conn.execute(
            "SELECT v.id FROM unnest(%s::int[]) AS v(id) "
            "WHERE NOT EXISTS (SELECT 1 FROM adjudicaciones a WHERE a.empresa_id = v.id) "
            "AND NOT EXISTS (SELECT 1 FROM ute_miembros u WHERE u.miembro_empresa_id = v.id) "
            "ORDER BY v.id",
            (list(ids),),
        ).fetchall()
    ]
