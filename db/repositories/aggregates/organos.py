"""Órganos de contratación: totales, ranking y treemap."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from db.database import connect_read
from db.repositories.aggregates.filtros import (
    LicitacionesFilters,
    _build_where,
    build_licitaciones_where,
)
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.renovaciones import rango_vencimiento_sql
from db.sql_fragments import (
    abierta_hoy_sql,
    clave_organo_sql,
    dia_plazo_sql,
    dias_hasta_adjudicar_sql,
    escape_like,
    exclude_duplicados_sql,
    exclude_ted_pendiente_sql,
    fecha_fin_sql,
    fold_expr,
    nombre_organo_agregado_sql,
    organo_normalizado_sql,
    universo_organos_sql,
)


class OrganoRankingFila(TypedDict):
    organo_contratacion: str
    count: int
    importe: float
    ccaa_mode: str | None
    organo_id: int | None
    dir3: str | None
    url_perfil: str | None


class TreemapFila(TypedDict):
    organo: str
    tipo_contrato: str
    importe: float


class OrganoListaFila(TypedDict):
    """Un órgano de la lista completa, en la forma del DTO ``OrganoFila``."""

    organo: str
    organo_norm: str
    ccaa: str | None
    licitaciones: int
    importe: float | None
    abiertas: int
    vencen: int
    ultima_publicacion: str | None


class OrganoContratacionFila(TypedDict):
    organo_norm: str
    adjudicadas_pct: float
    #: ``None`` sin ninguna adjudicación con las dos fechas.
    dias_adjudicar: float | None


class PlazoOrganoFila(TypedDict):
    """Una licitación abierta, en la forma del DTO ``PlazoOrgano``."""

    licitacion_id: str
    titulo: str
    organo: str
    importe: float | None
    fecha: str


#: Las licitaciones que cuentan en las cifras de un órgano, sin duplicados.
_CUENTA_PARA_ORGANOS = f"{universo_organos_sql('l')} AND {exclude_duplicados_sql()}"


class OrganosMixin:
    """Órganos de contratación: totales, ranking, treemap y lista completa."""

    # ── Organos ──────────────────────────────────────────────────────────
    #
    # Las tres consultas agregan por hash y nunca ordenan la tabla. Sin filtros
    # recorren las ~713k filas, y en el Supabase Micro de producción
    # (``work_mem`` de 3,5 MB) un ``COUNT(DISTINCT ...)`` o un ``mode() WITHIN
    # GROUP`` ordenaban todas esas filas en disco antes de agregar. Peor era el
    # treemap: buscaba los 30 órganos mayores y luego leía sus filas una a una
    # por ``idx_organo``, cientos de miles de lecturas sueltas, y era la
    # sentencia que moría por ``statement_timeout`` (logs de Render del
    # 2026-09-25). Agrupar primero deja unos miles de grupos en memoria, y lo
    # que se ordena después es ese resultado, no la tabla: el treemap reescrito
    # tarda 4,7 s sin filtros donde el anterior pasaba de 30.

    def _organos_where(
        self, filters: LicitacionesFilters, q: str | None
    ) -> tuple[str, list[object]]:
        """WHERE común de /organos: filtros estándar + búsqueda plegada en el nombre.

        ``q`` llega YA plegado por el servicio (``fold_text``); aquí solo se
        pliega la columna. Búsqueda separada del ``q`` genérico de
        ``_build_where`` porque este busca solo en el nombre del órgano y sin
        tildes/mayúsculas.
        """
        where, params = _build_where(filters)
        if q:
            where += f" AND {fold_expr('organo_contratacion')} LIKE %s ESCAPE '\\'"
            params.append(f"%{escape_like(q)}%")
        return where, params

    def organos_totales(
        self, filters: LicitacionesFilters, *, q_folded: str | None
    ) -> tuple[int, int, float]:
        """(filas totales, órganos únicos, importe total) del dataset filtrado."""
        where, params = self._organos_where(filters, q_folded)
        # C1.2 — el conteo de órganos únicos usa la MISMA clave que el ranking.
        # Si contara por texto crudo mientras el ranking agrupa por `organo_id`,
        # los porcentajes del ranking se calcularían contra otro denominador y
        # no sumarían 100.
        #
        # Un grupo por clave en vez de `COUNT(DISTINCT clave)`: el mismo
        # resultado sin ordenar la tabla. Las filas sin órgano forman el grupo de
        # clave NULL, que suma filas e importe y `COUNT(clave)` no cuenta como
        # órgano, igual que hacía el `DISTINCT`.
        clave = clave_organo_sql("f")
        sql = (
            "SELECT COALESCE(SUM(g.n), 0), COUNT(g.clave), COALESCE(SUM(g.importe), 0) "
            f"FROM (SELECT {clave} AS clave, COUNT(*) AS n, SUM(f.importe) AS importe "
            f"      FROM (SELECT * FROM licitaciones WHERE {where}) f "
            "      GROUP BY 1) g"
        )
        with connect_read() as c:
            row = c.execute(sql, params).fetchone()
        if row is None:
            return 0, 0, 0.0
        return int(row[0] or 0), int(row[1] or 0), float(row[2] or 0.0)

    def organos_ranking(
        self, filters: LicitacionesFilters, *, q_folded: str | None, limit: int
    ) -> list[OrganoRankingFila]:
        """Ranking (count DESC) con la CCAA modal por órgano.

        La CCAA modal replica el ``mode().iloc[0]`` de pandas: la más frecuente,
        empates a la primera por orden alfabético, NULLs fuera. Es lo que hacía
        ``mode() WITHIN GROUP (ORDER BY ccaa)``, que Postgres solo sabe calcular
        ordenando las filas de cada grupo; aquí sale del ``DISTINCT ON`` de
        ``moda``, que ordena el agregado por órgano y CCAA —unos miles de filas—
        y no la tabla.
        """
        where, params = self._organos_where(filters, q_folded)
        # C1.2 — lectura dual: se agrupa por `organo_id` cuando el maestro lo
        # resolvió y por nombre plegado cuando no. Antes se agrupaba por el
        # texto crudo, así que «Ayuntamiento de Madrid» y «AYUNTAMIENTO DE
        # MADRID» eran dos órganos con dos historiales.
        #
        # El `WHERE` va en una subconsulta y no en el `JOIN` porque
        # `_build_where` emite predicados **sin alias**, y `organos` también
        # tiene una columna `ccaa`: unirlas al mismo nivel haría ambiguo cada
        # filtro por comunidad. La subconsulta conserva el contrato del builder
        # sin tocarlo.
        #
        # Se agrupa solo por `clave`, como `organos_totales` y las demás vistas
        # por órgano: agrupar también por el nombre partía un grupo `txt:` en
        # una fila por grafía («Otro Órgano» y «OTRO ÓRGANO»), y el ranking
        # tenía más filas que órganos contaba el total de la misma respuesta.
        # `clave` nunca es NULL en `por_ccaa` (hay órgano), así que el `JOIN`
        # con `moda` por igualdad no pierde grupos.
        clave = clave_organo_sql("f")
        nombre = nombre_organo_agregado_sql("f", "o")
        sql = (
            "WITH por_ccaa AS ("
            f"  SELECT {clave} AS clave, {nombre} AS nombre, f.ccaa, "
            "         COUNT(*) AS n, SUM(f.importe) AS importe, "
            "         MAX(o.organo_id) AS organo_id, MAX(o.dir3) AS dir3, "
            "         MAX(o.url_perfil) AS url_perfil "
            f"  FROM (SELECT * FROM licitaciones WHERE {where}) f "
            "  LEFT JOIN organos o ON o.organo_id = f.organo_id "
            "  WHERE f.organo_contratacion IS NOT NULL "
            "  GROUP BY 1, 3"
            "), moda AS ("
            "  SELECT DISTINCT ON (clave) clave, ccaa "
            "  FROM por_ccaa WHERE ccaa IS NOT NULL "
            "  ORDER BY clave, n DESC, ccaa"
            ") "
            'SELECT MAX(p.nombre COLLATE "C") AS organo_contratacion, '
            "       SUM(p.n)::bigint AS count, "
            "       COALESCE(SUM(p.importe), 0) AS importe, m.ccaa AS ccaa_mode, "
            "       MAX(p.organo_id) AS organo_id, MAX(p.dir3) AS dir3, "
            "       MAX(p.url_perfil) AS url_perfil "
            "FROM por_ccaa p "
            "LEFT JOIN moda m ON m.clave = p.clave "
            "GROUP BY p.clave, m.ccaa "
            "ORDER BY count DESC, organo_contratacion, p.clave LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(OrganoRankingFila, rows_to_dicts(c.execute(sql, [*params, limit])))

    def organos_treemap(
        self, filters: LicitacionesFilters, *, q_folded: str | None, top_organos: int
    ) -> list[TreemapFila]:
        """(organo, tipo_contrato, importe) para los top-N órganos por count.

        Un solo recorrido: ``por_tipo`` agrega por órgano y tipo, y de ese
        agregado salen tanto los órganos mayores (la suma de sus grupos es su
        número de filas) como su desglose. El importe de un grupo con tipo es el
        que sumaba el filtro ``importe IS NOT NULL`` de antes —``SUM`` ya ignora
        los NULL— y ``importe > 0`` hace de ``HAVING``. El nombre desempata a los
        órganos con el mismo número de filas, que antes quedaban a merced del
        plan.
        """
        where, params = self._organos_where(filters, q_folded)
        # C1.2 — la misma clave que el ranking, y el nombre del maestro. El
        # nombre se elige en `top_org` y no en `por_tipo`: en un grupo `txt:`
        # cada tipo podría quedarse con una grafía distinta del mismo órgano.
        clave = clave_organo_sql("f")
        nombre = nombre_organo_agregado_sql("f", "o")
        sql = (
            "WITH por_tipo AS ("
            f"  SELECT {clave} AS clave, {nombre} AS nombre, f.tipo_contrato, "
            "         COUNT(*) AS n, SUM(f.importe) AS importe "
            f"  FROM (SELECT * FROM licitaciones "
            f"        WHERE {where} AND organo_contratacion IS NOT NULL) f "
            "  LEFT JOIN organos o ON o.organo_id = f.organo_id "
            "  GROUP BY 1, f.tipo_contrato"
            "), top_org AS ("
            '  SELECT clave, MAX(nombre COLLATE "C") AS nombre FROM por_tipo '
            "  GROUP BY clave "
            "  ORDER BY SUM(n) DESC, 2, clave LIMIT %s"
            ") "
            "SELECT t.nombre AS organo, p.tipo_contrato, p.importe "
            "FROM por_tipo p JOIN top_org t ON t.clave = p.clave "
            "WHERE p.tipo_contrato IS NOT NULL AND p.importe > 0"
        )
        with connect_read() as c:
            return typed_rows(TreemapFila, rows_to_dicts(c.execute(sql, [*params, top_organos])))

    def organos_lista(
        self,
        filters: LicitacionesFilters,
        *,
        meses_vencimiento: int,
        organo_norms: Sequence[str] | None = None,
    ) -> list[OrganoListaFila]:
        """Los órganos del ámbito con sus cifras, sin orden; con ``organo_norms``, solo esos.

        Un órgano es su nombre plegado, como en Cuentas y en los avisos, y no la
        clave del ranking: si no, la lista diría un número y el seguimiento otro.
        El nombre y la comunidad que se enseñan son los más usados; a igualdad de
        grafías gana la que no va entera en mayúsculas.
        """
        where, params = build_licitaciones_where(filters, alias="l")
        organo = organo_normalizado_sql("l")
        ambito = f"{_CUENTA_PARA_ORGANOS} AND {organo} IS NOT NULL AND {where}"
        if organo_norms is not None:
            ambito += f" AND {organo} = ANY(%s)"
            params = [*params, list(organo_norms)]
        sql = (
            "WITH por_nombre AS ("
            f"  SELECT {organo} AS organo_norm, btrim(l.organo_contratacion) AS nombre, l.ccaa, "
            "         COUNT(*) AS n, SUM(l.importe) AS importe, "
            f"        COUNT(*) FILTER (WHERE {abierta_hoy_sql('l')}) AS abiertas, "
            "         MAX(substr(l.fecha_publicacion, 1, 10)) AS ultima "
            f"  FROM licitaciones l WHERE {ambito} GROUP BY 1, 2, 3"
            "), grafia AS ("
            "  SELECT DISTINCT ON (organo_norm) organo_norm, nombre FROM por_nombre "
            "  GROUP BY organo_norm, nombre "
            '  ORDER BY organo_norm, SUM(n) DESC, nombre COLLATE "C" DESC'
            "), moda AS ("
            "  SELECT DISTINCT ON (organo_norm) organo_norm, ccaa FROM por_nombre "
            "  WHERE ccaa IS NOT NULL GROUP BY organo_norm, ccaa "
            "  ORDER BY organo_norm, SUM(n) DESC, ccaa"
            "), vencen AS ("
            f"  SELECT {organo} AS organo_norm, COUNT(DISTINCT a.licitacion_id) AS vencen "
            "  FROM licitaciones l JOIN adjudicaciones a ON a.licitacion_id = l.id_externo "
            f"  WHERE {ambito} AND {exclude_ted_pendiente_sql()} "
            f"    AND {fecha_fin_sql()} {rango_vencimiento_sql()} GROUP BY 1"
            ") "
            "SELECT g.nombre AS organo, p.organo_norm, m.ccaa, "
            "       SUM(p.n)::bigint AS licitaciones, SUM(p.importe) AS importe, "
            "       SUM(p.abiertas)::bigint AS abiertas, COALESCE(v.vencen, 0) AS vencen, "
            "       MAX(p.ultima) AS ultima_publicacion "
            "FROM por_nombre p "
            "JOIN grafia g USING (organo_norm) "
            "LEFT JOIN moda m USING (organo_norm) "
            "LEFT JOIN vencen v USING (organo_norm) "
            "GROUP BY p.organo_norm, g.nombre, m.ccaa, v.vencen"
        )
        with connect_read() as c:
            filas = c.execute(sql, [*params, *params, meses_vencimiento])
            return typed_rows(OrganoListaFila, rows_to_dicts(filas))

    def nombre_de_organo(self, organo_norm: str) -> str | None:
        """Cómo se escribe un órgano, aunque nada de lo suyo cuente en las cifras."""
        sql = (
            "SELECT btrim(l.organo_contratacion) AS nombre FROM licitaciones l "
            f"WHERE {organo_normalizado_sql('l')} = %s "
            'GROUP BY 1 ORDER BY COUNT(*) DESC, btrim(l.organo_contratacion) COLLATE "C" DESC '
            "LIMIT 1"
        )
        with connect_read() as c:
            fila = c.execute(sql, [organo_norm]).fetchone()
        return str(fila[0]) if fila else None

    def organos_contratacion(self, organo_norms: Sequence[str]) -> list[OrganoContratacionFila]:
        """Qué parte de sus licitaciones tiene adjudicatario y cuánto tarda en adjudicar.

        «Adjudicada» es la que tiene alguna adjudicación, no la de estado ``ADJ``: la
        mayoría acaba en ``RES`` (resuelta), y de esas unas pocas quedaron desiertas.
        Los días son la mediana de :meth:`~db.repositories.adjudicaciones.
        AdjudicacionRepository.lead_time_mediano_por_organo`: una observación por
        adjudicación y solo las positivas.
        """
        organo = organo_normalizado_sql("l")
        sql = (
            "SELECT organo_norm, "
            "       100.0 * COUNT(DISTINCT id_externo) FILTER (WHERE adjudicada) "
            "         / COUNT(DISTINCT id_externo) AS adjudicadas_pct, "
            "       percentile_cont(0.5) WITHIN GROUP (ORDER BY dias) "
            "         FILTER (WHERE dias > 0) AS dias_adjudicar "
            "FROM ("
            f"  SELECT {organo} AS organo_norm, l.id_externo, a.id IS NOT NULL AS adjudicada, "
            f"         {dias_hasta_adjudicar_sql()} AS dias "
            "  FROM licitaciones l LEFT JOIN adjudicaciones a ON a.licitacion_id = l.id_externo "
            f"  WHERE {_CUENTA_PARA_ORGANOS} AND {organo} = ANY(%s)"
            ") d GROUP BY organo_norm"
        )
        with connect_read() as c:
            filas = c.execute(sql, [list(organo_norms)])
            return typed_rows(OrganoContratacionFila, rows_to_dicts(filas))

    def organos_plazos(self, organo_norms: Sequence[str], *, meses: int) -> list[PlazoOrganoFila]:
        """Sus licitaciones abiertas cuyo plazo cierra en los próximos ``meses``, por fecha."""
        sql = (
            "SELECT l.id_externo AS licitacion_id, l.titulo, l.organo_contratacion AS organo, "
            f"       l.importe, {dia_plazo_sql('l.fecha_limite')} AS fecha "
            "FROM licitaciones l "
            f"WHERE {_CUENTA_PARA_ORGANOS} AND {organo_normalizado_sql('l')} = ANY(%s) "
            f"  AND {abierta_hoy_sql('l')} "
            f"  AND {dia_plazo_sql('l.fecha_limite')} {rango_vencimiento_sql()} "
            "ORDER BY fecha, l.id_externo"
        )
        with connect_read() as c:
            filas = c.execute(sql, [list(organo_norms), meses])
            return typed_rows(PlazoOrganoFila, rows_to_dicts(filas))
