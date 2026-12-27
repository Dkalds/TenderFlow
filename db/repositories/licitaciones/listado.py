"""Listado de ``licitaciones``: paginado por offset, por cursor y rama FTS."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, UnaryExpression, and_, func, or_, select

from db.database import connect_read, fts_available
from db.models import _DIALECT, compile_query, licitaciones
from db.repositories.base import csv_values, rows_to_dicts, typed_rows
from db.repositories.licitaciones.filas import LicitacionResumenRow
from db.repositories.licitaciones.filtros import (
    OBJETO_ETIQUETA_EXPEDIENTE,
    Clausula,
    FiltrosMixin,
    _codigos_normalizados,
    _columnas_resumen,
    _columnas_resumen_sql,
    _etiqueta_requerida,
    _fecha_iso_valida,
    _nucleo,
    _orden,
    _orden_cursor,
    _patrones_cpv,
    _patrones_organo,
    _patrones_tech_predicha,
    _tipos_de_contrato,
    _ventana_cierre,
    _ventana_dias_restantes,
)
from db.sql_fragments import (
    columna_nucleo_sql,
    exclude_duplicados_presentacion_sql,
    fecha_valida_sql,
    fold_expr,
    importe_hasta_sql,
    tecnologia_en_csv_sql,
    universo_producto_sql,
)
from db.terminos_busqueda import texto_libre_sql
from shared.dto import FiltrosLicitacion
from shared.estados import ESTADOS_CERRADOS, abierta_sql, abierta_sql_marcadores


def _fts_in_sql(
    columna: str, valores: list[str], conditions: list[str], params: list[object]
) -> None:
    """Añade ``columna IN (%s, ...)`` si ``valores`` no está vacío."""
    if not valores:
        return
    marcadores = ", ".join(["%s"] * len(valores))
    conditions.append(f"{columna} IN ({marcadores})")
    params.extend(valores)


def _fts_tecnologia_predicha(
    filtros: FiltrosLicitacion, conditions: list[str], params: list[object]
) -> None:
    """Predicado FTS de tecnología predicha (misma semántica que ``_base_filters``)."""
    if not filtros.tecnologia_predicha:
        return
    if filtros.min_proba_tech is not None:
        conditions.append(
            "EXISTS (SELECT 1 FROM licitacion_tecnologia_score s "
            "WHERE s.licitacion_id = l.id_externo AND s.tecnologia = %s "
            "  AND s.probabilidad >= %s)"
        )
        params.extend([filtros.tecnologia_predicha, float(filtros.min_proba_tech)])
        return
    prefijo, medio, sufijo = _patrones_tech_predicha(filtros.tecnologia_predicha)
    conditions.append(
        "(l.ml_tech_principal = %s OR l.ml_tecnologias = %s "
        " OR l.ml_tecnologias LIKE %s OR l.ml_tecnologias LIKE %s "
        " OR l.ml_tecnologias LIKE %s)"
    )
    params.extend(
        [
            filtros.tecnologia_predicha,
            filtros.tecnologia_predicha,
            prefijo,
            medio,
            sufijo,
        ]
    )


def _fts_filtros_basicos(
    filtros: FiltrosLicitacion, conditions: list[str], params: list[object]
) -> None:
    """Estado, ámbito territorial, tecnología y etiqueta en SQL FTS."""
    _fts_in_sql("l.estado", csv_values(filtros.estado), conditions, params)
    if filtros.solo_abiertas:
        conditions.append(abierta_sql_marcadores("l.estado", n=len(ESTADOS_CERRADOS)))
        params.extend(ESTADOS_CERRADOS)
    _fts_in_sql("l.ccaa", csv_values(filtros.ccaa), conditions, params)
    if tecnologias := csv_values(filtros.tecnologia):
        conditions.append(tecnologia_en_csv_sql("l.tecnologia", n=len(tecnologias)))
        params.extend(tecnologias)
    _fts_tecnologia_predicha(filtros, conditions, params)
    _fts_in_sql("l.provincia", csv_values(filtros.provincia), conditions, params)
    if etiqueta := _etiqueta_requerida(filtros.etiqueta_id, filtros.etiqueta_organization_id):
        conditions.append(
            "EXISTS (SELECT 1 FROM etiquetas_aplicadas ea "
            "WHERE ea.organization_id = %s AND ea.etiqueta_id = %s "
            "AND ea.objeto_tipo = %s AND ea.objeto_id = l.id_externo)"
        )
        params.extend([*etiqueta, OBJETO_ETIQUETA_EXPEDIENTE])


def _fts_filtros_fechas_e_importe(
    filtros: FiltrosLicitacion, conditions: list[str], params: list[object]
) -> None:
    """Fechas de publicación, ventana de cierre, plazo restante e importe (T2)."""
    fpub = columna_nucleo_sql("fecha_publicacion", "l")
    flim = columna_nucleo_sql("fecha_limite", "l")
    imp = columna_nucleo_sql("importe", "l")

    if fecha_desde := _fecha_iso_valida(filtros.fecha_desde):
        conditions.append(f"{fpub} >= %s")
        params.append(fecha_desde)
    if fecha_hasta := _fecha_iso_valida(filtros.fecha_hasta):
        conditions.append(f"{fpub} <= %s")
        params.append(fecha_hasta)

    cierre_desde, hasta_exclusivo = _ventana_cierre(filtros)
    if cierre_desde or hasta_exclusivo:
        conditions.append(fecha_valida_sql("fecha_limite", "l"))
    if cierre_desde:
        conditions.append(f"{flim} >= %s")
        params.append(cierre_desde)
    if hasta_exclusivo:
        conditions.append(f"{flim} < %s")
        params.append(hasta_exclusivo)

    if filtros.importe_min is not None:
        conditions.append(f"{imp} >= %s")
        params.append(float(filtros.importe_min))
    if filtros.importe_max is not None:
        conditions.append(importe_hasta_sql(imp))
        params.append(float(filtros.importe_max))

    if ventana_dias := _ventana_dias_restantes(filtros.dias_restantes_max):
        hoy_iso, tope_exclusivo = ventana_dias
        conditions.append(fecha_valida_sql("fecha_limite", "l"))
        conditions.append(f"{flim} >= %s")
        params.append(hoy_iso)
        conditions.append(f"{flim} < %s")
        params.append(tope_exclusivo)
        conditions.append(abierta_sql("l.estado"))


def _fts_filtros_clasificacion(
    filtros: FiltrosLicitacion, conditions: list[str], params: list[object]
) -> None:
    """CPV, órgano y códigos CODICE normalizados en SQL FTS."""
    if patrones_cpv := _patrones_cpv(filtros.cpv):
        conditions.append("(" + " OR ".join(["l.cpv LIKE %s" for _ in patrones_cpv]) + ")")
        params.extend(patrones_cpv)

    if patrones_organo := _patrones_organo(filtros.organo):
        plegado = fold_expr("l.organo_contratacion")
        conditions.append("(" + " OR ".join([f"{plegado} LIKE %s" for _ in patrones_organo]) + ")")
        params.extend(patrones_organo)

    for columna, valores in (
        ("l.procedimiento", csv_values(filtros.procedimiento)),
        ("l.tramitacion", csv_values(filtros.tramitacion)),
        ("l.tipo_contrato", csv_values(filtros.tipo_contrato)),
    ):
        textos: list[str] = []
        if columna == "l.tipo_contrato":
            codigos, textos = _tipos_de_contrato(valores)
        else:
            codigos = _codigos_normalizados(valores)
        if not codigos:
            continue
        marcadores = ", ".join(["%s"] * len(codigos))
        normalizada = f"COALESCE(NULLIF(ltrim(trim({columna}), '0'), ''), '0')"
        condicion = f"{normalizada} IN ({marcadores})"
        params.extend(codigos)
        if textos:
            # El texto con que la fuente escribe el mismo tipo («Serveis»).
            marcadores_txt = ", ".join(["%s"] * len(textos))
            condicion = f"({condicion} OR {fold_expr(columna)} IN ({marcadores_txt}))"
            params.extend(textos)
        conditions.append(condicion)


def _fts_order_sql(order: UnaryExpression[object]) -> str:
    """Compila la cláusula ``ORDER BY`` SA Core a SQL con alias ``l``."""
    compiled = str(order.compile(dialect=_DIALECT))
    # SA prefija la tabla: "licitaciones.fecha_publicacion DESC" → alias "l."
    return compiled.replace("licitaciones.", "l.")


def _ejecutar_fts(
    q: str,
    extra_conditions: list[str],
    extra_params: list[object],
    compiled_order: str,
    *,
    limit: int,
    offset: int,
    with_total: bool,
) -> tuple[list[LicitacionResumenRow], int]:
    """Ejecuta el conteo opcional y la consulta paginada sobre ``search_vector``."""
    extra_where = " AND ".join(extra_conditions)
    col_list = _columnas_resumen_sql("l")
    match_clause, match_params = texto_libre_sql("l", q)
    base_sql = f"SELECT {col_list} FROM licitaciones l WHERE {match_clause} AND {extra_where}"
    count_sql = f"SELECT COUNT(*) FROM licitaciones l WHERE {match_clause} AND {extra_where}"

    with connect_read() as c:
        total = -1
        if with_total:
            count_row = c.execute(count_sql, [*match_params, *extra_params]).fetchone()
            total = int(count_row[0]) if count_row else 0
        items = typed_rows(
            LicitacionResumenRow,
            rows_to_dicts(
                c.execute(
                    base_sql + f" ORDER BY {compiled_order} LIMIT %s OFFSET %s",
                    [*match_params, *extra_params, limit, offset],
                )
            ),
        )
    return items, total


class ListadoMixin(FiltrosMixin):
    """Listado paginado (offset y cursor) y su recuento."""

    def list_paginated(
        self,
        filtros: FiltrosLicitacion | None = None,
        *,
        limit: int = 50,
        offset: int = 0,
        sort: str | None = None,
        with_total: bool = True,
    ) -> tuple[list[LicitacionResumenRow], int]:
        """Devuelve (items, total).  Si ``with_total=False`` total==-1.

        Los filtros llegan juntos en ``filtros`` (:class:`shared.dto.FiltrosLicitacion`,
        ``None`` = sin filtros); aquí solo viajan sueltos la página y el orden.

        ``solo_abiertas`` descarta los estados terminales de
        :data:`shared.estados.ESTADOS_CERRADOS` (resuelta, adjudicada,
        anulada). Es el filtro que necesita cualquier superficie de
        oportunidad — el Radar — para no proponer expedientes cerrados.

        ``cierre_desde``/``cierre_hasta`` acotan ``fecha_limite`` (ver
        :meth:`_base_filters`). Una fila sin plazo publicado queda fuera en
        cuanto se pide cualquiera de las dos cotas: NULL no cumple el guard
        ISO, igual que en los contadores de ``/analytics/resumen/hoy``.
        """
        filtros = filtros or FiltrosLicitacion()
        order = _orden(sort)
        clauses = self._base_filters(filtros)

        if filtros.q and filtros.q.strip() and fts_available():
            return self._list_fts(
                filtros, limit=limit, offset=offset, order=order, with_total=with_total
            )

        # Query SA Core
        base: Select[Any] = select(*_columnas_resumen()).select_from(licitaciones)
        if clauses:
            base = base.where(and_(*clauses))

        count_stmt = select(func.count()).select_from(base.subquery())
        data_stmt = base.order_by(order).limit(limit).offset(offset)

        count_sql, count_params = compile_query(count_stmt)
        data_sql, data_params = compile_query(data_stmt)

        with connect_read() as c:
            total = -1
            if with_total:
                row = c.execute(count_sql, count_params).fetchone()
                total = int(row[0]) if row else 0
            items = typed_rows(
                LicitacionResumenRow, rows_to_dicts(c.execute(data_sql, data_params))
            )

        return items, total

    def _list_fts(
        self,
        filtros: FiltrosLicitacion,
        *,
        limit: int,
        offset: int,
        order: UnaryExpression[object],
        with_total: bool,
    ) -> tuple[list[LicitacionResumenRow], int]:
        """El listado con texto, en SQL directo.

        Solo se llega con ``filtros.q`` puesto (lo decide ``list_paginated``).
        Comparte la normalización de fechas, patrones y códigos con
        :meth:`_base_filters` para evitar drift entre las dos ramas.
        """
        extra_conditions: list[str] = [
            universo_producto_sql("l"),
            # Misma regla de presentación que `_base_filters` (ADR-026 D23): la
            # búsqueda de texto es otro camino al mismo listado.
            exclude_duplicados_presentacion_sql("l.id_externo"),
        ]
        extra_params: list[object] = []
        _fts_filtros_basicos(filtros, extra_conditions, extra_params)
        _fts_filtros_fechas_e_importe(filtros, extra_conditions, extra_params)
        _fts_filtros_clasificacion(filtros, extra_conditions, extra_params)
        return _ejecutar_fts(
            filtros.q or "",
            extra_conditions,
            extra_params,
            _fts_order_sql(order),
            limit=limit,
            offset=offset,
            with_total=with_total,
        )

    def list_cursor(
        self,
        filtros: FiltrosLicitacion | None = None,
        *,
        cursor_fecha: str | None = None,
        cursor_id: str | None = None,
        limit: int = 100,
        sort: str | None = None,
        cursor_orden: tuple[str | float | None, str] | None = None,
    ) -> list[LicitacionResumenRow]:
        """Paginación por cursor (fecha_publicacion, id_externo) DESC.

        ``sort`` admite los mismos seis valores que el listado por offset
        (:data:`SORTS_CURSOR`). Sin él —o con ``fecha_publicacion``, que es el
        mismo orden— el camino es el de siempre y el cursor es
        ``(cursor_fecha, cursor_id)``. Con otro orden la clave es
        ``(columna, id_externo)`` y el cursor llega en ``cursor_orden``: ver
        :meth:`_keyset_ordenado`. Es lo que deja al listado de /detalle pasar
        del offset (en retirada, RFC 2026-09-06) al cursor sin perder la
        ordenación por importe o por título.

        Los filtros salen de :meth:`_base_filters` con el mismo
        :class:`shared.dto.FiltrosLicitacion` que el listado por offset. Antes esta función tenía su propio par de cláusulas
        —``tecnologia`` por **igualdad**, cuando la columna guarda un CSV— así
        que el endpoint «recomendado para datasets grandes» filtraba distinto
        que el que dice sustituir: pedir SAP aquí escondía los expedientes que
        además llevan otra tecnología. Compartir el constructor es lo que hace
        cierto el test de paridad de F1.1.
        """
        clauses = self._base_filters(filtros)

        if sort and sort != "fecha_publicacion":
            return self._keyset_ordenado(clauses, sort=sort, cursor=cursor_orden, limit=limit)

        # Clave del cursor sobre la columna del núcleo vigente (T2). El valor
        # del cursor sigue siendo el TEXTO de la última fila —es lo que viaja
        # en el token—; con la sombra, Postgres lo interpreta como
        # `timestamptz` al compararlo, así que la clave (instante, id) ordena
        # igual siempre que el texto guardado sea el mismo instante.
        #
        # El orden es `DESC` a secas, con los nulos **delante** (`NULLS FIRST`
        # implícito): es el que recorren `idx_lic_cursor` (texto) e
        # `idx_lic_cursor_ts` (sombra, v188); `NULLS LAST` los dejaría sin uso.
        #
        # El cursor `|id` (texto vacío) es ambiguo: lo emite tanto una fila sin
        # fecha como una con `''` guardado —el CHECK de formato de v59 es
        # `NOT VALID` y el histórico no se validó—, y en el texto `''` ordena
        # detrás de todas las fechadas. Lo decide el valor vigente de la fila
        # del cursor: nulo (o la fila ya no está) sigue por el resto de la cola
        # de nulos y después por todas las fechadas; si no, keyset normal con
        # ese valor. Sin la lectura, `fecha < ''` dejaba la página siguiente
        # vacía tras un nulo (o fallaba el cast con la sombra), y leer siempre
        # «nulo» volvía a empezar tras una fila `''`.
        fecha = _nucleo("fecha_publicacion")
        with connect_read() as c:
            if cursor_fecha is not None and cursor_id is not None:
                desde: object = cursor_fecha
                if cursor_fecha == "":
                    sql, params = compile_query(
                        select(fecha).where(licitaciones.c.id_externo == cursor_id)
                    )
                    fila = c.execute(sql, params).fetchone()
                    desde = fila[0] if fila else None
                if desde is None:
                    clauses.append(
                        or_(
                            and_(fecha.is_(None), licitaciones.c.id_externo < cursor_id),
                            fecha.is_not(None),
                        )
                    )
                else:
                    clauses.append(
                        or_(
                            fecha < desde,
                            and_(fecha == desde, licitaciones.c.id_externo < cursor_id),
                        )
                    )

            stmt = (
                select(*_columnas_resumen())
                .where(and_(*clauses))
                .order_by(
                    fecha.desc(),
                    licitaciones.c.id_externo.desc(),
                )
                .limit(limit + 1)
            )
            sql, params = compile_query(stmt)
            return typed_rows(LicitacionResumenRow, rows_to_dicts(c.execute(sql, params)))

    @staticmethod
    def _keyset_ordenado(
        clauses: list[Clausula],
        *,
        sort: str,
        cursor: tuple[str | float | None, str] | None,
        limit: int,
    ) -> list[LicitacionResumenRow]:
        """Keyset ``(columna, id_externo)`` para los órdenes distintos del de fecha.

        **Nulos al final en los dos sentidos** (``NULLS LAST``). El listado por
        offset los dejaba donde Postgres quiere —primero en ``DESC`` en importe—,
        lo que abría «mayor importe» con una página de expedientes sin importe.
        Y el keyset lo necesita: con los nulos al final, el cursor tiene dos
        tramos bien definidos —con valor y la cola de nulos— y la cláusula de
        «después de» se escribe sin ambigüedad:

        - cursor con valor ``v``: ``col ⋚ v`` o (``col = v`` e ``id ⋚ id₀``) o
          ``col IS NULL`` (la cola entera va después);
        - cursor en la cola (``v`` nulo): ``col IS NULL`` e ``id ⋚ id₀``.

        El desempate por ``id_externo`` va en el mismo sentido que la columna,
        y hace el orden total: sin él, dos importes iguales podían aparecer en
        dos páginas o en ninguna.
        """
        columna, descendente = _orden_cursor(sort)
        id_col = licitaciones.c.id_externo
        if cursor is not None:
            valor, id_previo = cursor
            id_despues = id_col < id_previo if descendente else id_col > id_previo
            if valor is None:
                clauses = [*clauses, and_(columna.is_(None), id_despues)]
            else:
                col_despues = columna < valor if descendente else columna > valor
                clauses = [
                    *clauses,
                    or_(col_despues, and_(columna == valor, id_despues), columna.is_(None)),
                ]
        orden_col = columna.desc() if descendente else columna.asc()
        orden_id = id_col.desc() if descendente else id_col.asc()
        stmt = (
            select(*_columnas_resumen())
            .where(and_(*clauses))
            .order_by(orden_col.nulls_last(), orden_id)
            .limit(limit + 1)
        )
        sql, params = compile_query(stmt)
        with connect_read() as c:
            return typed_rows(LicitacionResumenRow, rows_to_dicts(c.execute(sql, params)))

    def count_cursor(self, filtros: FiltrosLicitacion | None = None) -> int:
        """``COUNT(*)`` del universo que recorre :meth:`list_cursor` con esos filtros.

        Mismo constructor de cláusulas (:meth:`_base_filters`), así que el total
        y las páginas miden lo mismo. Sin filtros, la API sirve el que contó la
        ingesta (``services.licitaciones.TOTAL_LISTADO``). Lo pide el listado por cursor sólo
        con ``with_total=true``: el cursor existe para no pagar este conteo en
        cada página, y quien lo quiere lo pide una vez.
        """
        clauses = self._base_filters(filtros)
        stmt = select(func.count()).select_from(licitaciones)
        if clauses:
            stmt = stmt.where(and_(*clauses))
        sql, params = compile_query(stmt)
        with connect_read() as c:
            row = c.execute(sql, params).fetchone()
        return int(row[0]) if row else 0
