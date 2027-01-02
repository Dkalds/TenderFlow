"""Lecturas de un acuerdo marco o un SDA como expediente (ficha de la licitación).

Todo el SQL vive aquí (ADR-022). Qué cuenta como admitido, si la organización
que mira está entre ellos y cuándo un cero es «sin dato» lo decide
``services/marcos.py``.

Un marco es una fila de ``licitaciones`` con ``sistema_contratacion`` (v178) en
``marco`` o ``sda``; sus admitidos son sus adjudicatarios, y sus basados, las
filas cuyo ``marco_ref`` es su ``id_externo``. Todas las lecturas van por índice:
la clave primaria, ``idx_adj_licitacion``, ``idx_lic_marco_ref`` e ``idx_lic_basados_organo``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.renovaciones import dias_restantes_sql
from db.sql_fragments import (
    admite_empresas_sql,
    exclude_duplicados_sql,
    fecha_fin_origen_sql,
    fecha_fin_sql,
)

__all__ = [
    "ENLACES_SQL",
    "FilaAdmitido",
    "FilaBasado",
    "FilaBasadoAdjudicado",
    "FilaExpedienteMarco",
    "FilaNegocio",
    "admitidos",
    "basados",
    "expediente",
    "negocio",
    "ultimos_del_organo",
]


class FilaExpedienteMarco(TypedDict):
    """El expediente, con su sistema de contratación y su fecha de fin efectiva."""

    id_externo: str
    titulo: str
    organo_contratacion: str | None
    fuente: str
    sistema_contratacion: str | None
    #: ``id_externo`` del marco del que cuelga, si la fuente lo publica.
    marco_ref: str | None
    #: ``YYYY-MM-DD``, publicada o calculada con la duración; ``None`` sin dato.
    fecha_fin: str | None
    #: De dónde sale ``fecha_fin``: ``db.sql_fragments.ORIGENES_FECHA_FIN``.
    fecha_fin_origen: str
    dias_restantes: int | None
    #: La duración tal como la publica la fuente (``ANN``, ``MON`` o ``DAY``):
    #: sin inicio ni adjudicación no da una fecha, pero sigue siendo dato.
    duracion_valor: float | None
    duracion_unidad: str | None
    admite_empresas: bool
    #: Sin órgano identificado, lo suyo no se puede contar.
    sin_organo: bool


class FilaAdmitido(TypedDict):
    """Un adjudicatario del marco en uno de sus lotes, tal como lo publicó la fuente."""

    nombre: str
    nif: str | None
    empresa_id: int | None
    #: ``None`` si la adjudicación es del expediente completo.
    lote_numero: str | None


class FilaBasado(TypedDict):
    """Un contrato basado que cita al marco."""

    id_externo: str
    titulo: str
    organo_contratacion: str | None
    estado: str | None
    importe: float | None
    fecha_publicacion: str | None
    #: Basados que citan al marco, no solo los de esta página.
    total: int


class FilaNegocio(TypedDict):
    """Los basados adjudicados de un marco, enlazados con él o solo del mismo órgano."""

    marco_id: str
    enlazado: bool
    contratos: int
    #: ``None`` si ninguno publica por cuánto se adjudicó.
    importe: float | None


class FilaBasadoAdjudicado(TypedDict):
    """Un contrato basado con lo que se adjudicó."""

    id_externo: str
    titulo: str
    importe_adjudicado: float | None
    fecha_adjudicacion: str


#: Un CTE: cada basado con el marco que cita, una sola vez, y cuándo se vio el enlace. Los
#: dos van por su fila canónica: TED y PSCP son quienes publican el enlace, y la fila que
#: enseña el producto suele ser la de PLACSP. Un marco que no está en el producto no sale.
#: Son 93 filas con enlace (2027-01-02), por ``idx_lic_marco_ref``.
ENLACES_SQL = """
enlaces AS (
    SELECT m.id_externo AS marco_id, COALESCE(db.canonical_id, b.id_externo) AS basado_id,
           max(b.primera_extraccion) AS visto
    FROM licitaciones b
    LEFT JOIN licitaciones_duplicados dm
           ON dm.licitacion_id = b.marco_ref AND dm.status = 'confirmed'
    JOIN licitaciones m ON m.id_externo = COALESCE(dm.canonical_id, b.marco_ref)
    LEFT JOIN licitaciones_duplicados db
           ON db.licitacion_id = b.id_externo AND db.status = 'confirmed'
    WHERE b.marco_ref IS NOT NULL
    GROUP BY 1, 2
)
"""

# Los marcos por los que se pregunta (un marcador, sus ids) y los enlaces.
_PEDIDOS_Y_ENLACES = f"""
pedidos AS (
    SELECT l.id_externo, l.organo_id, l.sistema_contratacion,
           COALESCE(d.canonical_id, l.id_externo) AS canonico
    FROM licitaciones l
    LEFT JOIN licitaciones_duplicados d
           ON d.licitacion_id = l.id_externo AND d.status = 'confirmed'
    WHERE l.id_externo = ANY(%s)
),
{ENLACES_SQL}
"""

# Lo anterior, y ``adjudicado``: por marco, basado y lote, lo adjudicado entre dos días (dos
# marcadores más). Sumado como ``adjudicaciones.de_expedientes``: una UTE repite el importe
# entero en cada empresa y cuenta una vez, y un cero es que no se publicó. Un anulado o una
# publicación agregada no son contratos. Del órgano solo es el basado del que nadie dice el
# marco: si la fuente lo cita, es de ese, aunque no esté en la base.
_BASADOS_ADJUDICADOS = f"""{_PEDIDOS_Y_ENLACES},
candidatos AS (
    SELECT p.id_externo AS marco_id, e.basado_id, TRUE AS enlazado
    FROM pedidos p JOIN enlaces e ON e.marco_id = p.canonico
    UNION ALL
    SELECT p.id_externo, l.id_externo, FALSE
    FROM pedidos p
    JOIN licitaciones l ON l.organo_id = p.organo_id
                       AND l.sistema_contratacion = 'basado_' || p.sistema_contratacion
    -- Lo mismo otra vez, con el predicado de idx_lic_basados_organo: sin él se lee la tabla.
    WHERE l.sistema_contratacion IN ('basado_marco', 'basado_sda')
      AND {exclude_duplicados_sql()}
      AND l.marco_ref IS NULL
      AND NOT EXISTS (
          SELECT 1 FROM licitaciones_duplicados d
          JOIN licitaciones c ON c.id_externo = d.licitacion_id
          WHERE d.canonical_id = l.id_externo AND d.status = 'confirmed'
            AND c.marco_ref IS NOT NULL
      )
),
adjudicado AS (
    SELECT c.marco_id, c.enlazado, c.basado_id, a.lote_id,
           sum(DISTINCT NULLIF(a.importe_adjudicado, 0)) AS importe,
           max(a.fecha_adjudicacion) AS fecha
    FROM candidatos c
    JOIN licitaciones l ON l.id_externo = c.basado_id
    JOIN adjudicaciones a ON a.licitacion_id = c.basado_id
    WHERE l.estado IS DISTINCT FROM 'AGR' AND l.estado IS DISTINCT FROM 'ANUL'
      AND a.fecha_adjudicacion >= %s AND a.fecha_adjudicacion < %s
    GROUP BY c.marco_id, c.enlazado, c.basado_id, a.lote_id
)
"""


def expediente(id_externo: str) -> FilaExpedienteMarco | None:
    """El expediente con su vigencia, o ``None`` si no existe.

    La fecha de fin es la de Renovaciones (:func:`db.sql_fragments.fecha_fin_sql`),
    para que la ficha y el listado de Mercado digan el mismo día. Aquella se
    calcula por adjudicación; un marco tiene una por admitido y lote, así que
    aquí cuenta la primera: es la fila que Renovaciones enseña antes.
    """
    fecha_fin = fecha_fin_sql()
    sql = f"""
        SELECT l.id_externo,
               l.titulo,
               l.organo_contratacion,
               l.fuente,
               l.sistema_contratacion,
               l.marco_ref,
               {fecha_fin} AS fecha_fin,
               {fecha_fin_origen_sql()} AS fecha_fin_origen,
               {dias_restantes_sql(fecha_fin)} AS dias_restantes,
               l.duracion_valor,
               l.duracion_unidad,
               {admite_empresas_sql()} AS admite_empresas,
               l.organo_id IS NULL AS sin_organo
        FROM licitaciones l
        LEFT JOIN LATERAL (
            SELECT min(fecha_adjudicacion) AS fecha_adjudicacion
            FROM adjudicaciones WHERE licitacion_id = l.id_externo
        ) a ON TRUE
        WHERE l.id_externo = %s
    """
    with connect_read() as c:
        cur = c.execute(sql, (id_externo,))
        filas = typed_rows(FilaExpedienteMarco, rows_to_dicts(cur))
    return filas[0] if filas else None


def admitidos(id_externo: str) -> list[FilaAdmitido]:
    """Los adjudicatarios del expediente, una fila por adjudicatario y lote."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT a.nombre, a.nif, a.empresa_id, lo.numero AS lote_numero "
            "FROM adjudicaciones a "
            "LEFT JOIN lotes lo ON lo.id = a.lote_id "
            "WHERE a.licitacion_id = %s "
            "ORDER BY a.nombre, lo.numero NULLS FIRST, a.id",
            (id_externo,),
        )
        return typed_rows(FilaAdmitido, rows_to_dicts(cur))


