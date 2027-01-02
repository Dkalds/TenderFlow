"""Los expedientes de los que se aprende cuándo sale el concurso siguiente de un contrato.

Qué dos expedientes son el mismo contrato en dos ediciones, y qué se concluye de
ello, lo decide ``services/relicitacion.py``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    DATOS_PRORROGA_SQL,
    cpv4_sql,
    exclude_duplicados_sql,
    fecha_fin_sql,
    fecha_sql,
)

__all__ = ["DatosProrroga", "ExpedienteRow", "load_expedientes"]


class DatosProrroga(TypedDict):
    """De qué se deduce cuánto puede alargarse un contrato (``DATOS_PRORROGA_SQL``)."""

    licitacion_id: str
    titulo: str | None
    cpv: str | None
    sistema_contratacion: str | None
    fecha_inicio: str | None
    #: Sin prórrogas: lo declarado o, si no, lo que hay entre sus fechas.
    duracion_meses: Decimal | None
    importe_base_sin_iva: float | None
    valor_estimado: float | None


class ExpedienteRow(DatosProrroga):
    """Un expediente de :func:`load_expedientes`."""

    organo_id: int
    publicacion: date
    fecha_limite: str | None
    #: Cuándo acaba el contrato; ``None`` si no se ha adjudicado o no consta.
    fin: str | None


def load_expedientes() -> list[ExpedienteRow]:
    """Los expedientes de cada órgano y CPV-4 que se han podido repetir, por publicación.

    Se quedan fuera los segmentos cuya primera y última publicación no distan 180 días:
    ahí no puede haber dos ediciones del mismo contrato. Tampoco entran los anuncios
    previos ni las consultas de mercado, que avisan del concurso pero no lo son, ni lo
    anulado. El orden es contractual: quien empareja recorre cada segmento seguido.
    """
    # S608 no aplica: todo lo interpolado son fragmentos constantes del código.
    sql = f"""
        WITH l AS MATERIALIZED (
            SELECT l.id_externo, l.organo_id, {cpv4_sql()} AS cpv4, l.cpv, l.titulo,
                   l.sistema_contratacion, l.fecha_inicio, l.fecha_fin, l.fecha_limite,
                   l.duracion_valor, l.duracion_unidad, l.importe_base_sin_iva,
                   l.valor_estimado, {fecha_sql("l.fecha_publicacion")} AS publicacion
            FROM licitaciones l
            WHERE l.organo_id IS NOT NULL
              AND COALESCE(l.estado, '') NOT IN ('AGR', 'PRE', 'CPM', 'ANUL')
              AND {exclude_duplicados_sql()}
        ), segmentos AS (
            SELECT organo_id, cpv4 FROM l
            WHERE cpv4 <> '' AND publicacion BETWEEN '2000-01-01' AND CURRENT_DATE
            GROUP BY organo_id, cpv4
            HAVING max(publicacion) - min(publicacion) >= 180
        )
        SELECT l.id_externo AS licitacion_id, l.titulo, l.cpv, l.fecha_inicio,
               {DATOS_PRORROGA_SQL}, l.organo_id, l.publicacion, l.fecha_limite,
               CASE WHEN a.licitacion_id IS NOT NULL THEN {fecha_fin_sql()} END AS fin
        FROM l
        JOIN segmentos s ON s.organo_id = l.organo_id AND s.cpv4 = l.cpv4
        LEFT JOIN (
            SELECT licitacion_id, min(fecha_adjudicacion) AS fecha_adjudicacion
            FROM adjudicaciones GROUP BY licitacion_id
        ) a ON a.licitacion_id = l.id_externo
        WHERE l.publicacion BETWEEN '2000-01-01' AND CURRENT_DATE
        ORDER BY l.organo_id, l.cpv4, l.publicacion, l.id_externo
    """
    with connect_read() as c:
        return typed_rows(ExpedienteRow, rows_to_dicts(c.execute(sql)))
