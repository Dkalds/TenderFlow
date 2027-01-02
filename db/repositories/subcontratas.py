"""Contratos grandes recién adjudicados a otra empresa, para ofrecerse como subcontrata.

Una fila por expediente y empresa. Qué encaja con quien mira lo decide
``services/subcontratas.py``.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date
from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    TOLERANCIA_SOBRECOSTE,
    empresa_key_sql,
    es_ute_sql,
    exclude_duplicados_presentacion_sql,
    universo_competencia_sql,
)
from shared.sistema_contratacion import MARCOS


class FilaAdjudicacionGrande(TypedDict):
    """Lo que una empresa ha ganado en un expediente, sumados sus lotes."""

    id_externo: str
    titulo: str | None
    descripcion: str | None
    organo_contratacion: str | None
    cpv: str | None
    ccaa: str | None
    duracion_valor: float | None
    duracion_unidad: str | None
    #: Lo que dice el anuncio, tal cual (``v254``).
    subcontratacion: str | None
    empresa_id: int | None
    empresa: str
    es_ute: bool
    importe: float
    fecha_adjudicacion: str


# La empresa que mira, las UTE de las que es miembro y, si la UTE se publicó empresa a
# empresa, también sus socias: por eso se busca en todo el lote y no solo en la fila.
_ES_TUYA_SQL = (
    "EXISTS (SELECT 1 FROM adjudicaciones t WHERE t.licitacion_id = a.licitacion_id "
    "AND t.lote_id IS NOT DISTINCT FROM a.lote_id "
    "AND (t.empresa_id = ANY(%(empresas)s) OR t.nif_normalizado = ANY(%(nifs)s) "
    "OR t.empresa_id IN (SELECT u.ute_empresa_id FROM ute_miembros u "
    "WHERE u.miembro_empresa_id = ANY(%(empresas)s))))"
)


def adjudicaciones_grandes(
    *,
    desde: date,
    hasta: date,
    importe_minimo: float,
    empresas_propias: Collection[int],
    nifs_propios: Collection[str],
) -> list[FilaAdjudicacionGrande]:
    """De la más reciente a la más antigua, sin lo de la empresa que mira.

    Un acuerdo marco o un SDA no entra: su importe es un techo que nadie ha encargado
    todavía; sus contratos basados, sí. Un importe repetido entre lotes se cuenta una vez, y
    el que supera en la mitad el presupuesto es un error de la fuente.
    """
    importe = "sum(DISTINCT a.importe_adjudicado)"
    sql = f"""
        SELECT l.id_externo, l.titulo, l.descripcion, l.organo_contratacion, l.cpv, l.ccaa,
               l.duracion_valor, l.duracion_unidad, l.subcontratacion,
               max(a.empresa_id) AS empresa_id,
               COALESCE(max(e.nombre_canonico), max(a.nombre)) AS empresa,
               COALESCE(bool_or({es_ute_sql("e")}), FALSE) AS es_ute,
               {importe} AS importe,
               max(left(a.fecha_adjudicacion, 10)) AS fecha_adjudicacion
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
        WHERE a.fecha_adjudicacion >= %(desde)s AND left(a.fecha_adjudicacion, 10) <= %(hasta)s
          AND {universo_competencia_sql()}
          AND {exclude_duplicados_presentacion_sql("l.id_externo")}
          AND COALESCE(l.sistema_contratacion, '') <> ALL(%(marcos)s)
          AND NOT {_ES_TUYA_SQL}
        GROUP BY l.id_externo, {empresa_key_sql("a")}
        HAVING {importe} >= %(minimo)s
           AND (COALESCE(l.importe, 0) <= 0
                OR {importe} <= l.importe * {TOLERANCIA_SOBRECOSTE})
        ORDER BY fecha_adjudicacion DESC, importe DESC, l.id_externo
    """
    params = {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "minimo": importe_minimo,
        "marcos": sorted(MARCOS),
        "empresas": sorted(empresas_propias),
        "nifs": sorted(nifs_propios),
    }
    with connect_read() as c:
        return typed_rows(FilaAdjudicacionGrande, rows_to_dicts(c.execute(sql, params)))
