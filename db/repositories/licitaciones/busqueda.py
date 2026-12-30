"""Búsquedas sobre ``licitaciones``: avanzada, FTS y la de ``/ask``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Select,
    Text,
    TextClause,
    UnaryExpression,
    and_,
    cast,
    func,
    literal_column,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, array

from db.database import connect_read
from db.models import compile_query, licitaciones
from db.repositories.base import ambito_busqueda_sql, rows_to_dicts, typed_rows
from db.repositories.licitaciones.filas import LicitacionBusquedaRow
from db.repositories.licitaciones.filtros import (
    _DATE_RE,
    _DEFAULT_ORDER,
    _SORT_MAP,
    _SUMMARY_COLS,
    _dia_siguiente,
    _iso_guard,
    _plegado,
    tecnologia_en_csv,
)
from db.sql_fragments import escape_like, exclude_duplicados_sql, tecnologia_tokens_sql
from db.terminos_busqueda import a_core, plegar, texto_libre_sql
from shared.estados import abierta_core

#: Los órdenes del listado y dos que solo ofrece la búsqueda. Van con
#: ``NULLS LAST``: en Postgres un ``DESC`` a secas abre con las filas sin importe.
_ORDENES_BUSQUEDA: dict[str, UnaryExpression[object]] = {
    **_SORT_MAP,
    "fecha_limite": licitaciones.c.fecha_limite.asc().nulls_last(),
    "importe_mayor": licitaciones.c.importe.desc().nulls_last(),
}


class BusquedaMixin:
    """Búsquedas de texto y avanzada."""

    def search_advanced(
        self,
        *,
        q: str | None = None,
        estado: list[str] | None = None,
        ccaa: list[str] | None = None,
        tecnologia: list[str] | None = None,
        importe_min: float | None = None,
        importe_max: float | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        sort: str | None = None,
        limit: int = 50,
        offset: int = 0,
        with_total: bool = True,
        solo_con_tecnologia: bool = True,
        incluir_ml_tecnologia: bool = False,
        excluir_duplicados: bool = False,
        excluir_agregadas: bool = False,
        usar_fts: bool = False,
        solo_abiertas: bool = False,
        cierre_desde: str | None = None,
        cierre_hasta: str | None = None,
        organo: str | None = None,
        cpv: list[str] | None = None,
    ) -> tuple[list[LicitacionBusquedaRow], int]:
        """Búsqueda avanzada con criterios complejos (multi-valor, rangos de importe).

        Extiende ``list_paginated`` con soporte para listas de estado/ccaa
        (``IN``) y rangos de importe. ``tecnologia`` casa contra el CSV de
        códigos de cada fila, igual que en el resto del producto (ver
        :func:`tecnologia_en_csv`). Usada por POST /licitaciones/search (con
        sus valores por defecto intactos) y por la tool MCP
        ``buscar_licitaciones`` (que desactiva ``solo_con_tecnologia`` y activa
        ``incluir_ml_tecnologia``, ``excluir_duplicados``, ``excluir_agregadas``
        y ``usar_fts``). ``cpv`` casa por prefijo y ``organo`` por subcadena
        plegada, como en el listado.
        """
        order = _ORDENES_BUSQUEDA.get(sort or "", _DEFAULT_ORDER)
        base_clauses: list[ColumnElement[bool] | TextClause] = []
        if solo_con_tecnologia:
            base_clauses.append(
                and_(
                    licitaciones.c.tecnologia.isnot(None),
                    licitaciones.c.tecnologia != "",
                )
            )
        if excluir_duplicados:
            base_clauses.append(text(exclude_duplicados_sql("licitaciones.id_externo")))
        if estado:
            base_clauses.append(licitaciones.c.estado.in_(estado))
        elif excluir_agregadas:
            base_clauses.append(
                or_(licitaciones.c.estado.is_(None), licitaciones.c.estado != "AGR")
            )
        if ccaa:
            base_clauses.append(licitaciones.c.ccaa.in_(ccaa))
        if tecnologia:
            por_kw = tecnologia_en_csv(list(tecnologia))
            if incluir_ml_tecnologia:
                ml_tokens = literal_column(
                    tecnologia_tokens_sql("licitaciones.ml_tecnologias"), ARRAY(Text)
                )
                base_clauses.append(
                    or_(por_kw, ml_tokens.op("&&")(cast(array(list(tecnologia)), ARRAY(Text))))
                )
            else:
                base_clauses.append(por_kw)
        if importe_min is not None:
            base_clauses.append(licitaciones.c.importe >= importe_min)
        if importe_max is not None:
            # Un 0 es «no informado» (`db.sql_fragments.importe_hasta_sql`).
            base_clauses.extend([licitaciones.c.importe > 0, licitaciones.c.importe <= importe_max])
        if fecha_desde and _DATE_RE.match(fecha_desde):
            base_clauses.append(licitaciones.c.fecha_publicacion >= fecha_desde)
        if fecha_hasta and _DATE_RE.match(fecha_hasta):
            base_clauses.append(licitaciones.c.fecha_publicacion <= fecha_hasta)
        if solo_abiertas:
            base_clauses.append(abierta_core(licitaciones.c.estado))
        if cierre_desde or cierre_hasta:
            base_clauses.append(_iso_guard(licitaciones.c.fecha_limite))
        if cierre_desde:
            base_clauses.append(licitaciones.c.fecha_limite >= cierre_desde)
        if cierre_hasta:
            base_clauses.append(licitaciones.c.fecha_limite < _dia_siguiente(cierre_hasta))
        if organo:
            base_clauses.append(
                _plegado(licitaciones.c.organo_contratacion).like(
                    f"%{escape_like(plegar(organo))}%"
                )
            )
        if cpv:
            base_clauses.append(
                or_(*[licitaciones.c.cpv.like(f"{escape_like(codigo)}%") for codigo in cpv])
            )

        def _ejecutar(
            clauses: list[ColumnElement[bool] | TextClause], orden: ColumnElement[object]
        ) -> tuple[list[LicitacionBusquedaRow], int]:
            base: Select[tuple[object, ...]] = select(
                *_SUMMARY_COLS, licitaciones.c.importe_tipo
            ).select_from(licitaciones)
            if clauses:
                base = base.where(and_(*clauses))
            count_stmt = select(func.count()).select_from(base.subquery())
            # El id desempata: muchas filas comparten fecha, y sin él dos páginas podían solaparse.
            data_stmt = base.order_by(orden, licitaciones.c.id_externo).limit(limit).offset(offset)
            count_sql, count_params = compile_query(count_stmt)
            data_sql, data_params = compile_query(data_stmt)
            with connect_read() as c:
                total = -1
                if with_total:
                    row = c.execute(count_sql, count_params).fetchone()
                    total = int(row[0]) if row else 0
                items = typed_rows(
                    LicitacionBusquedaRow, rows_to_dicts(c.execute(data_sql, data_params))
                )
            return items, total

        texto_q = q.strip() if q else ""
        if texto_q and usar_fts:
            tsq = func.websearch_to_tsquery("spanish", texto_q)
            fts_clause = literal_column("licitaciones.search_vector").op("@@")(tsq)
            fts_order = (
                order
                if sort
                else func.ts_rank_cd(literal_column("licitaciones.search_vector"), tsq).desc()
            )
            items, total = _ejecutar([*base_clauses, fts_clause], fts_order)
            if total > 0 or (not with_total and items):
                return items, total

        clauses = list(base_clauses)
        if texto_q:
            clauses.append(a_core(*texto_libre_sql("licitaciones", texto_q)))
        return _ejecutar(clauses, order)

    def search_fts_docs(
        self,
        query: str,
        *,
        ccaa: str | Sequence[str] | None = None,
        tecnologia: str | Sequence[str] | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Búsqueda por ``search_vector`` con metadatos completos (para RAG endpoint).

        Los filtros son los de :func:`ambito_busqueda_sql`, los mismos que
        aplica la fusión híbrida.
        """
        ambito, valores = ambito_busqueda_sql(
            "l", ccaa=ccaa, tecnologia=tecnologia, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
        )
        where = " AND ".join(["l.search_vector @@ websearch_to_tsquery('spanish', %s)", *ambito])
        cols = (
            "l.id_externo, l.titulo, l.organo_contratacion, l.importe, "
            "l.descripcion, l.url, l.fecha_publicacion, l.ccaa, l.estado, l.tecnologia"
        )
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {cols} FROM licitaciones l "
                f"WHERE {where} "
                "ORDER BY ts_rank_cd(l.search_vector, websearch_to_tsquery('spanish', %s)) DESC "
                "LIMIT %s",
                [query, *valores, query, limit],
            )
            return rows_to_dicts(cur)
