"""Búsquedas sobre ``licitaciones``: avanzada, FTS y la de ``/ask``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Text,
    UnaryExpression,
    and_,
    cast,
    func,
    literal_column,
    or_,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, array

from db.database import connect_read
from db.models import licitaciones
from db.repositories.base import dia_siguiente, rows_to_dicts
from db.repositories.licitaciones.filas import LicitacionBusquedaRow
from db.repositories.licitaciones.filtros import (
    _DATE_RE,
    _SIN_REPUBLICACIONES,
    _UNIVERSO_PRODUCTO,
    Clausula,
    _columnas_resumen,
    _nucleo,
    _orden,
    _plegado,
    tecnologia_en_csv,
)
from db.repositories.licitaciones.listado import pagina
from db.sql_fragments import (
    escape_like,
    fecha_valida_sql,
    tecnologia_tokens_sql,
)
from db.terminos_busqueda import (
    a_core,
    alguno_de,
    patron_literal,
    terminos_de,
    texto_libre_sql,
)
from shared.estados import abierta_core

if TYPE_CHECKING:
    from db.repositories.investigador import Ambito


def _orden_busqueda(sort: str | None) -> UnaryExpression[object]:
    """Los órdenes del listado y dos que solo ofrece la búsqueda.

    Esos dos van con ``NULLS LAST``: en Postgres un ``DESC`` a secas abre con las
    filas sin importe.
    """
    if sort == "fecha_limite":
        return _nucleo("fecha_limite").asc().nulls_last()
    if sort == "importe_mayor":
        return _nucleo("importe").desc().nulls_last()
    return _orden(sort)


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
        como_listado: bool = False,
        excluir_agregadas: bool = False,
        por_relevancia: bool = False,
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
        ``incluir_ml_tecnologia``, ``como_listado``, ``excluir_agregadas`` y
        ``por_relevancia``). ``como_listado`` esconde lo que el listado esconde: las
        republicaciones y lo que no es del universo del producto, como los avisos
        retirados. ``cpv`` casa por prefijo y ``organo`` por subcadena plegada, como en el
        listado. ``q`` casa con ``texto_libre_sql``, el criterio del listado;
        ``por_relevancia`` solo cambia el orden, cuando no se pide ``sort``.
        """
        order = _orden_busqueda(sort)
        base_clauses: list[Clausula] = []
        if solo_con_tecnologia:
            base_clauses.append(
                and_(
                    licitaciones.c.tecnologia.isnot(None),
                    licitaciones.c.tecnologia != "",
                )
            )
        if como_listado:
            base_clauses += [_SIN_REPUBLICACIONES, _UNIVERSO_PRODUCTO]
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
            base_clauses.append(text(fecha_valida_sql("fecha_limite", "licitaciones")))
        if cierre_desde:
            base_clauses.append(_nucleo("fecha_limite") >= cierre_desde)
        if cierre_hasta:
            base_clauses.append(_nucleo("fecha_limite") < dia_siguiente(cierre_hasta))
        if organo:
            base_clauses.append(
                _plegado(licitaciones.c.organo_contratacion).like(patron_literal(organo))
            )
        if cpv:
            base_clauses.append(
                or_(*[licitaciones.c.cpv.like(f"{escape_like(codigo)}%") for codigo in cpv])
            )

        # El id desempata: muchas filas comparten fecha, y sin él dos páginas podían solaparse.
        orden = [order, licitaciones.c.id_externo]
        if texto_q := q.strip() if q else "":
            base_clauses.append(a_core(*texto_libre_sql("licitaciones", texto_q)))
            if por_relevancia and not sort:
                tsq = func.websearch_to_tsquery("spanish", alguno_de(terminos_de(texto_q)))
                puntos = func.ts_rank_cd(literal_column("licitaciones.search_vector"), tsq)
                orden.insert(0, puntos.desc().nulls_last())
        return pagina(
            LicitacionBusquedaRow,
            [*_columnas_resumen(), licitaciones.c.importe_tipo],
            base_clauses,
            *orden,
            limit=limit,
            offset=offset,
            with_total=with_total,
        )

    def search_fts_docs(
        self, query: str, *, limit: int = 20, ambito: Ambito | None = None
    ) -> list[dict[str, Any]]:
        """Búsqueda por ``search_vector`` con metadatos completos (para el MCP y el RAG)."""
        clausulas, valores = ambito.sql("l") if ambito is not None else ([], [])
        en_ambito = "".join(f"AND {clausula} " for clausula in clausulas)
        cols = (
            "l.id_externo, l.titulo, l.organo_contratacion, l.importe, "
            "l.descripcion, l.url, l.fecha_publicacion, l.ccaa, l.estado, l.tecnologia"
        )
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {cols} FROM licitaciones l "
                "WHERE l.search_vector @@ websearch_to_tsquery('spanish', %s) "
                f"{en_ambito}"
                "ORDER BY ts_rank_cd(l.search_vector, websearch_to_tsquery('spanish', %s)) DESC "
                "LIMIT %s",
                (query, *valores, query, limit),
            )
            return rows_to_dicts(cur)
