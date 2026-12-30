"""Lecturas para predecesor y expedientes similares (C1.3).

Todo el SQL vive aquí (ADR-022). El criterio —qué cuenta como predecesor, cómo
se ordenan los similares, cuándo se declara `metodo`— está en
``services/similares.py``.
"""

from __future__ import annotations

from typing import Any, TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    PRESUPUESTO_DE_LA_BAJA_SQL,
    cpv4_rango_sql,
    empresa_key_sql,
    exclude_duplicados_presentacion_sql,
    organo_normalizado_sql,
    plegar_organo,
)

#: Columnas que describen un candidato. Deliberadamente cortas: la ficha de
#: similares no es un listado completo, es una pista para abrir el expediente.
_COLS = (
    "l.id_externo, l.titulo, l.organo_contratacion, l.organo_id, l.cpv, "
    "l.importe, l.importe_base_sin_iva, l.estado, l.fecha_publicacion, l.fecha_limite"
)


class ObjetivoSimilaresRow(TypedDict):
    """``_COLS`` más la descripción: la fila de :func:`objetivo`."""

    id_externo: str
    titulo: str
    organo_contratacion: str | None
    organo_id: int | None
    cpv: str | None
    importe: float | None
    importe_base_sin_iva: float | None
    estado: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    descripcion: str | None


def objetivo(id_externo: str) -> ObjetivoSimilaresRow | None:
    """El expediente sobre el que se buscan predecesor y similares."""
    with connect_read() as c:
        filas = typed_rows(
            ObjetivoSimilaresRow,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_COLS}, l.descripcion FROM licitaciones l "
                    "WHERE l.id_externo = %s LIMIT 1",
                    (id_externo,),
                )
            ),
        )
    return filas[0] if filas else None


def candidatos_a_predecesor(
    *,
    id_externo: str,
    organo_id: int | None,
    organo_contratacion: str | None,
    cpv4: str | None,
    antes_de: str | None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Contratos **adjudicados** del MISMO órgano, anteriores, con CPV4 igual.

    Las tres condiciones son las que hacen que la palabra «predecesor» signifique
    algo: mismo comprador, mismo tipo de objeto, y antes en el tiempo. Sin la
    primera sería "un contrato parecido de cualquiera", que es lo que devuelven
    los similares y ya tiene su sitio.

    El órgano se compara por `organo_id` cuando el maestro lo resolvió (C1.2) y
    por texto cuando no: la misma lectura dual que la analítica, por el mismo
    motivo — un expediente sin resolver sigue siendo un expediente. El texto es
    el nombre plegado de :func:`organo_normalizado_sql`, que tiene índice propio
    (v146): con ``lower(btrim(...))``, que no lo tiene, cada consulta de un
    órgano sin resolver recorría la tabla entera — y la competencia esperada de
    la ficha pregunta por el predecesor cada vez que se abre un expediente.

    La identidad del adjudicatario (`adjudicatario_clave`, la de
    :func:`empresa_key_sql`; `empresa_id` y NIF) viaja para que la competencia
    esperada pueda marcar al incumbente entre los rivales, enlazar su dossier y
    reconocer a la propia organización. La respuesta de `/similares` no la
    publica.
    """
    if not cpv4:
        return []
    condiciones = [
        "l.id_externo <> %s",
        "a.importe_adjudicado IS NOT NULL",
        "l.cpv LIKE %s",
        exclude_duplicados_presentacion_sql("l.id_externo"),
    ]
    params: list[object] = [id_externo, f"{cpv4}%"]

    plegado = plegar_organo(organo_contratacion)
    if organo_id is not None:
        condiciones.append("l.organo_id = %s")
        params.append(organo_id)
    elif plegado:
        condiciones.append(f"{organo_normalizado_sql('l')} = %s")
        params.append(plegado)
    else:
        # Sin órgano no hay predecesor posible: devolverlo sería llamar
        # «predecesor» a un contrato de otro comprador.
        return []

    if antes_de:
        condiciones.append("COALESCE(l.fecha_publicacion, l.fecha_extraccion) < %s")
        params.append(antes_de)

    params.append(limit)
    sql = (
        f"SELECT {_COLS}, a.importe_adjudicado, a.nombre AS adjudicatario, "
        "       a.fecha_adjudicacion, a.empresa_id AS adjudicatario_empresa_id, "
        f"      a.nif AS adjudicatario_nif, {empresa_key_sql('a')} AS adjudicatario_clave, "
        f"      {PRESUPUESTO_DE_LA_BAJA_SQL} AS presupuesto_de_la_baja "
        "FROM licitaciones l "
        "JOIN adjudicaciones a ON a.licitacion_id = l.id_externo "
        "LEFT JOIN lotes lo ON lo.id = a.lote_id "
        "WHERE " + " AND ".join(condiciones) + " "
        "ORDER BY COALESCE(l.fecha_publicacion, l.fecha_extraccion) DESC "
        "LIMIT %s"
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, params))


def candidatos_a_similar(
    *, id_externo: str, cpv4: str | None, limit: int = 100
) -> list[dict[str, Any]]:
    """Expedientes de CUALQUIER órgano con el mismo CPV4.

    A diferencia del predecesor, aquí el órgano no importa: la pregunta es «qué
    más se está comprando parecido a esto», y acotarla al mismo comprador la
    convertiría en la anterior.
    """
    if not cpv4:
        return []
    del_cpv, params_cpv = cpv4_rango_sql(cpv4)
    # Por fecha de publicación o, si falta, de extracción. En dos ramas y no con
    # un COALESCE para que cada una lea su índice y pare en `limit`: con él se
    # recorría la tabla entera. Las columnas anchas, solo de las que quedan.
    comunes = (
        f"{del_cpv} AND l.id_externo <> %s "
        f"AND {exclude_duplicados_presentacion_sql('l.id_externo')}"
    )
    sql = (
        "WITH candidatas AS ("
        "  (SELECT l.id_externo, l.fecha_publicacion AS fecha FROM licitaciones l "
        f"   WHERE l.fecha_publicacion IS NOT NULL AND {comunes} "
        "    ORDER BY l.fecha_publicacion DESC, l.id_externo LIMIT %s) "
        "  UNION ALL "
        "  (SELECT l.id_externo, l.fecha_extraccion FROM licitaciones l "
        f"   WHERE l.fecha_publicacion IS NULL AND {comunes} "
        "    ORDER BY l.fecha_extraccion DESC, l.id_externo LIMIT %s)"
        "), ultimas AS ("
        "  SELECT id_externo, fecha FROM candidatas ORDER BY fecha DESC, id_externo LIMIT %s"
        ") "
        f"SELECT {_COLS} FROM ultimas u JOIN licitaciones l ON l.id_externo = u.id_externo "
        "ORDER BY u.fecha DESC, u.id_externo"
    )
    rama = [*params_cpv, id_externo, limit]
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, [*rama, *rama, limit]))
