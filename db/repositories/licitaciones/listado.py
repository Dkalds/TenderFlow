"""Listado de ``licitaciones``: paginado por offset y por cursor."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Final

from sqlalchemy import (
    ColumnElement,
    Select,
    TextClause,
    and_,
    func,
    literal_column,
    or_,
    select,
    true,
)

from db.database import connect_read
from db.models import compile_query, licitaciones
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.documentos import (
    PREFIJO_HASH_ANUNCIO_TED,
    TIPO_ACTA,
    _sin_publicar_sql,
)
from db.repositories.licitaciones.filas import (
    DeOtrasTablasRow,
    LicitacionDeListaRow,
    LicitacionEnPlazoRow,
    LicitacionResumenRow,
)
from db.repositories.licitaciones.filtros import (
    Clausula,
    Columna,
    FiltrosMixin,
    _columnas_resumen,
    _nucleo,
    _orden,
    _orden_cursor,
)
from db.sql_fragments import (
    cierre_sql,
    clave_adscripcion_sql,
    en_plazo_sql,
    motivo_de_la_anterior_sql,
)
from db.terminos_busqueda import a_core
from shared.dto import FiltrosLicitacion

#: Las columnas de ``licitaciones`` que la lista en plazo enseña además del resumen.
_SOLO_EN_PLAZO: Final = (
    "provincia",
    "nuts_code",
    "tipo_contrato",
    "fuente",
    "sistema_contratacion",
    "fondos_codigos",
    "valor_estimado",
    "importe_con_iva",
    "peso_precio_pct",
    "duracion_valor",
    "duracion_unidad",
    "prorroga_descripcion",
    "fecha_inicio",
    "fecha_fin",
    "fecha_actualizacion_fuente",
    "primera_extraccion",
)

_ADSCRIPCION: Final = (
    f"FROM organo_adscripcion s WHERE s.clave = {clave_adscripcion_sql('licitaciones')}"
)
#: Y las que salen de otra tabla, una subconsulta por índice cada una.
_DE_OTRAS_TABLAS: Final = (
    ("ministerio", f"SELECT s.ministerio {_ADSCRIPCION}"),
    ("sector", f"SELECT s.sector {_ADSCRIPCION}"),
    ("n_lotes", "SELECT count(*) FROM lotes t WHERE t.licitacion_id = licitaciones.id_externo"),
    (
        "garantia_definitiva_pct",
        # PSCP no da el código y la llama por su nombre.
        "SELECT max(g.porcentaje) FROM licitacion_garantias g "
        "WHERE g.licitacion_id = licitaciones.id_externo AND (g.tipo_codigo = '2' "
        "OR (g.tipo_codigo IS NULL AND g.descripcion = 'Garantía definitiva'))",
    ),
    *(
        (
            f"baja_{campo}",
            f"SELECT p.{campo} FROM predicciones_baja p "
            "WHERE p.licitacion_id = licitaciones.id_externo AND p.lote_numero IS NULL",
        )
        for campo in ("p10", "p50", "p90", "model_version")
    ),
    (
        "ofertas_esperadas",
        "SELECT e.estimacion FROM ofertas_esperadas e "
        "WHERE e.licitacion_id = licitaciones.id_externo",
    ),
    (
        "con_pliegos",
        "SELECT EXISTS (SELECT 1 FROM documentos d "
        "WHERE d.licitacion_id = licitaciones.id_externo AND d.retirado_at IS NULL "
        f"AND d.tipo <> '{TIPO_ACTA}' "
        f"AND NOT starts_with(COALESCE(d.source_hash, ''), '{PREFIJO_HASH_ANUNCIO_TED}') "
        f"AND NOT {_sin_publicar_sql('d', 'licitaciones')})",
    ),
    ("convocatoria_anterior", motivo_de_la_anterior_sql("licitaciones.id_externo")),
)


def _de_otras_tablas() -> list[Columna]:
    return [literal_column(f"({sql})").label(alias) for alias, sql in _DE_OTRAS_TABLAS]


def pagina[Fila: Mapping[str, object]](
    fila: type[Fila],
    columnas: Sequence[Columna],
    clauses: Sequence[Clausula],
    *orden: ColumnElement[Any],  # Any: cualquier columna ordena, sea del tipo que sea
    limit: int,
    offset: int,
    with_total: bool,
) -> tuple[list[Fila], int]:
    """``(items, total)`` de una página por offset; ``total`` es -1 si no se pide."""
    donde = and_(true(), *clauses)
    with connect_read() as c:
        total = -1
        if with_total:
            conteo = compile_query(select(func.count()).select_from(licitaciones).where(donde))
            row = c.execute(*conteo).fetchone()
            total = int(row[0]) if row else 0
        datos = select(*columnas).where(donde).order_by(*orden)
        cur = c.execute(*compile_query(datos.limit(limit).offset(offset)))
        return typed_rows(fila, rows_to_dicts(cur)), total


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
        return pagina(
            LicitacionResumenRow,
            _columnas_resumen(),
            self._base_filters(filtros),
            _orden(sort),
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

    def list_en_plazo(self, hoy: date) -> list[LicitacionDeListaRow]:
        """Todo lo abierto cuya fecha límite no ha pasado, de lo que antes cierra a lo que más tarda.

        Es lo que da :meth:`list_cursor` con ``solo_abiertas`` y ``cierre_desde``, y además los
        SDA que siguen vivos, aunque consten como adjudicados o sin fecha límite. Aquí
        ``fecha_limite`` es hasta cuándo se puede entrar (:func:`db.sql_fragments.cierre_sql`).
        Sin lo que sale de otras tablas, que lo da :meth:`de_otras_tablas`.
        """
        dia = hoy.isoformat()
        cierre = a_core(f"{cierre_sql('licitaciones')} AS fecha_limite", [dia, dia])
        # shortcut: sin LIMIT porque lo vivo son unos cientos de filas (790 en diciembre
        # de 2026, antes de recortar al universo tecnológico), paginar si pasa de 3.000.
        return self._filas_de_lista(LicitacionDeListaRow, [], *self._en_plazo(hoy), cierre=cierre)

    def de_otras_tablas(self, ids: Sequence[str]) -> dict[str, DeOtrasTablasRow]:
        """``id_externo -> columnas`` de la lista que no están en ``licitaciones``."""
        if not ids:
            return {}
        stmt = select(licitaciones.c.id_externo, *_de_otras_tablas()).where(
            licitaciones.c.id_externo == func.any(list(ids))
        )
        sql, params = compile_query(stmt)
        with connect_read() as c:
            filas = rows_to_dicts(c.execute(sql, params))
        claves = [str(fila.pop("id_externo")) for fila in filas]
        return dict(zip(claves, typed_rows(DeOtrasTablasRow, filas), strict=True))

    def ids_fuera_de_plazo(self, desde: date) -> list[str]:
        """Todo el universo del listado menos lo que :meth:`list_en_plazo` daría ese día.

        Sin ``AGR``: son avisos que juntan contratos ya hechos, no licitaciones a las que
        alguien pudo presentarse.
        """
        en_plazo = select(licitaciones.c.id_externo).where(and_(*self._en_plazo(desde)))
        stmt = (
            select(licitaciones.c.id_externo)
            .where(
                *self._base_filters(None),
                licitaciones.c.estado.is_distinct_from("AGR"),
                licitaciones.c.id_externo.not_in(en_plazo),
            )
            .order_by(licitaciones.c.id_externo)
        )
        return self._ids(stmt)

    def list_de_ids(self, ids: Sequence[str]) -> list[LicitacionEnPlazoRow]:
        """Todas las columnas de la lista, de los expedientes pedidos."""
        return self._filas_de_lista(
            LicitacionEnPlazoRow,
            _de_otras_tablas(),
            licitaciones.c.id_externo == func.any(list(ids)),
        )

    def ids_del_listado(
        self, filtros: FiltrosLicitacion, *, en_plazo: date | None = None
    ) -> list[str]:
        """El id de todo lo que :meth:`list_cursor` recorrería con esos filtros.

        Con ``en_plazo``, solo los que :meth:`list_en_plazo` daría ese día.
        """
        donde = self._en_plazo(en_plazo, filtros) if en_plazo else self._base_filters(filtros)
        return self._ids(select(licitaciones.c.id_externo).where(*donde))

    def _en_plazo(self, hoy: date, filtros: FiltrosLicitacion | None = None) -> list[Clausula]:
        dia = hoy.isoformat()
        return [*self._base_filters(filtros), a_core(en_plazo_sql("licitaciones"), [dia, dia])]

    def _ids(self, stmt: Select[tuple[str]]) -> list[str]:
        with connect_read() as c:
            return [str(fila[0]) for fila in c.execute(*compile_query(stmt)).fetchall()]

    def _filas_de_lista[Fila: Mapping[str, object]](
        self,
        fila: type[Fila],
        otras: Sequence[Columna],
        *donde: Clausula,
        cierre: TextClause | None = None,
    ) -> list[Fila]:
        limite = licitaciones.c.fecha_limite if cierre is None else cierre
        stmt = (
            select(
                *(limite if c is licitaciones.c.fecha_limite else c for c in _columnas_resumen()),
                *(licitaciones.c[nombre] for nombre in _SOLO_EN_PLAZO),
                *otras,
            )
            .where(and_(*donde))
            .order_by(_nucleo("fecha_limite"), licitaciones.c.id_externo)
        )
        sql, params = compile_query(stmt)
        with connect_read() as c:
            return typed_rows(fila, rows_to_dicts(c.execute(sql, params)))

    def count_cursor(self, filtros: FiltrosLicitacion | None = None) -> int:
        """``COUNT(*)`` del universo que recorre :meth:`list_cursor` con esos filtros.

        Mismo constructor de cláusulas (:meth:`_base_filters`), así que el total
        y las páginas miden lo mismo. Sin filtros, la API sirve el que contó la
        ingesta (``services.licitaciones.TOTAL_LISTADO``). Lo pide el listado por cursor sólo
        con ``with_total=true``: el cursor existe para no pagar este conteo en
        cada página, y quien lo quiere lo pide una vez.
        """
        donde = and_(*self._base_filters(filtros))
        sql, params = compile_query(select(func.count()).select_from(licitaciones).where(donde))
        with connect_read() as c:
            row = c.execute(sql, params).fetchone()
        return int(row[0]) if row else 0
