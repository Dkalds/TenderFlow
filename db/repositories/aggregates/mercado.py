"""Mercado: un año de licitaciones de tecnología contra el anterior.

Todas las consultas parten del mismo conjunto (:func:`_base`): las licitaciones con
tecnología de las fuentes que Outvey recoge enteras en los dos años. Una que se añadió
por el camino (TED, las plataformas agregadas) crece porque se empezó a recoger, no
porque se licite más; lo suyo sale aparte, en ``mercado_otras_plataformas``.

Cada fila cuenta una vez por ámbito: en :data:`TODO`, en cada una de sus tecnologías y,
si es de los más usados, en su código CPV (``cpv:30200000``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Final, Literal, NamedTuple, TypedDict

from db.database import connect_read
from db.repositories.aggregates.filtros import _AgregadosBase
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    bajas_por_lote_sql,
    cierre_sql,
    en_plazo_sql,
    es_placsp_sql,
    exclude_duplicados_presentacion_sql,
    organo_normalizado_sql,
    params_en_plazo,
    tecnologia_tokens_sql,
)
from shared.dates import inicio_de_dia_de_plazo
from shared.estados import ESTADOS_PRE_LICITACION

#: El ámbito con todas las tecnologías.
TODO: Final = "TODO"
PREFIJO_CPV: Final = "cpv:"
#: Cuántos códigos CPV llevan ámbito propio.
N_CPV: Final = 10
#: Dónde empieza cada tramo de presupuesto, menos el primero.
CORTES_IMPORTE: Final = (15_000, 60_000, 140_000, 500_000, 1_000_000, 5_000_000)

#: Las plataformas de contratación de una comunidad, que no pasan por la del Estado.
#: TED no es de ninguna, y las consultas preliminares no son licitaciones.
_AUTONOMICAS = "('placsp_agregadas', 'euskadi_rss', 'galicia_rss')"


def _comparable_sql(alias: str) -> str:
    """Cierto si la fuente se recoge entera en los dos años que se comparan."""
    # shortcut: lista fija, sumar placsp_agregadas cuando tenga dos años completos (2028).
    return f"({es_placsp_sql(alias)} OR {alias}.fuente = 'pscp')"


def _de_tecnologia_sql(alias: str) -> str:
    # `IS NOT NULL` es lo que deja ir por el índice parcial de tecnología.
    return f"{alias}.tecnologia IS NOT NULL AND btrim({alias}.tecnologia) <> ''"


def _convocada_sql(alias: str) -> str:
    """Una licitación de tecnología: ni un anuncio previo ni una lista de contratos ya hechos."""
    fuera = ", ".join(f"'{estado}'" for estado in ("AGR", *ESTADOS_PRE_LICITACION))
    return f"{_de_tecnologia_sql(alias)} AND COALESCE({alias}.estado, '') NOT IN ({fuera})"


#: El presupuesto sin IVA. Sin él, PSCP deja en `importe` el valor estimado o lo adjudicado.
_PRESUPUESTO_SQL = "CASE WHEN l.importe_base_sin_iva > 0 THEN l.importe_base_sin_iva END"


class VentanaMercado(NamedTuple):
    """Los dos años: ``[desde, mitad)`` y ``[mitad, hasta)``."""

    desde: date
    mitad: date
    hasta: date


class CorteFila(TypedDict):
    """Un ámbito entero, uno de sus meses o una de sus comunidades."""

    codigo: str
    corte: Literal["total", "mes", "ccaa"]
    #: El mes (``AAAA-MM``) o la comunidad; ``None`` en el total y sin comunidad publicada.
    valor: str | None
    anterior: int
    actual: int
    #: Lo que sigue, solo del último año.
    con_importe: int
    organos: int
    p25: float | None
    p50: float | None
    p75: float | None


class TramoFila(TypedDict):
    codigo: str
    #: De 0 a ``len(CORTES_IMPORTE)``.
    tramo: int
    licitaciones: int
    importe: float


class OfertasFila(TypedDict):
    """Contratos adjudicados de los dos años que dicen cuántas ofertas recibieron."""

    codigo: str
    corte: Literal["total", "tramo", "ccaa"]
    #: 1, 2, 3 (tres o cuatro) o 5 (cinco o más); ``None`` si no es un tramo.
    tramo: int | None
    ccaa: str | None
    contratos: int
    una_oferta: int
    con_baja: int
    baja_mediana: float | None


class OrganoMercadoFila(TypedDict):
    codigo: str
    #: ``None`` en los del ámbito entero.
    ccaa: str | None
    organo: str
    licitaciones: int


class OtrasPlataformasFila(TypedDict):
    ccaa: str
    licitaciones: int


class EnPlazoFila(TypedDict):
    #: Sin prefijo también el CPV: son cifras, y el de una tecnología, letras.
    codigo: str
    ccaa: str | None
    licitaciones: int
    #: Las que cierran antes del día que se pide.
    pronto: int


class RecienteFila(TypedDict):
    codigo: str
    id_externo: str
    titulo: str
    fecha_publicacion: str
    importe: float | None
    #: Llegó por una fuente que no cuenta en el total.
    fuera_del_total: bool
    #: Cuántas del ámbito llegaron así.
    fuera: int


def _base(ventana: VentanaMercado) -> tuple[str, list[object]]:
    """Los CTE ``base`` (una fila por licitación) y ``ambito`` (una por ámbito suyo).

    De los duplicados confirmados solo sale el que repite otro que aquí cuenta: miles de
    anuncios de Cataluña son copia de uno de las agregadas, que aquí no cuentan, y sin
    ellos parecería que Cataluña dejó de licitar.
    """
    sql = f"""