def basados(marco_id: str, *, limite: int) -> list[FilaBasado]:
    """Los contratos basados que citan a ``marco_id``, del más reciente al más antiguo.

    Solo aparecen los que su fuente enlaza con el marco (``marco_ref``): el que
    lo nombra en el título y nada más no está aquí.
    """
    with connect_read() as c:
        cur = c.execute(
            f"WITH {_PEDIDOS_Y_ENLACES} "
            "SELECT l.id_externo, l.titulo, l.organo_contratacion, l.estado, "
            "       NULLIF(l.importe, 0) AS importe, "
            "       l.fecha_publicacion, count(*) OVER () AS total "
            "FROM pedidos p "
            "JOIN enlaces e ON e.marco_id = p.canonico "
            "JOIN licitaciones l ON l.id_externo = e.basado_id "
            "ORDER BY l.fecha_publicacion DESC NULLS LAST, l.id_externo "
            "LIMIT %s",
            ([marco_id], limite),
        )
        return typed_rows(FilaBasado, rows_to_dicts(cur))


def negocio(ids: Sequence[str], *, desde: date, hasta: date) -> list[FilaNegocio]:
    """Los basados que se adjudicaron entre ``desde`` y ``hasta``, por marco y de dónde se sabe.

    Hasta dos filas por marco: los que la fuente enlaza con él y los demás que adjudicó su
    órgano dentro de un sistema del mismo tipo. Un basado está solo en una, y el que cita
    otro marco, en ninguna. Un marco sin filas es «sin dato», no cero.
    """
    with connect_read() as c:
        cur = c.execute(
            f"WITH {_BASADOS_ADJUDICADOS} "
            "SELECT marco_id, enlazado, count(DISTINCT basado_id) AS contratos, "
            "       sum(importe)::float8 AS importe "
            "FROM adjudicado GROUP BY marco_id, enlazado",
            (list(ids), *_dias(desde, hasta)),
        )
        return typed_rows(FilaNegocio, rows_to_dicts(cur))


def ultimos_del_organo(
    marco_id: str, *, desde: date, hasta: date, limite: int
) -> list[FilaBasadoAdjudicado]:
    """Los últimos que cuenta :func:`negocio` como del órgano, sin marco conocido."""
    with connect_read() as c:
        cur = c.execute(
            f"WITH {_BASADOS_ADJUDICADOS} "
            "SELECT l.id_externo, l.titulo, sum(x.importe)::float8 AS importe_adjudicado, "
            "       substr(max(x.fecha), 1, 10) AS fecha_adjudicacion "
            "FROM adjudicado x JOIN licitaciones l ON l.id_externo = x.basado_id "
            "WHERE NOT x.enlazado GROUP BY l.id_externo, l.titulo "
            "ORDER BY fecha_adjudicacion DESC, l.id_externo LIMIT %s",
            ([marco_id], *_dias(desde, hasta), limite),
        )
        return typed_rows(FilaBasadoAdjudicado, rows_to_dicts(cur))


def _dias(desde: date, hasta: date) -> tuple[str, str]:
    """El primer día y el siguiente al último: la fecha puede traer hora."""
    return desde.isoformat(), (hasta + timedelta(days=1)).isoformat()
