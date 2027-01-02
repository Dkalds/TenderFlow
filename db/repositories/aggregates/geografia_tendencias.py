"""Geografía, tendencias (incluidas las de CPV) y calendario de vencimientos."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TypedDict

from db.database import connect_read
from db.repositories.aggregates.filtros import (
    LicitacionesFilters,
    _build_where,
)
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    ORIGEN_DE_FUENTE_SQL,
    cierre_sql,
    dia_plazo_sql,
    iso_guard,
    universo_producto_sql,
)
from shared.dates import inicio_de_dia_de_plazo
from shared.estados import abierta_sql


class CcaaImporteFila(TypedDict):
    ccaa: str
    count: int
    importe: float
    importe_medio: float | None


class ProvinciaImporteFila(TypedDict):
    provincia: str
    count: int
    importe: float


class DiaImporteFila(TypedDict):
    #: ``YYYY-MM-DD``.
    dia: str
    count: int
    importe: float


class MesEstadoFila(TypedDict):
    mes: str
    estado: str
    value: int


class CpvMesFila(TypedDict):
    """Un mes de un CPV del top, con los totales de ese CPV y los del filtro entero."""

    cpv: str
    mes: str
    count: int
    importe: float
    cpv_importe: float
    cpv_count: int
    n_cpv: int
    mes_min: str
    mes_max: str


class VentanasInteranuales(TypedDict):
    cnt_cur: float
    cnt_prev: float
    imp_cur: float
    imp_prev: float
    #: Las fuentes comparadas con alguna fila en el ámbito, sin los lotes mensuales.
    fuentes: list[str]


#: Una fuente se compara consigo misma si entre un año y otro no llega a doblarse
#: ni a quedarse en la mitad. En producción, el 2026-12-25, PLACSP y PSCP van por
#: 1,1; las plataformas agregadas, por 14; TED no tenía año anterior.
#: shortcut: una fuente que se doble de verdad queda fuera, afinar si ocurre.
_PROPORCION_COMPARABLE = 2

#: Y si se recogía los dos años enteros: los 90 primeros días del anterior y los
#: 90 últimos del actual traen cada uno al menos 1/8 de su año, la mitad de lo
#: que toca a ritmo constante. Sin esto, una que arrancó hace año y medio daría
#: un +70 % que es solo recogida. PLACSP y PSCP van del 19 % al 28 %.
#: shortcut: la que arranque dentro de esos 90 días aún puede inflar hasta ~16 %.
_PARTE_MINIMA_EN_LOS_EXTREMOS = 8


class GeografiaTendenciasMixin:
    """Geografía, tendencias (incluidas las de CPV) y calendario de vencimientos."""

    # ── Geography ────────────────────────────────────────────────────────

    def geography_by_ccaa(self, filters: LicitacionesFilters) -> list[CcaaImporteFila]:
        """(ccaa, count, importe, importe_medio) ordenado por count DESC; ccaa NULL excluida.

        ``importe_medio`` es ``AVG(importe)``: solo cuenta las filas con importe.
        Dividir ``importe`` entre ``count`` bajaba la media de la comunidad que
        más expedientes publica sin importe.
        """
        where, params = _build_where(filters)
        sql = (
            "SELECT ccaa, COUNT(*) AS count, COALESCE(SUM(importe), 0) AS importe, "
            "AVG(importe) AS importe_medio "
            "FROM licitaciones "
            "WHERE " + where + " AND ccaa IS NOT NULL "
            "GROUP BY ccaa ORDER BY count DESC, ccaa"
        )
        with connect_read() as c:
            return typed_rows(CcaaImporteFila, rows_to_dicts(c.execute(sql, params)))

    def geography_by_provincia(self, filters: LicitacionesFilters) -> list[ProvinciaImporteFila]:
        """(provincia, count, importe) sobre TODO el dataset filtrado."""
        where, params = _build_where(filters)
        sql = (
            "SELECT provincia, COUNT(*) AS count, COALESCE(SUM(importe), 0) AS importe "
            "FROM licitaciones "
            "WHERE " + where + " AND provincia IS NOT NULL AND trim(provincia) != '' "
            "GROUP BY provincia ORDER BY count DESC, provincia"
        )
        with connect_read() as c:
            return typed_rows(ProvinciaImporteFila, rows_to_dicts(c.execute(sql, params)))

    # ── Trends ───────────────────────────────────────────────────────────

    def trends_daily(self, filters: LicitacionesFilters) -> list[DiaImporteFila]:
        """(dia YYYY-MM-DD, count, importe) — base para series month/week/day.

        El roll-up a semana/mes se hace en Python sobre este resultado ya
        agregado (cientos de filas, post-agregación permitida por ADR-023):
        evita duplicar en SQL el formato de etiqueta semanal de pandas
        (``%Y-W%V`` sobre el lunes de la semana).
        """
        where, params = _build_where(filters)
        guard = iso_guard("fecha_publicacion")
        sql = (
            "SELECT substr(fecha_publicacion, 1, 10) AS dia, "
            "       COUNT(*) AS count, COALESCE(SUM(importe), 0) AS importe "
            "FROM licitaciones "
            f"WHERE {where} AND {guard} "
            "GROUP BY dia ORDER BY dia"
        )
        with connect_read() as c:
            return typed_rows(DiaImporteFila, rows_to_dicts(c.execute(sql, params)))

    def trends_heatmap(self, filters: LicitacionesFilters) -> list[MesEstadoFila]:
        """(mes YYYY-MM, estado, value) para el heatmap mes x estado."""
        where, params = _build_where(filters)
        guard = iso_guard("fecha_publicacion")
        sql = (
            "SELECT substr(fecha_publicacion, 1, 7) AS mes, estado, COUNT(*) AS value "
            "FROM licitaciones "
            f"WHERE {where} AND {guard} AND estado IS NOT NULL "
            "GROUP BY mes, estado ORDER BY mes, estado"
        )
        with connect_read() as c:
            return typed_rows(MesEstadoFila, rows_to_dicts(c.execute(sql, params)))

    def trends_yoy(
        self,
        filters: LicitacionesFilters,
        *,
        hoy: datetime,
    ) -> VentanasInteranuales:
        """Conteos e importes de las ventanas [hoy-365d, ∞) y [hoy-730d, hoy-365d).

        Solo entran las fuentes que se recogían los dos años enteros, con un
        volumen del mismo orden. Una que se añadió por el camino (TED, las
        plataformas agregadas) crece porque se empezó a recoger, no porque se
        licite más. No basta con que tenga alguna fila en el año anterior: las
        agregadas traen anuncios viejos sueltos. Se decide sobre el corpus
        entero y no sobre lo filtrado, donde un puñado de filas haría saltar la
        proporción; ``fuentes`` sí trae solo las que aportan algo al ámbito.

        Los lotes mensuales cuentan con su fuente (:data:`ORIGEN_DE_FUENTE_SQL`).
        """
        where, params = _build_where(filters)
        col = "fecha_publicacion"
        guard = iso_guard(col)
        hace_365d = (hoy - timedelta(days=365)).isoformat()
        hace_730d = (hoy - timedelta(days=730)).isoformat()
        sql = (
            "WITH por_fuente AS ("
            "  SELECT fuente, "
            f"    {ORIGEN_DE_FUENTE_SQL} AS origen, "
            f"    COUNT(*) FILTER (WHERE {col} >= %s) AS n_cur, "
            f"    COUNT(*) FILTER (WHERE {col} < %s) AS n_prev, "
            f"    COUNT(*) FILTER (WHERE {col} < %s) AS n_primeros, "
            f"    COUNT(*) FILTER (WHERE {col} >= %s) AS n_ultimos "
            f"  FROM licitaciones WHERE {guard} AND {col} >= %s GROUP BY fuente"
            "), comparables AS ("
            "  SELECT origen, array_agg(fuente) AS claves FROM por_fuente GROUP BY origen "
            "  HAVING SUM(n_prev) > 0 "
            "    AND SUM(n_cur) BETWEEN SUM(n_prev) / %s AND SUM(n_prev) * %s "
            "    AND SUM(n_primeros) * %s >= SUM(n_prev) "
            "    AND SUM(n_ultimos) * %s >= SUM(n_cur)"
            ") SELECT origen, "
            f"  COUNT(*) FILTER (WHERE {col} >= %s), "
            f"  COUNT(*) FILTER (WHERE {col} < %s), "
            f"  COALESCE(SUM(importe) FILTER (WHERE {col} >= %s), 0), "
            f"  COALESCE(SUM(importe) FILTER (WHERE {col} < %s), 0) "
            "FROM licitaciones "
            "JOIN (SELECT origen, unnest(claves) AS clave FROM comparables) c ON c.clave = fuente "
            f"WHERE {where} AND {guard} AND {col} >= %s "
            "GROUP BY origen ORDER BY origen"
        )
        run_params = [
            hace_365d,
            hace_365d,
            (hoy - timedelta(days=640)).isoformat(),
            (hoy - timedelta(days=90)).isoformat(),
            hace_730d,
            _PROPORCION_COMPARABLE,
            _PROPORCION_COMPARABLE,
            _PARTE_MINIMA_EN_LOS_EXTREMOS,
            _PARTE_MINIMA_EN_LOS_EXTREMOS,
            hace_365d,
            hace_365d,
            hace_365d,
            hace_365d,
            *params,
            hace_730d,
        ]
        with connect_read() as c:
            filas = c.execute(sql, run_params).fetchall()
        return {
            "cnt_cur": float(sum(f[1] for f in filas)),
            "cnt_prev": float(sum(f[2] for f in filas)),
            "imp_cur": float(sum(f[3] for f in filas)),
            "imp_prev": float(sum(f[4] for f in filas)),
            "fuentes": [str(f[0]) for f in filas],
        }

    # Bins del histograma de importe (mismos cortes que pd.cut right=False del
    # servicio original: [izq, der)). El primer bin excluye importes negativos,
    # igual que pandas dejaba fuera de todos los bins los valores < 0.
    _HISTOGRAM_BINS: tuple[tuple[str, float, float | None], ...] = (
        ("0-1K", 0, 1_000),
        ("1K-10K", 1_000, 10_000),
        ("10K-50K", 10_000, 50_000),
        ("50K-100K", 50_000, 100_000),
        ("100K-500K", 100_000, 500_000),
        ("500K-1M", 500_000, 1_000_000),
        ("1M-5M", 1_000_000, 5_000_000),
        ("5M+", 5_000_000, None),
    )

    def trends_histogram(self, filters: LicitacionesFilters) -> list[tuple[str, int]]:
        """Conteo por bin logarítmico de importe (orden fijo de bins).

        Devuelve lista vacía si no hay ningún importe no nulo en el dataset
        filtrado (paridad con el ``[]`` que devolvía el pandas original).
        """
        where, params = _build_where(filters)
        filters_sql: list[str] = []
        for _label, lo, hi in self._HISTOGRAM_BINS:
            if hi is None:
                filters_sql.append(f"COUNT(*) FILTER (WHERE importe >= {lo:.0f})")
            else:
                filters_sql.append(
                    f"COUNT(*) FILTER (WHERE importe >= {lo:.0f} AND importe < {hi:.0f})"
                )
        sql = (
            "SELECT COUNT(*), " + ", ".join(filters_sql) + " FROM licitaciones "
            "WHERE " + where + " AND importe IS NOT NULL"
        )
        with connect_read() as c:
            row = c.execute(sql, params).fetchone()
        if row is None or int(row[0] or 0) == 0:
            return []
        return [
            (label, int(row[i + 1] or 0))
            for i, (label, _lo, _hi) in enumerate(self._HISTOGRAM_BINS)
        ]

    # ── Calendario de vencimientos ───────────────────────────────────────
    #
    # Eje ``fecha_limite`` (fin del plazo de presentación), no publicación. El
    # universo es el MISMO que el del listado al que enlaza cada día
    # (``GET /licitaciones?cierre_desde=D&cierre_hasta=D``): el filtro global
    # de ``_build_where`` más el universo del listado
    # (:func:`db.sql_fragments.universo_producto_sql`), el ``solo_universo``
    # que ``LicitacionRepository._base_filters`` aplica siempre. Sin esa
    # cláusula el calendario contaría filas que el listado no enseña y el día
    # prometería más de lo que abre (ADR-014).
    #
    # Los días llegan peninsulares y se comparan por su medianoche
    # (:func:`shared.dates.inicio_de_dia_de_plazo`), con la cota superior
    # EXCLUSIVA (el día siguiente al ``hasta``): igual que ``_base_filters`` con
    # ``cierre_desde``/``cierre_hasta``.

    _VENCIMIENTOS_UNIVERSO = universo_producto_sql("licitaciones")

    def vencimientos_diarios(
        self, filters: LicitacionesFilters, *, desde_iso: str, hasta_exclusivo_iso: str
    ) -> list[DiaImporteFila]:
        """(dia YYYY-MM-DD, count, importe) de cierres en ``[desde, hasta)``.

        El tamaño está acotado por la ventana (un día por fila), que el servicio
        limita; no escala con el número de licitaciones.
        """
        where, params = _build_where(filters, presentacion=True)
        guard = iso_guard("fecha_limite")
        sql = (
            f"SELECT {dia_plazo_sql('fecha_limite')} AS dia, "
            "       COUNT(*) AS count, COALESCE(SUM(importe), 0) AS importe "
            "FROM licitaciones "
            f"WHERE {where} AND {guard} AND {self._VENCIMIENTOS_UNIVERSO} "
            "  AND fecha_limite >= %s AND fecha_limite < %s "
            "GROUP BY dia ORDER BY dia"
        )
        cotas = map(inicio_de_dia_de_plazo, (desde_iso, hasta_exclusivo_iso))
        with connect_read() as c:
            return typed_rows(
                DiaImporteFila,
                rows_to_dicts(c.execute(sql, [*params, *cotas])),
            )

    def vencimientos_kpis(
        self,
        filters: LicitacionesFilters,
        *,
        hoy_iso: str,
        manana_iso: str,
        fin_7d_exclusivo_iso: str,
        fin_mes_exclusivo_iso: str,
        tras_ventana_iso: str,
    ) -> dict[str, int]:
        """Cierres de hoy en adelante: hoy, siete días, resto del mes y todos.

        Relativos a ``hoy`` y no a la ventana que pinta el calendario: el KPI
        responde «¿qué me vence ya?» aunque el usuario esté mirando otro año.
        Todas las cotas superiores son exclusivas (ver la nota de la sección).
        El recuento no lleva techo porque ``en_plazo`` los cuenta todos; con el
        plazo por vencer hay cientos de filas, no la tabla.

        Las dos ``abiertas`` cuentan como ``/detalle``, que enseña también los SDA vivos.
        """
        where, params = _build_where(filters, presentacion=True, en_plazo=hoy_iso)
        cierra = f"{iso_guard('fecha_limite')} AND fecha_limite >= %s"
        if filters.solo_abiertas:
            cierra += f" AND {abierta_sql()}"
        sql = (
            "SELECT "
            f"  COUNT(*) FILTER (WHERE {cierra} AND fecha_limite < %s) AS hoy, "
            f"  COUNT(*) FILTER (WHERE {cierra} AND fecha_limite < %s) AS proximos_7d, "
            f"  COUNT(*) FILTER (WHERE {cierra} AND fecha_limite < %s) AS resto_mes, "
            f"  COUNT(*) FILTER (WHERE {cierra} AND fecha_limite >= %s) AS tras_ventana, "
            f"  COUNT(*) FILTER (WHERE {cierra}) AS en_plazo, "
            f"  COUNT(*) FILTER (WHERE {cierre_sql('licitaciones')} >= %s) "
            "    AS abiertas_tras_ventana, "
            "  COUNT(*) AS abiertas "
            "FROM licitaciones "
            f"WHERE {where} AND {self._VENCIMIENTOS_UNIVERSO}"
        )
        hoy = inicio_de_dia_de_plazo(hoy_iso)
        tras_ventana = inicio_de_dia_de_plazo(tras_ventana_iso)
        run_params = [
            *(hoy, inicio_de_dia_de_plazo(manana_iso)),
            *(hoy, inicio_de_dia_de_plazo(fin_7d_exclusivo_iso)),
            *(hoy, inicio_de_dia_de_plazo(fin_mes_exclusivo_iso)),
            *(hoy, tras_ventana),
            hoy,
            *(hoy_iso, hoy_iso, tras_ventana),
            *params,
        ]
        with connect_read() as c:
            row = c.execute(sql, run_params).fetchone()
        claves = (
            *("hoy", "proximos_7d", "resto_mes", "tras_ventana", "en_plazo"),
            *("abiertas_tras_ventana", "abiertas"),
        )
        return (
            dict.fromkeys(claves, 0)
            if row is None
            else dict(zip(claves, map(int, row), strict=True))
        )

    # ── Trends CPV ───────────────────────────────────────────────────────

    def trends_cpv_series(self, filters: LicitacionesFilters, *, top_n: int) -> list[CpvMesFila]:
        """La serie mensual de los ``top_n`` CPV de más importe, por CPV y mes.

        Una sola pasada por la tabla: el ranking, los totales y las series salen del
        mismo roll-up (cpv, mes). Vacío si nada casa con el filtro.
        """
        where, params = _build_where(filters)
        sql = (
            "WITH base AS MATERIALIZED ("
            "  SELECT cpv, substr(fecha_publicacion, 1, 7) AS mes, "
            "         COUNT(*) AS count, COALESCE(SUM(importe), 0) AS importe "
            "  FROM licitaciones "
            f"  WHERE {where} AND cpv IS NOT NULL AND {iso_guard('fecha_publicacion')} "
            "  GROUP BY 1, 2"
            "), top AS ("
            "  SELECT cpv, SUM(importe) AS cpv_importe, SUM(count) AS cpv_count "
            "  FROM base GROUP BY cpv ORDER BY cpv_importe DESC, cpv LIMIT %s"
            ") "
            "SELECT cpv, b.mes, b.count, b.importe, t.cpv_importe, t.cpv_count, r.* "
            "FROM base b JOIN top t USING (cpv) CROSS JOIN ("
            "  SELECT COUNT(DISTINCT cpv) AS n_cpv, min(mes) AS mes_min, max(mes) AS mes_max "
            "  FROM base"
            ") r ORDER BY cpv, b.mes"
        )
        with connect_read() as c:
            return typed_rows(CpvMesFila, rows_to_dicts(c.execute(sql, [*params, top_n])))