WITH base AS MATERIALIZED (
    SELECT l.id_externo, l.titulo, l.fecha_publicacion,
           substr(l.fecha_publicacion, 1, 7) AS mes,
           l.fecha_publicacion >= %s AS actual,
           {_PRESUPUESTO_SQL} AS importe,
           NULLIF(btrim(l.ccaa), '') AS ccaa,
           left(l.cpv, 8) AS cpv,
           {organo_normalizado_sql("l")} AS organo_norm,
           btrim(l.organo_contratacion) AS organo,
           {tecnologia_tokens_sql("l.tecnologia")} AS codigos
    FROM licitaciones l
    WHERE {_convocada_sql("l")} AND {_comparable_sql("l")}
      AND l.fecha_publicacion >= %s AND l.fecha_publicacion < %s
      AND NOT EXISTS (
          SELECT 1 FROM licitaciones_duplicados d
          JOIN licitaciones c ON c.id_externo = d.canonical_id
          WHERE d.licitacion_id = l.id_externo AND d.status = 'confirmed'
            AND {_convocada_sql("c")} AND {_comparable_sql("c")})
), cpv_principales AS (
    SELECT cpv FROM base WHERE actual AND cpv ~ '^[0-9]{{8}}$'
    GROUP BY cpv ORDER BY COUNT(*) DESC, cpv LIMIT {N_CPV}
), ambito AS (
    SELECT b.*, a.codigo FROM base b, unnest(array_append(b.codigos, '{TODO}')) AS a(codigo)
    WHERE a.codigo <> ''
    UNION ALL
    SELECT b.*, '{PREFIJO_CPV}' || b.cpv FROM base b JOIN cpv_principales USING (cpv)
)"""
    return sql, [ventana.mitad.isoformat(), ventana.desde.isoformat(), ventana.hasta.isoformat()]


class MercadoMixin(_AgregadosBase):
    """Las cifras de la pantalla Mercado, por ámbito."""

    def mercado_con_alguna(self, ventana: VentanaMercado, codigos: Sequence[str]) -> int:
        """Cuántas del último año llevan alguna de esas tecnologías, cada una una vez."""
        base, params = _base(ventana)
        sql = f"{base} SELECT COUNT(*) FROM base WHERE actual AND codigos && %s::text[]"
        with connect_read() as c:
            fila = c.execute(sql, [*params, list(codigos)]).fetchone()
        return int(fila[0]) if fila else 0

    def mercado_cortes(self, ventana: VentanaMercado) -> list[CorteFila]:
        """Cuántas y de cuánto, por ámbito entero, por mes y por comunidad."""
        base, params = _base(ventana)
        sql = f"""{base}
SELECT codigo,
       CASE WHEN GROUPING(mes) = 0 THEN 'mes' WHEN GROUPING(ccaa) = 0 THEN 'ccaa'
            ELSE 'total' END AS corte,
       CASE WHEN GROUPING(mes) = 0 THEN mes ELSE ccaa END AS valor,
       COUNT(*) FILTER (WHERE NOT actual) AS anterior,
       COUNT(*) FILTER (WHERE actual) AS actual,
       COUNT(importe) FILTER (WHERE actual) AS con_importe,
       COUNT(DISTINCT organo_norm) FILTER (WHERE actual) AS organos,
       percentile_cont(0.25) WITHIN GROUP (ORDER BY importe) FILTER (WHERE actual) AS p25,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY importe) FILTER (WHERE actual) AS p50,
       percentile_cont(0.75) WITHIN GROUP (ORDER BY importe) FILTER (WHERE actual) AS p75
