"""Scoring y pipeline: proyecciones acotadas, percentiles y contexto del Radar."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from db.database import connect_read
from db.repositories.aggregates.calidad_forecast import PublicacionesMesFila
from db.repositories.aggregates.filtros import (
    LicitacionesFilters,
    _build_where,
    _lectura,
    where_de_organo,
)
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.tecnologia_pliego import SENTINELS
from db.sql_fragments import (
    TECHNOLOGY_OBSERVED_SQL,
    columna_nucleo_sql,
    con_concurrencia_sql,
    exclude_duplicados_presentacion_sql,
    exclude_duplicados_sql,
    fecha_valida_sql,
    importe_select_sql,
    importe_sql,
    iso_guard,
)
from shared.dto.pursuits import PursuitStatus
from shared.estados import ESTADOS_CERRADOS, abierta_sql_marcadores

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter


class OportunidadDeLicitacionFila(TypedDict):
    licitacion_id: str
    id: int
    status: PursuitStatus


class OrganoKpisFila(TypedDict):
    con_peso: NotRequired[int]
    peso_mediano: NotRequired[float | None]
    con_solvencia: NotRequired[int]
    modificadas: NotRequired[int]
    fin_proximo: NotRequired[int]
    total: int
    importe_total: float
    #: Licitaciones con importe: el denominador del importe medio.
    con_importe: int
    adjudicadas: int


class OrganoLicitacionFila(TypedDict):
    id_externo: str
    titulo: str
    organo_contratacion: str
    importe: float | None
    cpv: str | None
    tipo_contrato: str | None
    estado: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    ccaa: str | None
    tecnologia: str | None
    url: str | None
    procedimiento: str | None


class CompetenciaCpv4Fila(TypedDict):
    cpv4: str
    #: ``AVG`` de un entero: ``numeric`` en Postgres, ``Decimal`` en Python.
    media_ofertas: Decimal


class ScoringMixin:
    """Scoring y pipeline: proyecciones acotadas, percentiles y contexto del Radar."""

    # ── Drill-down por órgano ────────────────────────────────────────────

    def organo_kpis(self, organo: str, filters: LicitacionesFilters) -> OrganoKpisFila:
        """KPIs del drill-down de UN órgano, agregados sobre todas sus licitaciones.

        Mismo universo que :meth:`licitaciones_por_organo` (mismo ``WHERE``),
        pero sin su tope: el panel enseña «N licitaciones» y enlaza a ellas, así
        que el total no puede salir de una muestra.
        """
        where, params = where_de_organo(organo, filters)
        sql = (
            "SELECT COUNT(*), COALESCE(SUM(importe), 0), COUNT(importe), "
            "       COUNT(*) FILTER (WHERE estado = 'ADJ'), "
            "       COUNT(*) FILTER (WHERE peso_precio_pct BETWEEN 0 AND 100), "
            "       percentile_cont(0.5) WITHIN GROUP (ORDER BY peso_precio_pct) "
            "          FILTER (WHERE peso_precio_pct BETWEEN 0 AND 100), "
            "       COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM licitacion_solvencia s "
            "          WHERE s.licitacion_id = licitaciones.id_externo)), "
            "       COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM contrato_modificaciones m "
            "          WHERE m.licitacion_id = licitaciones.id_externo)), "
            "       COUNT(*) FILTER (WHERE fecha_fin_ts >= CURRENT_TIMESTAMP "
            "          AND fecha_fin_ts < CURRENT_TIMESTAMP + INTERVAL '6 months' "
            "          AND estado IN ('ADJ','RES')) "
            "FROM licitaciones "
            f"WHERE {where}"
        )
        with connect_read() as c:
            row = c.execute(sql, params).fetchone()
        if row is None:
            return OrganoKpisFila(total=0, importe_total=0.0, con_importe=0, adjudicadas=0)
        return OrganoKpisFila(
            total=int(row[0]),
            importe_total=float(row[1]),
            con_importe=int(row[2]),
            adjudicadas=int(row[3]),
            con_peso=int(row[4]),
            peso_mediano=float(row[5]) if row[5] is not None else None,
            con_solvencia=int(row[6]),
            modificadas=int(row[7]),
            fin_proximo=int(row[8]),
        )

    def organo_publicaciones_por_mes(
        self, organo: str, filters: LicitacionesFilters
    ) -> list[PublicacionesMesFila]:
        """(mes ``YYYY-MM``, publicaciones) de UN órgano, para su estacionalidad.

        Mismo universo que :meth:`organo_kpis`. El mes es el del texto
        (``substr``), como en ``forecast_monthly``.
        """
        where, params = where_de_organo(organo, filters)
        sql = (
            "SELECT substr(fecha_publicacion, 1, 7) AS mes, COUNT(*) AS publicaciones "
            "FROM licitaciones "
            f"WHERE {where} AND {iso_guard('fecha_publicacion')} "
            "GROUP BY mes ORDER BY mes"
        )
        with connect_read() as c:
            return typed_rows(PublicacionesMesFila, rows_to_dicts(c.execute(sql, params)))

    def licitaciones_por_organo(
        self, organo: str, filters: LicitacionesFilters, *, limite: int
    ) -> list[OrganoLicitacionFila]:
        """Las ``limite`` licitaciones más recientes de UN órgano, para su ranking.

        El ranking usa el motor de scoring, que es Python sobre cada fila: no
        hay agregado SQL que lo sustituya, así que la lectura lleva tope y quien
        llama declara el corte (ADR-026, camino 2). Los KPIs y la estacionalidad
        no salen de aquí sino de agregados sin tope.

        Más recientes primero porque son las que pueden puntuar: un expediente
        viejo ya no tiene plazo. ``fecha_limite`` está porque el score puntúa el
        plazo: sin ella todas las filas saldrían ``sin_plazo``. Y ``procedimiento``,
        porque a un negociado sin publicidad no le puntúa la competencia.
        """
        where, params = where_de_organo(organo, filters)
        sql = (
            "SELECT id_externo, titulo, organo_contratacion, importe, cpv, "
            "       tipo_contrato, estado, fecha_publicacion, fecha_limite, "
            "       ccaa, tecnologia, url, procedimiento "
            "FROM licitaciones "
            f"WHERE {where} "
            "ORDER BY fecha_publicacion DESC NULLS LAST, id_externo LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(
                OrganoLicitacionFila, rows_to_dicts(c.execute(sql, [*params, limite]))
            )

    # ── Scoring / pipeline: proyecciones acotadas y contexto ─────────────

    # Columnas que _puntuar (services/analytics/_scoring_core.py) necesita leer.
    # `descripcion` no se expone en la respuesta: es insumo de la afinidad, que
    # antes solo miraba el título — y el título de un pliego español rara vez
    # nombra la tecnología. En PLACSP viene del `<summary>` ATOM, así que son
    # cadenas cortas sobre ~1,6 k filas.
    # `fuente` no puntúa: viaja con `url` porque es lo que decide cómo se
    # etiqueta ese enlace en el inspector del Radar (PLACSP, TED, PSCP…).
    _SCORING_COLS = (
        "id_externo, titulo, descripcion, organo_contratacion, importe, cpv, "
        "fecha_limite, estado, ccaa, tecnologia, fecha_publicacion, ml_tech_principal, url, "
        "fuente, procedimiento, tramitacion, sistema_contratacion, marco_ref"
    )

    @classmethod
    def _scoring_cols(cls) -> str:
        """``_SCORING_COLS`` con el importe del núcleo tipado vigente (T2).

        Apagado devuelve ``_SCORING_COLS`` byte a byte. Encendido proyecta la
        sombra casteada con ``AS importe``, para que la fila siga teniendo la
        clave que lee ``services/analytics/scoring.py``.
        """
        return cls._SCORING_COLS.replace(
            "organo_contratacion, importe,",
            f"organo_contratacion, {importe_select_sql(None)},",
            1,
        )

    def importe_percentiles(self) -> tuple[float, float]:
        """(P10, P90) de importe sobre TODA la tabla.

        Fallback de ``importe_percentiles_universo`` para cuando el universo
        vivo tiene tan pocos importes que sus percentiles serían ruido: ahí una
        distribución estable —aunque contaminada— discrimina mejor que una
        calculada sobre un puñado de filas. No lo llames directamente desde el
        scoring; el llamante es ``services.analytics.scoring_signals``.

        Sin más filtro que quitar los importes a 0, que son «no informado», y
        las republicaciones. ``percentile_cont`` interpola linealmente, igual
        que ``Series.quantile`` por defecto.
        """
        sql = (
            "SELECT percentile_cont(0.10) WITHIN GROUP (ORDER BY importe), "
            "       percentile_cont(0.90) WITHIN GROUP (ORDER BY importe) "
            "FROM licitaciones WHERE importe > 0 "
            f"AND {exclude_duplicados_presentacion_sql('id_externo')}"
        )
        with connect_read() as c:
            row = c.execute(sql).fetchone()
        if row is None or row[0] is None:
            return 0.0, 0.0
        return float(row[0]), float(row[1] or 0.0)

    def importe_percentiles_universo(
        self,
        *,
        hoy_iso: str,
        cerrados: tuple[str, ...] = ESTADOS_CERRADOS,
    ) -> tuple[float, float, int]:
        """(P10, P90, nº de importes) sobre el universo puntuable.

        El predicado es **el mismo** que el de ``scoring_candidates``, también
        sin las republicaciones (ADR-026 D23): si uno cambia, el otro también.
        Solo se añade ``importe > 0``: un 0 es «no informado» y puntúa neutral,
        así que no describe el mercado. La dimensión ``importe`` del score
        normaliza una oportunidad contra la distribución de este resultado, así que la
        población de referencia tiene que ser aquella en la que esa oportunidad
        compite —el mercado abierto de hoy—, no la tabla entera: de sus
        1.640.915 filas (medido 2026-08-11) el 91% son avisos agregados de PSCP
        sin plazo propio que nunca fueron oportunidades. Con esa referencia, un
        contrato de 300 k€ se comparaba contra un corpus cuyos percentiles
        describen otro mercado.

        Devuelve también el conteo para que el llamante decida si la muestra da
        para percentiles o conviene caer al fallback global.
        """
        # Mismo predicado que `scoring_candidates`, también sobre el núcleo
        # tipado (T2): si el universo leyera la sombra y su distribución de
        # referencia el texto, cada fila se compararía contra otro mercado.
        abierta = abierta_sql_marcadores("estado", n=len(cerrados))
        guard = fecha_valida_sql("fecha_limite", None)
        fecha_limite = columna_nucleo_sql("fecha_limite", None)
        importe = importe_sql(None)
        sql = (
            f"SELECT percentile_cont(0.10) WITHIN GROUP (ORDER BY {importe}), "
            f"       percentile_cont(0.90) WITHIN GROUP (ORDER BY {importe}), "
            f"       COUNT({importe}) "
            "FROM licitaciones "
            f"WHERE {abierta} "
            f"  AND {guard} AND {fecha_limite} >= %s "
            f"  AND {importe} > 0 AND {exclude_duplicados_presentacion_sql('id_externo')}"
        )
        with connect_read() as c:
            row = c.execute(sql, [*cerrados, hoy_iso]).fetchone()
        if row is None or row[0] is None:
            return 0.0, 0.0, 0
        return float(row[0]), float(row[1] or 0.0), int(row[2] or 0)

    # Máximo de ofertas recibidas por expediente en la ventana pedida. Va como
    # sub-select y no como join directo contra ``adjudicaciones`` porque una
    # licitación multi-lote tiene una adjudicación por lote: sin colapsarlas
    # antes, sus ofertas pesarían una vez por lote en la media del segmento.
    # Es métrica (ADR-026 D23): solo salen los duplicados ``confirmed``.
    _COMPETENCIA_SUB = (
        "SELECT a.licitacion_id, MAX(a.n_ofertas_recibidas) AS max_ofertas "
        "FROM adjudicaciones a "
        "WHERE a.n_ofertas_recibidas IS NOT NULL "
        "  AND a.fecha_adjudicacion >= %s "
        f" AND {exclude_duplicados_sql('a.licitacion_id')} "
        "GROUP BY a.licitacion_id"
    )
    # Un ``EXISTS`` por la PK y no una condición sobre ``l``: ``procedimiento`` no está
    # en ``idx_lic_universo_cpv``, y el join dejaría de resolverse solo con el índice.
    _CON_CONCURRENCIA = (
        "EXISTS (SELECT 1 FROM licitaciones n WHERE n.id_externo = sub.licitacion_id "
        f"AND {con_concurrencia_sql('n')})"
    )

    def competencia_ofertas_por_cpv4(
        self, *, cutoff_iso: str, conn: _PgConnAdapter | None = None
    ) -> tuple[list[CompetenciaCpv4Fila], float | None]:
        """(filas ``cpv4``/``media_ofertas``, media global) del universo del radar.

        Señal de competencia del scoring: cuántas ofertas suele recibir un
        expediente del segmento. La media global es el fallback para los CPV-4
        sin muestra propia, y por eso **no** aplica el ``HAVING`` ni el filtro de
        ``cpv``: cuenta todo lo que el universo tenga en la ventana.

        El predicado del universo se interpola desde
        :data:`db.sql_fragments.TECHNOLOGY_OBSERVED_SQL` y no se escribe a mano,
        porque ``v84_lic_universo_cpv_index`` crea un índice **parcial** con ese
        mismo texto: el planificador solo lo usa si puede demostrar que este
        WHERE implica el predicado del índice, y no normaliza variantes del
        ``COALESCE``. Una copia divergente aquí no rompería el resultado —
        volvería en silencio al Parallel Seq Scan de 9,5 s que motivó el índice.
        Las dos columnas que la consulta pide de ``licitaciones``
        (``id_externo`` para el join, ``cpv`` para el segmento) son exactamente
        las del índice, para que el nodo pueda resolverse sin bajar al heap.

        Vivía en ``services/analytics/scoring_signals.py``; baja aquí por
        ADR-022 (todo el SQL en ``db/``) al tocarla para el índice.

        ``cutoff_iso`` llega calculado por el llamante (ventana de 24 meses de
        calendario), como el resto de ventanas relativas de este módulo: el
        resultado no depende del reloj de quien lo corre.
        """
        por_cpv4 = (
            "SELECT substr(l.cpv, 1, 4) AS cpv4, AVG(sub.max_ofertas) AS media_ofertas "
            f"FROM ({self._COMPETENCIA_SUB}) sub "
            "JOIN licitaciones l ON l.id_externo = sub.licitacion_id "
            f"WHERE {TECHNOLOGY_OBSERVED_SQL} "
            "  AND l.cpv IS NOT NULL "
            "  AND length(l.cpv) >= 4 "
            f" AND {self._CON_CONCURRENCIA} "
            "GROUP BY cpv4 "
            "HAVING COUNT(*) >= 3"
        )
        # Misma forma que la de arriba —agregar ``adjudicaciones`` primero y
        # unir después— y no el join sobre las filas crudas: el join entra con
        # una fila por expediente en vez de una por lote. Da el mismo número
        # (``id_externo`` es la PK, así que la unión es 1:1) leyendo menos.
        global_sql = (
            "SELECT AVG(sub.max_ofertas) AS media_global "
            f"FROM ({self._COMPETENCIA_SUB}) sub "
            "JOIN licitaciones l ON l.id_externo = sub.licitacion_id "
            f"WHERE {TECHNOLOGY_OBSERVED_SQL} AND {self._CON_CONCURRENCIA}"
        )
        with _lectura(conn) as c:
            rows = rows_to_dicts(c.execute(por_cpv4, [cutoff_iso]))
            row_global = c.execute(global_sql, [cutoff_iso]).fetchone()
        media_global = (
            float(row_global[0]) if row_global is not None and row_global[0] is not None else None
        )
        return typed_rows(CompetenciaCpv4Fila, rows), media_global

    def scoring_candidates(
        self,
        *,
        hoy_iso: str,
        filters: LicitacionesFilters | None = None,
        cerrados: tuple[str, ...] = ESTADOS_CERRADOS,
        solo_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Proyección acotada de candidatas a oportunidad: abiertas y en plazo.

        ``solo_ids`` recorta el universo a esos expedientes sin saltarse el
        resto de condiciones; con lista vacía no devuelve ninguno.

        ADR-023: el scoring puntuaba la tabla entera vía pandas; una
        licitación cerrada/adjudicada nunca es una "oportunidad", así que el
        universo puntuable excluye los estados terminales.

        Se enumeran los estados **cerrados**, no los abiertos, que es la regla
        de ``shared.estados``: con la allowlist anterior (``PUB``/``EV``) todo
        expediente en un estado abierto que no fuera esos dos —``ADM``, el más
        común— quedaba fuera del Radar sin dejar rastro. Se vio al mandar el
        Radar a puntuar de verdad: con los 15 expedientes del seed (12 ``ADM``,
        3 ``ADJ``) el ranking salía vacío.

        **El estado no acotaba nada por sí solo.** Medido en producción el
        2026-08-11: de 1.640.915 filas, 1.501.273 no estaban en estado terminal
        —el 91%—, porque 1.460.719 llegaban de PSCP con ``PUBLICACIÓ
        AGREGADA``, que no es RES/ADJ/ANUL. Cargar eso en pandas son 1,5 M filas
        por 12 columnas en cada request: la API se quedaba sin memoria y Render
        reiniciaba la instancia (diez reinicios el 2026-08-11, uno por cada
        carga del Radar), o el ``statement_timeout`` mataba la consulta y el
        usuario veía "Error al cargar la bandeja del radar".

        Desde el 2026-08-26 esa fase sí tiene código propio (``AGR``) y sí es
        terminal —v91 la normalizó y ``shared.estados`` la cuenta cerrada—, así
        que hoy el filtro de estado por sí solo ya descarta el grueso. **El
        plazo vivo sigue siendo necesario igualmente**, por lo que se explica
        abajo: es una condición sobre la oportunidad, no un apaño de volumen, y
        quitarla volvería a meter en el Radar los expedientes abiertos cuyo
        plazo venció.

        Por eso el universo exige además **plazo vivo**: sin fecha límite en el
        futuro no hay nada que presentar, y el Radar es una bandeja de
        decisión. Eso deja 1.643 filas, tres órdenes de magnitud menos. Lo que
        cae son las 1.466.309 abiertas sin ``fecha_limite`` (99,5% de ellas
        ``PUBLICACIÓ AGREGADA``, avisos agregados sin plazo propio que nunca
        fueron oportunidades individuales) y las 33.321 con el plazo ya
        vencido.

        Consecuencia deliberada: este universo ya **no** coincide con
        ``total_activas`` del resumen, que sigue contando por estado. Son dos
        preguntas distintas —"cuántas siguen vivas en el sistema" frente a "a
        cuántas puedo presentarme hoy"— y el ranking necesita la segunda. Lo
        que v91 arregló no es esa divergencia sino que ``total_activas``
        respondiera mal a *su* pregunta: contaba 657.156 sobre 691.974 porque
        las publicaciones agregadas pasaban por abiertas.

        ``hoy_iso`` se inyecta (no ``now()`` en SQL) como en
        ``overview_para_hoy``: el corte queda fijado por el llamante y los
        tests no dependen del reloj.

        El predicado de estado + plazo + republicaciones está replicado en
        ``importe_percentiles_universo``, que calcula la distribución de
        referencia de la dimensión ``importe``: si cambia aquí, cambia allí.
        """
        # T2: una de las cuatro consultas calientes. Plazo, filtros e importe
        # proyectado pasan por el núcleo tipado; con el flag apagado el SQL es
        # el de siempre (lo fija `tests/test_nucleo_tipado_consultas.py`).
        where, params = _build_where(
            filters or LicitacionesFilters(), nucleo=True, presentacion=True
        )
        abierta = abierta_sql_marcadores("estado", n=len(cerrados))
        guard = fecha_valida_sql("fecha_limite", None)
        fecha_limite = columna_nucleo_sql("fecha_limite", None)
        # C4.2 / D23 — el Radar enseña un contrato una vez.
        #
        # Este universo no excluía **ningún** duplicado, ni siquiera los
        # `confirmed`: TED acuña un `publication-number` por anuncio y PSCP cae
        # al `id` de la fila cuando no hay expediente, así que el mismo contrato
        # llegaba al Radar tantas veces como veces se hubiera reemitido. Desde
        # 2026-09-06 se excluían aquí a mano con la variante de presentación
        # (esconde también `pending`); desde 2026-10-17 la pide con
        # `presentacion=True` a `build_licitaciones_where` —viene dentro de
        # `where`—, que es la misma llave que usan el overview, el Resumen y el
        # calendario: el Radar es una lista que alguien lee, no una métrica de
        # cuota de mercado. El razonamiento completo está en ADR-026.
        sql = (
            f"SELECT {self._scoring_cols()} FROM licitaciones "
            f"WHERE {where} "
            f"  AND {abierta} "
            f"  AND {guard} AND {fecha_limite} >= %s"
        )
        valores: list[object] = [*params, *cerrados, hoy_iso]
        if solo_ids is not None:
            sql += " AND id_externo = ANY(%s)"
            valores.append(solo_ids)
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, valores))

    def licitaciones_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        """Proyección de scoring para una lista exacta de ids (modo page-aligned)."""
        if not ids:
            return []
        placeholders = ",".join("%s" for _ in ids)
        sql = (
            f"SELECT {self._scoring_cols()} FROM licitaciones WHERE id_externo IN ({placeholders})"
        )
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, ids))

    def oportunidad_por_ids(
        self, organization_id: int, ids: list[str]
    ) -> dict[str, OportunidadDeLicitacionFila]:
        """La oportunidad de la organización sobre cada licitación de ``ids``, si la tiene.

        Con varias (una por lote), la última actualizada: el mismo orden que
        ``PursuitRepository.list_scoped``, de donde la toma el botón de la ficha.
        """
        if not ids:
            return {}
        with connect_read() as c:
            cur = c.execute(
                "SELECT DISTINCT ON (licitacion_id) licitacion_id, id, status "
                "FROM pursuits "
                "WHERE organization_id = %s AND licitacion_id = ANY(%s) "
                "ORDER BY licitacion_id, updated_at DESC, id DESC",
                (organization_id, ids),
            )
            filas = typed_rows(OportunidadDeLicitacionFila, rows_to_dicts(cur))
        return {fila["licitacion_id"]: fila for fila in filas}

    def solvencia_economica_umbrales_por_ids(self, ids: list[str]) -> dict[str, float]:
        """Umbral oficial de volumen anual de negocios por licitación (EUR).

        Si existen requisitos a nivel de expediente (``lote_numero IS NULL``),
        toma su mayor umbral; si solo los hay por lote, toma el **menor** para
        no marcar como inelegible un expediente multi-lote en el que la
        organización sí alcanza al menos un lote.
        """
        if not ids:
            return {}
        sql = (
            "SELECT licitacion_id, "
            "  COALESCE("
            "    MAX(umbral_importe) FILTER (WHERE lote_numero IS NULL), "
            "    MIN(umbral_importe)"
            "  ) "
            "FROM licitacion_solvencia "
            "WHERE licitacion_id = ANY(%s) "
            "  AND clase = 'economica' "
            "  AND tipo_codigo = '5' "
            "  AND umbral_importe IS NOT NULL AND umbral_importe > 0 "
            "  AND COALESCE(moneda, 'EUR') = 'EUR' "
            "GROUP BY licitacion_id"
        )
        with connect_read() as c:
            rows = c.execute(sql, [ids]).fetchall()
        return {str(lic_id): float(umbral) for lic_id, umbral in rows if umbral is not None}

    def admitidos_de_marcos(self, marco_ids: list[str]) -> dict[str, tuple[set[str], bool]]:
        """Por marco, ``(nifs_normalizados, hay_admitido_sin_nif)`` desde ``adjudicaciones``.

        Solo de filas que constan como acuerdo marco. En un SDA se entra en cualquier
        momento y nadie publica la lista, y de una fila sin sistema no se sabe: no
        estar entre sus adjudicatarios no hace «no elegible» a nadie.
        """
        if not marco_ids:
            return {}
        sql = (
            "SELECT a.licitacion_id, a.nif_normalizado, a.nif "
            "FROM adjudicaciones a "
            "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
            "WHERE a.licitacion_id = ANY(%s) AND l.sistema_contratacion = 'marco'"
        )
        resultado: dict[str, tuple[set[str], bool]] = {}
        with connect_read() as c:
            for lic_id, nif_norm, nif in c.execute(sql, [marco_ids]).fetchall():
                clave = str(lic_id)
                nifs, sin_nif = resultado.get(clave, (set(), False))
                valor = str(nif_norm or nif or "").strip().upper()
                if valor:
                    nifs.add(valor)
                else:
                    sin_nif = True
                resultado[clave] = (nifs, sin_nif)
        return resultado

    def tech_signal_by_ids(
        self, ids: list[str], *, tecnologia: str | None = None
    ) -> dict[str, float]:
        """Fuerza de la señal técnica [0,1] por licitación, para las ids dadas.

        Combina las dos evidencias que el sistema ya produce y hasta ahora solo
        servían para filtrar o etiquetar:

        - ``licitacion_tecnologia_pliego``: derivada del **texto real de los
          pliegos**, con términos citables. Es la más fuerte de las dos y
          sobrevive al clobber de ``db/upsert.py``.
        - ``licitacion_tecnologia_score``: probabilidad del clasificador ML.

        Se toma el máximo: una tecnología confirmada por cualquiera de las dos
        vías está confirmada. Con ``tecnologia``, la fuerza es la de ESA
        tecnología (es el ranking de "las mejores oportunidades SAP", no "las
        mejores oportunidades que además son SAP"); sin filtro, la máxima sobre
        cualquiera.

        Se consulta **por ids** y no se cachea entera a propósito:
        ``licitacion_tecnologia_score`` tiene una fila por (licitación, label)
        sobre toda la tabla, así que puede llegar a millones — el patrón de
        carga completa que usan las otras señales aquí reventaría la memoria
        del proceso. El universo puntuable son ~1,6 k ids y ambas consultas
        atacan sus claves primarias.

        No usa ``licitaciones.ml_proba_max``: `db/upsert.py` la sobreescribe en
        cada re-scrape (esa es justamente la razón de existir de la tabla de
        pliego).
        """
        if not ids:
            return {}
        filtro_tech = " AND tecnologia = %s" if tecnologia else ""
        # Los sentinels («sin tecnología», «etiquetas sin cita») no son señal:
        # con su score 0 convertirían un «no se sabe» en fuerza 0.0.
        params: list[object] = [ids, list(SENTINELS)]
        if tecnologia:
            params.append(tecnologia)
        params.append(ids)
        if tecnologia:
            params.append(tecnologia)
        sql = (
            "SELECT licitacion_id, MAX(fuerza) AS fuerza FROM ("
            "  SELECT licitacion_id, MAX(score) AS fuerza"
            "    FROM licitacion_tecnologia_pliego"
            "   WHERE licitacion_id = ANY(%s) AND tecnologia <> ALL(%s)"
            f"{filtro_tech}"
            "   GROUP BY licitacion_id"
            "  UNION ALL"
            "  SELECT licitacion_id, MAX(probabilidad) AS fuerza"
            "    FROM licitacion_tecnologia_score"
            "   WHERE licitacion_id = ANY(%s)"
            f"{filtro_tech}"
            "   GROUP BY licitacion_id"
            ") sub GROUP BY licitacion_id"
        )
        with connect_read() as c:
            rows = rows_to_dicts(c.execute(sql, params))
        return {
            str(r["licitacion_id"]): float(r["fuerza"])
            for r in rows
            if r["licitacion_id"] is not None and r["fuerza"] is not None
        }