FROM ambito
GROUP BY GROUPING SETS ((codigo), (codigo, mes), (codigo, ccaa))
ORDER BY 1, 2, 3"""
        with connect_read() as c:
            return typed_rows(CorteFila, rows_to_dicts(c.execute(sql, params)))

    def mercado_tramos(self, ventana: VentanaMercado) -> list[TramoFila]:
        """El último año repartido por presupuesto."""
        base, params = _base(ventana)
        sql = f"""{base}
SELECT codigo, width_bucket(importe, %s::float8[]) AS tramo,
       COUNT(*) AS licitaciones, SUM(importe) AS importe
FROM ambito WHERE actual AND importe IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2"""
        with connect_read() as c:
            filas = c.execute(sql, [*params, list(CORTES_IMPORTE)])
            return typed_rows(TramoFila, rows_to_dicts(filas))

    def mercado_ofertas(self, ventana: VentanaMercado) -> list[OfertasFila]:
        """Cuántas ofertas recibe un contrato y cuánto baja su precio.

        Un contrato es la licitación entera, con el lote que más ofertas tuvo y la suma
        de los lotes que se pueden medir. La baja solo entra si no hay duda de contra qué
        se mide (``bajas_por_lote_sql``).
        """
        base, params = _base(ventana)
        de_la_base = (
            "(SELECT t.* FROM licitaciones t "
            "WHERE t.id_externo IN (SELECT b.id_externo FROM base b))"
        )
        sql = f"""{base}, ofertas AS (
    SELECT a.licitacion_id, MAX(a.n_ofertas_recibidas) AS n
    FROM adjudicaciones a JOIN base b ON b.id_externo = a.licitacion_id
    WHERE a.n_ofertas_recibidas > 0 GROUP BY 1
), bajas AS (
    SELECT v.licitacion_id, (1 - SUM(v.adjudicado) / SUM(v.base)) * 100 AS baja
    FROM ({bajas_por_lote_sql(de_la_base)}) v WHERE v.duda IS NULL GROUP BY 1
), contratos AS (
    SELECT m.codigo, m.ccaa, o.n, b.baja,
           CASE WHEN o.n >= 5 THEN 5 WHEN o.n >= 3 THEN 3 ELSE o.n END AS tramo
    FROM ambito m JOIN ofertas o ON o.licitacion_id = m.id_externo
    LEFT JOIN bajas b ON b.licitacion_id = m.id_externo
)
SELECT codigo,
       CASE WHEN GROUPING(tramo) = 0 THEN 'tramo' WHEN GROUPING(ccaa) = 0 THEN 'ccaa'
            ELSE 'total' END AS corte,
       tramo, ccaa, COUNT(*) AS contratos,
       COUNT(*) FILTER (WHERE n = 1) AS una_oferta,
       COUNT(baja) AS con_baja,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY baja) AS baja_mediana
FROM contratos
GROUP BY GROUPING SETS ((codigo), (codigo, tramo), (codigo, ccaa))
ORDER BY 1, 2, 3, 4"""
        with connect_read() as c:
            return typed_rows(OfertasFila, rows_to_dicts(c.execute(sql, params)))

    def mercado_organos(self, ventana: VentanaMercado, *, limite: int) -> list[OrganoMercadoFila]:
        """Quién compra más en cada ámbito y, con toda la tecnología, en cada comunidad.

        Un órgano es su nombre plegado, como en la lista de Órganos; se enseña la grafía
        más usada.
        """
        base, params = _base(ventana)
        sql = f"""{base}, por_organo AS (
    SELECT codigo, NULL::text AS ccaa, organo_norm,
           mode() WITHIN GROUP (ORDER BY organo) AS organo, COUNT(*) AS licitaciones
    FROM ambito WHERE actual AND organo_norm IS NOT NULL GROUP BY 1, 3
    UNION ALL
    SELECT '{TODO}', ccaa, organo_norm, mode() WITHIN GROUP (ORDER BY organo), COUNT(*)
    FROM base WHERE actual AND organo_norm IS NOT NULL AND ccaa IS NOT NULL GROUP BY 2, 3
), en_orden AS (
    SELECT p.*, row_number() OVER (
               PARTITION BY codigo, ccaa ORDER BY licitaciones DESC, organo_norm) AS puesto
    FROM por_organo p
)
SELECT codigo, ccaa, organo, licitaciones FROM en_orden
WHERE puesto <= CASE WHEN ccaa IS NULL THEN %s ELSE 1 END
ORDER BY codigo, ccaa NULLS FIRST, puesto"""
        with connect_read() as c:
            filas = c.execute(sql, [*params, limite])
            return typed_rows(OrganoMercadoFila, rows_to_dicts(filas))

    @staticmethod
    def _otras(ventana: VentanaMercado) -> tuple[str, list[object]]:
        """El CTE ``otras``: las del último año que solo trae una fuente no comparable."""
        sql = f"""otras AS (
    SELECT l.id_externo, l.titulo, l.fecha_publicacion, l.fuente,
           NULLIF(btrim(l.ccaa), '') AS ccaa,
           {_PRESUPUESTO_SQL} AS importe,
           {tecnologia_tokens_sql("l.tecnologia")} AS codigos
    FROM licitaciones l
    WHERE {_convocada_sql("l")} AND NOT {_comparable_sql("l")}
      AND l.fuente <> 'placsp_consultas'
      AND l.fecha_publicacion >= %s AND l.fecha_publicacion < %s
      AND NOT EXISTS (
          SELECT 1 FROM licitaciones_duplicados d
          WHERE d.licitacion_id = l.id_externo AND d.status = 'confirmed')
      AND NOT EXISTS (
          SELECT 1 FROM licitaciones_duplicados d
          JOIN licitaciones c ON c.id_externo = d.licitacion_id
          WHERE d.canonical_id = l.id_externo AND d.status = 'confirmed'
            AND {_convocada_sql("c")} AND {_comparable_sql("c")})
)"""
        return sql, [ventana.mitad.isoformat(), ventana.hasta.isoformat()]

    def mercado_otras_plataformas(self, ventana: VentanaMercado) -> list[OtrasPlataformasFila]:
        """Por comunidad, lo del último año que solo está en su propia plataforma."""
        otras, params = self._otras(ventana)
        sql = (
            f"WITH {otras} SELECT ccaa, COUNT(*) AS licitaciones FROM otras "
            f"WHERE ccaa IS NOT NULL AND fuente IN {_AUTONOMICAS} GROUP BY 1 ORDER BY 1"
        )
        with connect_read() as c:
            return typed_rows(OtrasPlataformasFila, rows_to_dicts(c.execute(sql, params)))

    def mercado_en_plazo(self, hoy: date, *, pronto: date) -> list[EnPlazoFila]:
        """Las de tecnología que enseña ``list_en_plazo``, de cualquier fuente, por ámbito.

        ``pronto``, las que según esa lista cierran antes de ese día.
        """
        sql = f"""
SELECT a.codigo, NULLIF(btrim(l.ccaa), '') AS ccaa, COUNT(*) AS licitaciones,
       COUNT(*) FILTER (WHERE {cierre_sql()} < %s) AS pronto
FROM licitaciones l,
     unnest({tecnologia_tokens_sql("l.tecnologia")} || ARRAY['{TODO}', left(l.cpv, 8)])
         AS a(codigo)
WHERE {_de_tecnologia_sql("l")} AND {en_plazo_sql()}
  AND {exclude_duplicados_presentacion_sql()} AND a.codigo <> ''
GROUP BY 1, 2"""
        dia = hoy.isoformat()
        antes_de = inicio_de_dia_de_plazo(pronto.isoformat())
        with connect_read() as c:
            filas = c.execute(sql, [dia, dia, antes_de, *params_en_plazo(dia)])
            return typed_rows(EnPlazoFila, rows_to_dicts(filas))

    def mercado_recientes(
        self, ventana: VentanaMercado, codigos: Sequence[str], *, limite: int
    ) -> list[RecienteFila]:
        """Las últimas del año de cada tecnología de ``codigos``, también las de otras fuentes."""
        base, params = _base(ventana)
        otras, params_otras = self._otras(ventana)
        sql = f"""{base}, {otras}, candidatas AS (
    SELECT b.codigo, b.id_externo, b.titulo, b.fecha_publicacion, b.importe,
           FALSE AS fuera_del_total
    FROM ambito b WHERE b.actual AND b.codigo = ANY(%s)
    UNION ALL
    SELECT a.codigo, o.id_externo, o.titulo, o.fecha_publicacion, o.importe, TRUE
    FROM otras o, unnest(o.codigos) AS a(codigo) WHERE a.codigo = ANY(%s)
), en_orden AS (
    SELECT c.*, COUNT(*) FILTER (WHERE fuera_del_total) OVER (PARTITION BY codigo) AS fuera,
           row_number() OVER (
               PARTITION BY codigo ORDER BY fecha_publicacion DESC, id_externo) AS puesto
    FROM candidatas c
)
SELECT codigo, id_externo, titulo, fecha_publicacion, importe, fuera_del_total, fuera
FROM en_orden WHERE puesto <= %s ORDER BY codigo, puesto"""
        valores = [*params, *params_otras, list(codigos), list(codigos), limite]
        with connect_read() as c:
            return typed_rows(RecienteFila, rows_to_dicts(c.execute(sql, valores)))
