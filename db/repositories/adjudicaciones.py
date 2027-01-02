"""Repository para adjudicaciones."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, TypedDict

from db.database import connect_read
from db.repositories.aggregates import LicitacionesFilters, where_de_organo
from db.repositories.base import count_where, csv_values, rows_to_dicts, typed_rows
from db.sql_fragments import (
    PRESUPUESTO_DE_LA_BAJA_SQL,
    dias_hasta_adjudicar_sql,
    en_prorroga_sql,
    escape_like,
    exclude_duplicados_sql,
    exclude_ted_pendiente_sql,
    excluir_contratos_menores_sql,
    fecha_fin_sql,
    fecha_sql,
    instante_sql,
    iso_guard,
    organo_normalizado_sql,
    tecnologia_en_csv_sql,
    universo_competencia_sql,
)
from shared.dates import hoy_peninsular

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ── Formas de fila ──────────────────────────────────────────────────────────
# Tipos de ``adjudicaciones`` (``db/models.py``): ``nombre``, ``licitacion_id`` y
# ``fecha_extraccion`` son ``NOT NULL``; los importes son ``double precision``
# (v156) → ``float``; ``es_pyme`` y ``n_ofertas_recibidas`` son ``INTEGER``.
# ``COUNT`` → ``int`` y ``COALESCE(SUM(double), 0)`` → ``float``. Las consultas
# que alimentan un DataFrame con columnas de varias tablas
# (``load_for_competitors``) siguen como ``dict[str, Any]``: su forma la fija
# pandas, no un DTO.


class AdjudicacionRetencionRow(TypedDict):
    """Un contrato adjudicado del histórico de retención (:meth:`load_para_retencion`)."""

    licitacion_id: str
    empresa_id: int | None
    nombre: str
    fecha_adjudicacion: str | None
    importe_adjudicado: float | None
    organo: str | None
    cpv: str | None
    ccaa: str | None
    importe: float | None
    titulo: str | None
    fecha_fin_efectiva: str | None
    #: Ya acabó, pero su prórroga puede seguir viva hoy.
    en_prorroga: bool


class AdjudicacionFichaRow(TypedDict):
    """Un adjudicatario de la ficha (:meth:`AdjudicacionRepository.list_for_licitacion`)."""

    id: int
    licitacion_id: str
    nombre: str
    nif: str | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    n_ofertas_recibidas: int | None
    lote_id: int | None
    result_code: str | None
    lote_numero: str | None
    lote_titulo: str | None


class AdjudicacionResumenRow(TypedDict):
    """Una fila del listado paginado (``_SUMMARY_COLS``)."""

    id: int
    licitacion_id: str
    nombre: str
    nif: str | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    ccaa: str | None
    es_pyme: int | None
    n_ofertas_recibidas: int | None


class UteKpis(TypedDict):
    """Los KPIs UTE frente a individual de :meth:`AdjudicacionRepository.ute_kpis`."""

    total_ute: int
    importe_ute: float
    total_individual: int
    importe_individual: float
    empresas_distintas: int


class NombreConteoImporteRow(TypedDict):
    """``{nombre, count, importe}``: ranking de adjudicatarios por nº de adjudicaciones."""

    nombre: str
    count: int
    importe: float


class NombreImporteRow(TypedDict):
    """``{nombre, empresa_id, importe}``: ranking de adjudicatarios por importe."""

    nombre: str
    empresa_id: int | None
    importe: float


class UteEvolucionRow(TypedDict):
    """Un mes (``YYYY-MM``) de la serie de adjudicaciones UTE."""

    period: str
    contratos: int
    importe: float


class UteFilaRow(TypedDict):
    """Una fila UTE para el grafo de co-licitación."""

    nombre: str
    importe_adjudicado: float | None
    #: Para el corte por día del tope de lectura (``load_ute_rows``).
    fecha_adjudicacion: str | None


class MejorAdjudicacionRow(TypedDict):
    """La adjudicación de mayor importe de una licitación del órgano."""

    licitacion_id: str
    nombre: str
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    #: El presupuesto contra el que se mide su baja; nulo si no se puede comparar.
    importe_licitacion: float | None


class AdjudicacionDeExpedienteRow(TypedDict):
    """Cómo se adjudicó un expediente entero (:meth:`AdjudicacionRepository.de_expedientes`)."""

    licitacion_id: str
    adjudicatarios: list[str]
    importe_adjudicado: float | None
    #: La última, si los lotes se adjudicaron en días distintos.
    fecha_adjudicacion: str | None
    #: Las del lote que más recibió: sumar las de todos contaría varias veces a la misma empresa.
    n_ofertas: int | None
    #: ``None`` si la fuente no lo dice.
    pyme: bool | None


class LeadTimeOrgano(TypedDict):
    """Percentiles del lead-time de un órgano, en días."""

    n: int
    p25: float
    p50: float
    p75: float


class CompletitudFuenteRow(TypedDict):
    """Cobertura de los campos de adjudicación de una fuente."""

    fuente: str
    filas: int
    con_n_ofertas: int
    con_oferta_minima: int
    con_oferta_maxima: int
    con_es_pyme: int


#: Techo de filas de :meth:`AdjudicacionRepository.load_for_competitors`.
#:
#: La consulta une cinco tablas y su resultado se materializa como DataFrame
#: **en el proceso HTTP** (la resolución de identidad por union-find y las 16
#: agregaciones de ``services/analytics/competitors.py`` no son reducibles a un
#: ``GROUP BY``). Sin techo, una petición sin filtros pedía el histórico entero
#: de adjudicaciones: es el patrón exacto del OOM de julio que documenta
#: ``services/_data_cache.py``, y el único motivo por el que no se ha repetido
#: es que los filtros por defecto de la pantalla acotan por fecha.
#:
#: 5.000 filas es lo que hace falta para que un ranking de 20 competidores con
#: su cuota, su HHI y su desglose por CCAA sea estable; por encima de eso se
#: está pagando memoria por decimales. Cuando el corte muerde, el servicio lo
#: **declara** en su resultado (``truncado``) en vez de presentar el recorte
#: como si fuera el universo.
LIMITE_COMPETIDORES = 5000

_SUMMARY_COLS = (
    "id, licitacion_id, nombre, nif, importe_adjudicado, "
    "fecha_adjudicacion, ccaa, es_pyme, n_ofertas_recibidas"
)

# Identidad de empresa para los grafos órgano↔empresa (ADR-023): nombre
# canónico del maestro si existe y no está en blanco, si no el nombre raw del
# adjudicatario — la misma regla que aplicaba `_prepare_df` en
# services/analytics/red_organo_empresa.py sobre `empresa_nombre_master`.
_EMPRESA_KEY_SQL = (
    "COALESCE(CASE WHEN trim(e.nombre_canonico) != '' THEN e.nombre_canonico END, a.nombre)"
)

_GRAPH_FROM = (
    "FROM adjudicaciones a "
    "LEFT JOIN licitaciones l ON l.id_externo = a.licitacion_id "
    "LEFT JOIN empresas e ON e.empresa_id = a.empresa_id "
)


def _adj_filter_conditions(
    *,
    ccaa_filter: tuple[str, ...] | None,
    fecha_desde: str | None,
    fecha_hasta: str | None,
) -> tuple[list[str], list[Any]]:
    """Condiciones de filtro comunes de las consultas UTE (sobre el alias ``a``).

    La exclusión de duplicados cross-fuente va **sembrada**, no como filtro
    opcional: las cuatro consultas que usan este helper (``ute_kpis``,
    ``ute_top_miembros``, ``ute_evolucion``, ``load_ute_rows``) son agregaciones,
    y una UTE cuyo contrato entra por PSCP y por PLACSP contaba dos veces en los
    KPIs, en el ranking y en la serie mensual. Sembrarla aquí en vez de repetirla
    en cada query hace imposible olvidarla al añadir la quinta.

    Los contratos menores también quedan fuera, por la misma razón que en
    :meth:`AdjudicacionRepository.load_for_competitors`.

    Ningún fragmento sembrado lleva placeholders (son constantes), así que no
    desalinean ``params`` con los ``%s`` de los filtros que vienen detrás.
    """
    conditions: list[str] = [
        exclude_duplicados_sql("a.licitacion_id"),
        excluir_contratos_menores_sql("a.licitacion_id"),
    ]
    params: list[object] = []
    if ccaa_filter:
        placeholders = ",".join("%s" for _ in ccaa_filter)
        conditions.append(f"a.ccaa IN ({placeholders})")
        params.extend(ccaa_filter)
    if fecha_desde and _DATE_RE.match(fecha_desde):
        conditions.append("a.fecha_adjudicacion >= %s")
        params.append(fecha_desde)
    if fecha_hasta and _DATE_RE.match(fecha_hasta):
        conditions.append("a.fecha_adjudicacion <= %s")
        params.append(fecha_hasta)
    return conditions, params


class AdjudicacionRepository:
    def list_for_licitacion(self, licitacion_id: str) -> list[AdjudicacionFichaRow]:
        """Adjudicatarios de un expediente, tal como los publicó la fuente.

        Es lo que la ficha de una oportunidad necesita para proponer su cierre:
        quién se lo llevó, por cuánto y con cuántas ofertas, lote a lote. Sin
        agregar ni resolver a empresa canónica —para cerrar un pursuit basta el
        nombre publicado, y resolverlo aquí acoplaría la ficha al maestro de
        empresas que la cola de revisión todavía puede estar corrigiendo.

        ``lote_numero`` y ``lote_titulo`` salen del ``LEFT JOIN`` con ``lotes``:
        son lo que la ficha del expediente enseña, porque ``lote_id`` se
        renumera en cada re-ingesta y fuera de esta consulta no identifica nada.
        La ficha de la oportunidad sigue usando ``lote_id``, que le basta para
        agrupar.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT a.id, a.licitacion_id, a.nombre, a.nif, a.importe_adjudicado, "
                "a.fecha_adjudicacion, a.n_ofertas_recibidas, a.lote_id, a.result_code, "
                "lo.numero AS lote_numero, lo.titulo AS lote_titulo "
                "FROM adjudicaciones a "
                "LEFT JOIN lotes lo ON lo.id = a.lote_id "
                "WHERE a.licitacion_id = %s "
                "ORDER BY a.lote_id NULLS FIRST, a.importe_adjudicado DESC NULLS LAST, a.id",
                (licitacion_id,),
            )
            return typed_rows(AdjudicacionFichaRow, rows_to_dicts(cur))

    def list_paginated(
        self,
        *,
        licitacion_id: str | None = None,
        ccaa: str | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        limit: int = 50,
        offset: int = 0,
        with_total: bool = True,
    ) -> tuple[list[AdjudicacionResumenRow], int]:
        conditions: list[str] = []
        params: list[object] = []

        if licitacion_id:
            conditions.append("licitacion_id = %s")
            params.append(licitacion_id)
        if ccaa:
            conditions.append("ccaa = %s")
            params.append(ccaa)
        if fecha_desde and _DATE_RE.match(fecha_desde):
            conditions.append("fecha_adjudicacion >= %s")
            params.append(fecha_desde)
        if fecha_hasta and _DATE_RE.match(fecha_hasta):
            conditions.append("fecha_adjudicacion <= %s")
            params.append(fecha_hasta)

        where = " AND ".join(conditions)
        with connect_read() as c:
            total = count_where(c, "adjudicaciones", where, tuple(params)) if with_total else -1
            sql = "SELECT " + _SUMMARY_COLS + " FROM adjudicaciones"
            if where:
                sql += " WHERE " + where
            # Con desempate: muchas filas comparten día y, sin él, las páginas
            # por OFFSET repiten o se saltan filas. Sin `NULLS LAST` a
            # propósito: `idx_adj_fecha` recorrido hacia atrás da este orden.
            sql += " ORDER BY fecha_adjudicacion DESC, id DESC LIMIT %s OFFSET %s"
            params.extend([limit, offset])
            items = typed_rows(AdjudicacionResumenRow, rows_to_dicts(c.execute(sql, tuple(params))))

        return items, total

    # ── Columnas usadas por services/analytics/competitors.py ────────────
    _COMPETITOR_COLS = (
        "a.licitacion_id, a.nombre, a.nif, a.empresa_id, a.es_pyme, "
        "a.importe_adjudicado, a.fecha_adjudicacion, l.ccaa, a.n_ofertas_recibidas, "
        "l.organo_contratacion, l.tecnologia, l.estado, l.importe AS importe_licitacion, "
        # `cpv` y `titulo` los necesita el ranking de socios (F3.3) para acotar
        # el segmento. Son dos columnas de la misma fila ya unida: traerlas aquí
        # evita una segunda consulta, y los demás consumidores las ignoran.
        "l.cpv, l.titulo, "
        f"{PRESUPUESTO_DE_LA_BAJA_SQL} AS presupuesto_efectivo, "
        "e.nombre_canonico AS empresa_nombre_master, "
        "e.nif_canonico AS empresa_nif_master, "
        "e.grupo_id AS empresa_grupo_id, "
        "g.nombre AS empresa_grupo_master"
    )

    def load_for_competitors(
        self,
        *,
        ccaa: str | None = None,
        tecnologia: str | None = None,
        estado: str | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        importe_min: float | None = None,
        cpv_prefijo: str | None = None,
        limit: int = LIMITE_COMPETIDORES,
    ) -> list[dict[str, Any]]:
        """Carga la proyección/filtro necesarios para ``services.analytics.competitors``.

        ``cpv_prefijo`` acota por CPV **antes** del ``LIMIT``: el buscador de
        socios lo pide por segmento, y filtrarlo en pandas dejaba el segmento en
        lo que cupiera de las ``limit`` adjudicaciones más recientes de todos.

        Unión adjudicaciones + licitaciones + maestro de empresas, con solo
        las columnas que consume la resolución de identidad + las 16
        agregaciones posteriores (no ``a.*``) y los 4 filtros (``tecnologia``,
        ``estado``, rango de fechas, ``importe_min`` sobre
        ``importe_licitacion``) en el ``WHERE``. La resolución de identidad
        (union-find sobre NIF/nombre normalizados) y las agregaciones siguen
        en pandas — no son reducibles a un ``GROUP BY`` plano.

        ``limit`` acota en **SQL** (ver :data:`LIMITE_COMPETIDORES`), no en
        pandas: recortar después de traer las filas no evita el pico de memoria,
        que es lo que había que evitar. El ``ORDER BY`` que lo acompaña es
        estable —fecha de adjudicación descendente y, como desempate, la clave
        primaria— porque un ``LIMIT`` sin orden total devuelve filas distintas
        entre ejecuciones y el ranking de competidores cambiaría solo.

        Devolver exactamente ``limit`` filas es la señal de que el corte mordió:
        el servicio la lee así y lo declara en su resultado.
        """
        # Dedupe cross-fuente: NO es opcional. Sin esta condición un contrato
        # publicado a la vez en PSCP y PLACSP cuenta dos veces en la cuota de
        # mercado y en el HHI que calcula `services/analytics/competitors.py`,
        # que tampoco deduplica aguas abajo. Va sobre `a.licitacion_id` y no
        # sobre `l.id_externo` porque el JOIN con licitaciones es LEFT: con la
        # columna de la derecha, una fila huérfana daría NULL y `NULL NOT IN`
        # la descartaría en silencio.
        # Los contratos menores tampoco: no compiten con una licitación abierta
        # y en volumen dominarían el recuento de adjudicaciones del ranking.
        conditions: list[str] = [
            exclude_duplicados_sql("a.licitacion_id"),
            universo_competencia_sql(),
        ]
        params: list[object] = []
        ccaas = csv_values(ccaa)
        if ccaas:
            # La del contrato: `a.ccaa` es la sede de quien lo gana.
            conditions.append("l.ccaa IN (" + ", ".join("%s" for _ in ccaas) + ")")
            params.extend(ccaas)
        tecnologias = csv_values(tecnologia)
        if tecnologias:
            # Explode del CSV y no igualdad: `l.tecnologia` guarda
            # ``"SAP,SALESFORCE"``, así que la igualdad escondía los
            # expedientes multi-tecnología. El listado y los agregados ya
            # explotaban; aquí no, de modo que la cuota de mercado de SAP se
            # calculaba sobre un universo más pequeño que el que la pantalla de
            # al lado decía estar mirando.
            conditions.append(tecnologia_en_csv_sql("l.tecnologia", n=len(tecnologias)))
            params.extend(tecnologias)
        estados = csv_values(estado)
        if estados:
            conditions.append("l.estado IN (" + ", ".join("%s" for _ in estados) + ")")
            params.extend(estados)
        if fecha_desde and _DATE_RE.match(fecha_desde):
            conditions.append("a.fecha_adjudicacion >= %s")
            params.append(fecha_desde)
        if fecha_hasta and _DATE_RE.match(fecha_hasta):
            conditions.append("a.fecha_adjudicacion <= %s")
            params.append(fecha_hasta)
        if importe_min is not None:
            conditions.append("l.importe >= %s")
            params.append(importe_min)
        if cpv_prefijo:
            conditions.append("l.cpv LIKE %s")
            params.append(f"{escape_like(cpv_prefijo)}%")
        # Primero se eligen las más recientes por su clave y después se les unen
        # las columnas anchas: ordenar la fila completa de todas no cabía en
        # `work_mem` y se iba a disco para quedarse con `limit`.
        sql = (
            "WITH recientes AS MATERIALIZED ("
            "SELECT a.id, a.fecha_adjudicacion FROM adjudicaciones a "
            "LEFT JOIN licitaciones l ON l.id_externo = a.licitacion_id "
            "WHERE " + " AND ".join(conditions) + " "
            "ORDER BY a.fecha_adjudicacion DESC NULLS LAST, a.id DESC LIMIT %s) "
            "SELECT " + self._COMPETITOR_COLS + " "
            "FROM recientes r "
            "JOIN adjudicaciones a ON a.id = r.id "
            "LEFT JOIN licitaciones l ON l.id_externo = a.licitacion_id "
            "LEFT JOIN lotes lo ON lo.id = a.lote_id "
            "LEFT JOIN empresas e ON e.empresa_id = a.empresa_id "
            "LEFT JOIN grupos_empresariales g ON g.grupo_id = e.grupo_id "
            "ORDER BY r.fecha_adjudicacion DESC NULLS LAST, r.id DESC"
        )
        with connect_read() as c:
            return rows_to_dicts(c.execute(sql, [*params, max(1, int(limit))]))

    # ── Analítica UTE (ADR-023) ──────────────────────────────────────────
    #
    # El patrón regex que define «es UTE» lo pone el servicio llamador (es su
    # regla de negocio); aquí solo se aplica con `~*` (case-insensitive) sobre
    # el nombre raw del adjudicatario. `COALESCE(…, FALSE)` porque un nombre
    # NULL debe contar como no-UTE (paridad con `str.contains(na=False)`).

    def ute_kpis(
        self,
        *,
        pattern: str,
        ccaa_filter: tuple[str, ...] | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
    ) -> UteKpis:
        """Conteos/importes UTE vs individual + nº de nombres UTE distintos."""
        conditions, params = _adj_filter_conditions(
            ccaa_filter=ccaa_filter, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
        )
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        sql = (
            "SELECT COUNT(*) FILTER (WHERE es_ute) AS total_ute, "
            "       COALESCE(SUM(importe_adjudicado) FILTER (WHERE es_ute), 0) AS importe_ute, "
            "       COUNT(*) FILTER (WHERE NOT es_ute) AS total_individual, "
            "       COALESCE(SUM(importe_adjudicado) FILTER (WHERE NOT es_ute), 0) "
            "           AS importe_individual, "
            "       COUNT(DISTINCT nombre) FILTER (WHERE es_ute) AS empresas_distintas "
            "FROM (SELECT a.nombre, a.importe_adjudicado, "
            "             COALESCE(a.nombre ~* %s, FALSE) AS es_ute "
            f"      FROM adjudicaciones a{where}) t"
        )
        with connect_read() as c:
            row = c.execute(sql, [pattern, *params]).fetchone()
        if row is None:  # pragma: no cover - un SELECT agregado siempre trae fila
            return {
                "total_ute": 0,
                "importe_ute": 0.0,
                "total_individual": 0,
                "importe_individual": 0.0,
                "empresas_distintas": 0,
            }
        return {
            "total_ute": int(row[0] or 0),
            "importe_ute": float(row[1] or 0),
            "total_individual": int(row[2] or 0),
            "importe_individual": float(row[3] or 0),
            "empresas_distintas": int(row[4] or 0),
        }

    def ute_top_miembros(
        self,
        *,
        pattern: str,
        ccaa_filter: tuple[str, ...] | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        limit: int = 20,
    ) -> list[NombreConteoImporteRow]:
        """Ranking de nombres UTE por nº de adjudicaciones (nombre completo)."""
        conditions, params = _adj_filter_conditions(
            ccaa_filter=ccaa_filter, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
        )
        where = " AND ".join(["COALESCE(a.nombre ~* %s, FALSE)", *conditions])
        sql = (
            "SELECT a.nombre AS nombre, COUNT(*) AS count, "
            "       COALESCE(SUM(a.importe_adjudicado), 0) AS importe "
            f"FROM adjudicaciones a WHERE {where} "
            "GROUP BY a.nombre ORDER BY count DESC, importe DESC, nombre LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(
                NombreConteoImporteRow, rows_to_dicts(c.execute(sql, [pattern, *params, limit]))
            )

    def ute_evolucion(
        self,
        *,
        pattern: str,
        ccaa_filter: tuple[str, ...] | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
    ) -> list[UteEvolucionRow]:
        """Serie mensual (period YYYY-MM) de adjudicaciones UTE.

        El guard sargable ``>= '1900' AND < '3000'`` descarta fechas no-ISO
        (paridad con el ``dropna`` tras ``to_datetime(errors="coerce")``). Lo
        emite ``db.sql_fragments.iso_guard``, que es de donde salen las otras
        tres copias del mismo rango en el repositorio.
        """
        conditions, params = _adj_filter_conditions(
            ccaa_filter=ccaa_filter, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
        )
        where = " AND ".join(
            [
                "COALESCE(a.nombre ~* %s, FALSE)",
                iso_guard("a.fecha_adjudicacion"),
                *conditions,
            ]
        )
        sql = (
            "SELECT substr(a.fecha_adjudicacion, 1, 7) AS period, "
            "       COUNT(*) AS contratos, "
            "       COALESCE(SUM(a.importe_adjudicado), 0) AS importe "
            f"FROM adjudicaciones a WHERE {where} "
            "GROUP BY period ORDER BY period"
        )
        with connect_read() as c:
            return typed_rows(UteEvolucionRow, rows_to_dicts(c.execute(sql, [pattern, *params])))

    def load_ute_rows(
        self,
        *,
        pattern: str,
        ccaa_filter: tuple[str, ...] | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        limite: int,
    ) -> list[UteFilaRow]:
        """Las ``limite`` filas UTE más recientes, para el grafo de co-licitación.

        El parseo de miembros de una UTE (``parse_ute_members``) es Python, así
        que no hay agregado SQL que lo sustituya: la lectura lleva tope y quien
        llama declara el corte (ADR-026, camino 2). Más recientes primero, con
        las sin fecha al final; ``a.id`` desempata para que la lectura sea
        estable.
        """
        conditions, params = _adj_filter_conditions(
            ccaa_filter=ccaa_filter, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
        )
        where = " AND ".join(["COALESCE(a.nombre ~* %s, FALSE)", *conditions])
        sql = (
            "SELECT a.nombre, a.importe_adjudicado, a.fecha_adjudicacion "
            f"FROM adjudicaciones a WHERE {where} "
            "ORDER BY a.fecha_adjudicacion DESC NULLS LAST, a.id LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(UteFilaRow, rows_to_dicts(c.execute(sql, [pattern, *params, limite])))

    # ── Drill-down por órgano (ADR-023) ──────────────────────────────────

    # Las tres consultas de abajo sustituyen a ``load_por_organo`` (C3.2), que
    # traía **todas** las adjudicaciones del órgano a un DataFrame para sacar
    # veinte filas, una mediana y treinta lookups. Las tres comparten el mismo
    # universo —el órgano pedido y el ámbito activo sobre la licitación
    # adjudicada (alias ``l``)—: sin ``filters``, un drill-down abierto con
    # ``tecnologia=SAP`` mostraba unos KPIs filtrados junto a un «top
    # adjudicatario» y un lead-time del histórico entero del órgano.
    # ``tests/test_organo_detail_sql_paridad.py`` compara las tres con el
    # cálculo en pandas al que sustituyen.

    def top_adjudicatarios_por_organo(
        self,
        organo: str,
        filters: LicitacionesFilters | None = None,
        *,
        limit: int = 20,
    ) -> list[NombreConteoImporteRow]:
        """``[{nombre, count, importe}]`` de un órgano, por número de adjudicaciones.

        ``nombre`` aplica la identidad maestro-canónico-o-raw (la misma que los
        grafos órgano↔empresa). Una adjudicación sin nombre no forma grupo, como
        en el ``groupby`` de pandas que sustituye. ``importe`` es la suma de lo
        adjudicado ignorando nulos (``0`` si todos lo son). A igualdad de
        adjudicaciones se desempata por nombre: dos lecturas seguidas no pueden
        devolver el ranking en distinto orden.
        """
        where, params = where_de_organo(organo, filters or LicitacionesFilters(), alias="l")
        sql = (
            "SELECT nombre, COUNT(*) AS count, COALESCE(SUM(importe_adjudicado), 0) AS importe "
            "FROM ("
            f"  SELECT {_EMPRESA_KEY_SQL} AS nombre, a.importe_adjudicado "
            f"  {_GRAPH_FROM}"
            f"  WHERE {where}"
            ") t "
            "WHERE nombre IS NOT NULL "
            "GROUP BY nombre "
            "ORDER BY COUNT(*) DESC, nombre "
            "LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(
                NombreConteoImporteRow,
                rows_to_dicts(c.execute(sql, [*params, max(1, int(limit))])),
            )

    def mayores_adjudicatarios_por_organo(
        self, organo: str, filters: LicitacionesFilters | None = None, *, limit: int = 5
    ) -> list[NombreImporteRow]:
        """``[{nombre, empresa_id, importe}]`` de un órgano, por importe adjudicado.

        No sale de reordenar :meth:`top_adjudicatarios_por_organo`: ese corta por número
        de contratos, y deja fuera a quien ganó uno solo y el mayor de todos.
        """
        where, params = where_de_organo(organo, filters or LicitacionesFilters(), alias="l")
        sql = (
            "SELECT nombre, MIN(empresa_id) AS empresa_id, SUM(importe_adjudicado) AS importe "
            "FROM ("
            f"  SELECT {_EMPRESA_KEY_SQL} AS nombre, a.empresa_id, a.importe_adjudicado "
            f"  {_GRAPH_FROM}"
            f"  WHERE {where} AND a.importe_adjudicado > 0"
            ") t "
            "WHERE nombre IS NOT NULL "
            "GROUP BY nombre "
            "ORDER BY importe DESC, nombre "
            "LIMIT %s"
        )
        with connect_read() as c:
            return typed_rows(NombreImporteRow, rows_to_dicts(c.execute(sql, [*params, limit])))

    def lead_time_mediano_por_organo(
        self, organo: str, filters: LicitacionesFilters | None = None
    ) -> float | None:
        """Mediana de días entre publicar la licitación y adjudicarla, o ``None``.

        Una observación por fila de adjudicación y sólo diferencias positivas,
        como el cálculo en pandas al que sustituye
        (:func:`~db.sql_fragments.dias_hasta_adjudicar_sql`).

        ``percentile_cont(0.5)`` es la mediana de pandas: con un número par de
        observaciones, la media de las dos centrales.
        """
        where, params = where_de_organo(organo, filters or LicitacionesFilters(), alias="l")
        sql = (
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY dias) AS mediana "
            "FROM ("
            f"  SELECT {dias_hasta_adjudicar_sql()} AS dias "
            f"  {_GRAPH_FROM}"
            f"  WHERE {where}"
            ") d "
            "WHERE dias > 0"
        )
        with connect_read() as c:
            fila = c.execute(sql, params).fetchone()
        # Un agregado sin filas devuelve una fila con NULL, no ninguna fila.
        return float(fila[0]) if fila is not None and fila[0] is not None else None

    def mejor_adjudicacion_por_licitacion(
        self,
        organo: str,
        licitacion_ids: list[str],
        filters: LicitacionesFilters | None = None,
    ) -> list[MejorAdjudicacionRow]:
        """La adjudicación de mayor importe de cada licitación pedida, dentro del órgano.

        Acotada por identidad: una fila como mucho por id de ``licitacion_ids``
        (el drill-down pide los 30 mejor puntuados). Los importes nulos van al
        final, como en el ``sort_values`` de pandas al que sustituye.
        """
        if not licitacion_ids:
            return []
        where, params = where_de_organo(organo, filters or LicitacionesFilters(), alias="l")
        sql = (
            "SELECT DISTINCT ON (a.licitacion_id) "
            f"       a.licitacion_id, {_EMPRESA_KEY_SQL} AS nombre, "
            "       a.importe_adjudicado, a.fecha_adjudicacion, "
            f"      {PRESUPUESTO_DE_LA_BAJA_SQL} AS importe_licitacion "
            f"{_GRAPH_FROM} LEFT JOIN lotes lo ON lo.id = a.lote_id "
            f"WHERE a.licitacion_id = ANY(%s) AND {where} "
            "ORDER BY a.licitacion_id, a.importe_adjudicado DESC NULLS LAST, a.id "
            "LIMIT %s"
        )
        ids = list(dict.fromkeys(licitacion_ids))
        with connect_read() as c:
            return typed_rows(
                MejorAdjudicacionRow,
                rows_to_dicts(c.execute(sql, [ids, *params, len(ids)])),
            )

    def de_expedientes(self, ids: Sequence[str]) -> dict[str, AdjudicacionDeExpedienteRow]:
        """Quién ganó cada expediente y por cuánto, con sus lotes juntos.

        Dentro de un lote, un importe repetido cuenta una vez, como en
        :func:`~db.sql_fragments.bajas_por_lote_sql`: una UTE sale con una fila por empresa y
        el mismo importe en todas. Un 0, en el importe o en las ofertas, es que no se publicó, y
        una adjudicación posterior a hoy, una errata.
        """
        if not ids:
            return {}
        # S608 no aplica: lo interpolado es una constante de código.
        sql = f"""
            WITH a AS (
                SELECT a.licitacion_id, a.lote_id, NULLIF(a.importe_adjudicado, 0) AS importe,
                       CASE WHEN substr(a.fecha_adjudicacion, 1, 10) <= %s
                            THEN a.fecha_adjudicacion END AS fecha_adjudicacion,
                       a.n_ofertas_recibidas, a.es_pyme,
                       COALESCE(e.nombre_canonico, a.nombre) AS empresa
                FROM adjudicaciones a LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
                WHERE a.licitacion_id = ANY(%s) AND {exclude_duplicados_sql("a.licitacion_id")}
            ), totales AS (
                SELECT licitacion_id, sum(importe) AS importe
                FROM (SELECT licitacion_id, sum(DISTINCT importe) AS importe
                      FROM a GROUP BY licitacion_id, lote_id) por_lote
                GROUP BY licitacion_id
            )
            SELECT a.licitacion_id, array_agg(DISTINCT a.empresa) AS adjudicatarios,
                   t.importe AS importe_adjudicado, max(a.fecha_adjudicacion) AS fecha_adjudicacion,
                   NULLIF(max(a.n_ofertas_recibidas), 0) AS n_ofertas, bool_or(a.es_pyme = 1) AS pyme
            FROM a JOIN totales t USING (licitacion_id)
            GROUP BY a.licitacion_id, t.importe
        """
        with connect_read() as c:
            filas = typed_rows(
                AdjudicacionDeExpedienteRow,
                rows_to_dicts(c.execute(sql, (hoy_peninsular().isoformat(), list(ids)))),
            )
        return {fila["licitacion_id"]: fila for fila in filas}

    # ── Etiquetado de retención (Fase 6.2) ───────────────────────────────

    def load_para_retencion(self) -> list[AdjudicacionRetencionRow]:
        """Histórico de adjudicaciones con la fecha de fin efectiva del contrato.

        Base del etiquetado de retención (``services/ml/retencion_labels.py``):
        cada fila es un contrato adjudicado, y ``fecha_fin_efectiva`` —
        calculada en SQL con la misma prioridad que usa el repository de
        renovaciones — es lo que convierte la fila en un vencimiento
        emparejable con su sucesor.

        El **orden cronológico ascendente es contractual**, no cosmético: las
        features anti-fuga toman ``previos[0]`` como el primer contrato de la
        relación órgano-empresa, así que reordenar esta consulta cambiaría en
        silencio la antigüedad calculada.

        El SQL vivía en ``services/ml/retencion_labels.py``; se movió aquí al
        sacar ese módulo del ratchet TID251 (ADR-022: todo el SQL en ``db/``).
        """
        # S608 no aplica: los fragmentos interpolados (fecha_fin_sql y las dos
        # exclusiones de duplicados) son constantes de código, sin datos de usuario.
        sql = f"""
            SELECT a.licitacion_id, a.empresa_id, a.nombre, a.fecha_adjudicacion,
                   a.importe_adjudicado, l.organo_contratacion AS organo, l.cpv,
                   l.ccaa, l.importe, l.titulo,
                   {fecha_fin_sql()} AS fecha_fin_efectiva,
                   COALESCE({en_prorroga_sql()}, FALSE) AS en_prorroga
            FROM adjudicaciones a
            JOIN licitaciones l ON l.id_externo = a.licitacion_id
            WHERE a.fecha_adjudicacion IS NOT NULL AND {exclude_duplicados_sql()}
              AND {exclude_ted_pendiente_sql()}
            ORDER BY {instante_sql("adjudicaciones", "fecha_adjudicacion", "a")} ASC
        """
        with connect_read() as c:
            return typed_rows(AdjudicacionRetencionRow, rows_to_dicts(c.execute(sql)))


#: Mínimo de adjudicaciones con lead-time medible para publicar una estimación.
#:
#: F4.4 lo fija en cinco. Por debajo, la mediana de un órgano es la anécdota de
#: cuatro expedientes y presentarla como «fecha prevista» sería inventarse una
#: precisión que el dato no tiene (ADR-014). La constante vive aquí, junto a la
#: consulta que la aplica, para que la UI y el servicio no puedan usar dos
#: mínimos distintos.
LEAD_TIME_N_MINIMO = 5

#: Ventana de observación. Dos años: menos deja fuera a órganos que licitan una
#: o dos veces al año, y más mezcla el ritmo de una ley de contratos con el de
#: la anterior.
LEAD_TIME_MESES = 24

#: La grafía del órgano sin mayúsculas ni espacios de borde, con sus acentos.
_ORGANO_PLANO_SQL = "lower(btrim(l.organo_contratacion))"


def lead_time_desde_iso() -> str:
    """Primer día de la ventana de observación, la misma en vivo y precalculada."""
    return (datetime.now(UTC) - timedelta(days=30 * LEAD_TIME_MESES)).date().isoformat()


def lead_time_por_organo(
    organos: list[str], *, desde_iso: str, n_minimo: int = LEAD_TIME_N_MINIMO
) -> dict[str, LeadTimeOrgano]:
    """``{órgano: {n, p25, p50, p75}}`` en días, sólo para los que llegan al mínimo.

    El lead-time es el hueco entre publicar y adjudicar, que es exactamente lo
    que hay que sumarle a la fecha límite para saber cuándo se resolverá algo
    que hoy está abierto. Ya se calculaba —``services/analytics/
    organo_detail.py`` lo pinta en Mercado— pero en pandas y para un solo
    órgano; aquí se hace en SQL y para muchos, porque el tablero de
    oportunidades necesita el de todos los órganos de la página a la vez.

    Los percentiles salen de ``percentile_cont``: interpola, así que con pocos
    valores da un número más estable que ``percentile_disc``. Sólo cuentan las
    diferencias **positivas**: una fecha de adjudicación anterior a la de
    publicación es un dato malo, no un lead-time de cero días.

    Un órgano por debajo de ``n_minimo`` **no sale en el diccionario**. No se
    devuelve con ``n`` bajo para que el llamante decida: el juicio es siempre
    el mismo y repartirlo entre llamantes es como se acaba publicando una
    estimación con n=2 en una pantalla y no en otra.

    La muestra es la del **órgano**, no la de la grafía (C1.2, ADR-032): un
    nombre pedido cuenta los expedientes de todos los `organo_id` a los que se
    resolvieron sus filas, cualquiera que sea su grafía, más los de su misma
    grafía plegada que aún no tienen `organo_id` —las dos claves de
    :func:`clave_organo_sql` que puede tener un nombre a medio resolver—. El
    diccionario sigue indexado por el nombre que llegó.

    Los dos filtros van como `= ANY(ARRAY(...))`, un array que calcula una initplan, y no
    como `clave IN (...)`: así `l.organo_id` puede ir por `idx_lic_organo_id` y
    la grafía por `idx_lic_organo_norm` (v146). Con la clave como expresión, el
    2026-12-01 en producción, tres órganos tardaban 9 s en vez de 1,9 s.

    Aun así lee del orden de mil bloques de disco por llamada (1,8 s de media y
    16,9 s de máximo el 2026-12-25), así que una petición lee antes el
    precálculo de :func:`lead_time_de_todos`.
    """
    if not organos:
        return {}
    sql = _lead_time_sql(
        pedidos=(
            "SELECT p.organo_contratacion AS nombre, "
            "       lower(btrim(p.organo_contratacion)) AS plano, "
            f"      {organo_normalizado_sql('p')} AS norm, r.organo_id "
            "FROM unnest(%s::text[]) AS p(organo_contratacion) "
            "LEFT JOIN LATERAL (SELECT DISTINCT l.organo_id FROM licitaciones l "
            "                   WHERE l.organo_contratacion = p.organo_contratacion "
            "                     AND l.organo_id IS NOT NULL) r ON true"
        ),
        filtro=(
            "AND (l.organo_id = ANY(ARRAY(SELECT organo_id FROM pedidos)) "
            "     OR (l.organo_id IS NULL "
            f"        AND {organo_normalizado_sql('l')} = ANY(ARRAY(SELECT norm FROM pedidos)) "
            f"        AND {_ORGANO_PLANO_SQL} = ANY(ARRAY(SELECT plano FROM pedidos)))) "
        ),
    )
    with connect_read() as c:
        return _lead_time_filas(c.execute(sql, (list(organos), desde_iso, n_minimo)))


def lead_time_de_todos(
    conn: _PgConnAdapter, *, desde_iso: str, n_minimo: int = LEAD_TIME_N_MINIMO
) -> dict[str, LeadTimeOrgano]:
    """:func:`lead_time_por_organo` de todas las grafías del corpus, de una pasada.

    Para el precálculo de cada ingesta (``kpi_snapshots``): 1,7 s para las 1.051
    grafías con muestra suficiente el 2026-12-25, menos que pedir las de una
    sola cartera en frío. Sin filtro por órgano porque aquí se piden todos.
    """
    sql = _lead_time_sql(
        pedidos=(
            "SELECT DISTINCT l.organo_contratacion AS nombre, "
            f"      {_ORGANO_PLANO_SQL} AS plano, l.organo_id "
            f"FROM licitaciones l WHERE {organo_normalizado_sql('l')} IS NOT NULL"
        ),
        filtro="",
    )
    return _lead_time_filas(conn.execute(sql, (desde_iso, n_minimo)))


def _lead_time_sql(*, pedidos: str, filtro: str) -> str:
    """El cálculo del lead-time por grafía para las de la CTE ``pedidos``.

    ``pedidos`` da ``nombre``, ``plano`` y ``organo_id``; ``filtro`` acota la
    muestra a esos órganos. Los dos son SQL fijo de este módulo, nunca entrada.
    """
    # `iso_guard` sobre las dos fechas: son TEXT y hay filas legacy
    # malformadas (v59). Una con la forma buena que no existe da `dias` nulo.
    return (
        f"WITH pedidos AS ({pedidos}), muestra AS ("
        # `DISTINCT ON (a.licitacion_id)`: una observación por expediente, no
        # por fila. `adjudicaciones` guarda una fila por lote y adjudicatario
        # (la unique de v65 incluye `lote_id`), así que un acuerdo marco de
        # seis lotes aportaba seis `dias` idénticos: por sí solo pasaba el
        # `HAVING COUNT(*) >= 5` de ADR-014 y devolvía p25=p50=p75 con «n=6»
        # detrás, una confianza fabricada sobre un único expediente.
        "  SELECT DISTINCT ON (a.licitacion_id) a.licitacion_id, l.organo_id, "
        f"        {_ORGANO_PLANO_SQL} AS plano, "
        f"        {fecha_sql('a.fecha_adjudicacion')} - {fecha_sql('l.fecha_publicacion')} AS dias "
        "  FROM adjudicaciones a "
        "  JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f" WHERE {iso_guard('a.fecha_adjudicacion')} "
        f"   AND {iso_guard('l.fecha_publicacion')} "
        "    AND a.fecha_adjudicacion >= %s "
        f"   {filtro}"
        # Sin esto, un expediente que dos fuentes publican cuenta dos veces en
        # la muestra del órgano y desplaza su mediana. El guardrail de
        # `tests/test_dedup_guardrail.py` lo detectó antes de que llegara a
        # producir una fecha prevista sesgada.
        f"   AND {exclude_duplicados_sql('l.id_externo')} "
        # `DISTINCT ON` exige que el `ORDER BY` empiece por su expresión; la
        # fecha más temprana es la adjudicación del primer lote, que es la que
        # mide el plazo del procedimiento.
        f"  ORDER BY a.licitacion_id, {instante_sql('adjudicaciones', 'fecha_adjudicacion', 'a')} "
        # Un expediente por nombre: `UNION` y no `UNION ALL`, porque el de una
        # fila sin resolver casaría una vez por cada `organo_id` del nombre en
        # `pedidos`. Dos joins de igualdad y no uno con `OR`: el `OR` obliga a
        # comparar cada par, inviable con todas las grafías a la vez.
        "), por_nombre AS ("
        "  SELECT p.nombre, m.licitacion_id, m.dias "
        "  FROM muestra m JOIN pedidos p ON p.organo_id = m.organo_id "
        "  UNION "
        "  SELECT p.nombre, m.licitacion_id, m.dias "
        "  FROM muestra m JOIN pedidos p ON p.plano = m.plano "
        "  WHERE m.organo_id IS NULL"
        ") "
        "SELECT nombre AS organo, "
        "       COUNT(*) AS n, "
        "       percentile_cont(0.25) WITHIN GROUP (ORDER BY dias) AS p25, "
        "       percentile_cont(0.50) WITHIN GROUP (ORDER BY dias) AS p50, "
        "       percentile_cont(0.75) WITHIN GROUP (ORDER BY dias) AS p75 "
        "FROM por_nombre "
        "WHERE dias > 0 "
        "GROUP BY nombre "
        "HAVING COUNT(*) >= %s"
    )


def _lead_time_filas(cur: _PgConnAdapter) -> dict[str, LeadTimeOrgano]:
    return {
        str(fila["organo"]): {
            "n": int(fila["n"]),
            "p25": float(fila["p25"]),
            "p50": float(fila["p50"]),
            "p75": float(fila["p75"]),
        }
        for fila in rows_to_dicts(cur)
    }


def completitud_por_fuente(*, min_filas: int = 50) -> list[CompletitudFuenteRow]:
    """Cobertura de los campos de adjudicación, por fuente de ingesta (C4.7).

    Cuatro campos que el producto usa y que no todas las fuentes traen:
    ``n_ofertas_recibidas`` (competencia), ``oferta_minima`` / ``oferta_maxima``
    (rango de precio) y ``es_pyme``. Medido contra producción el 2026-09-06, la
    diferencia entre fuentes no es un matiz:

    - PLACSP: 100 % de ofertas, ~58 % de rango, ~57 % de PYME.
    - PSCP: 37 % de ofertas y **0 %** de rango y de PYME.
    - TED: **0 %** de los cuatro.

    Es decir: cualquier análisis de competencia que mezcle fuentes está
    promediando un 100 % con un 0 % sin decirlo. Publicar la tabla es lo que
    permite que quien lea el número sepa sobre qué población se calculó.

    ``min_filas`` descarta las fuentes con volumen anecdótico: un backfill con
    tres adjudicaciones da porcentajes de 0 o 100 que no significan nada.

    No excluye duplicados a propósito: la pregunta es "qué trae cada fuente",
    no "qué contratos hay". Filtrar por canonicidad mediría otra cosa.
    """
    sql = """
        SELECT l.fuente,
               COUNT(*)                                   AS filas,
               COUNT(a.n_ofertas_recibidas)               AS con_n_ofertas,
               COUNT(a.oferta_minima)                     AS con_oferta_minima,
               COUNT(a.oferta_maxima)                     AS con_oferta_maxima,
               COUNT(a.es_pyme)                           AS con_es_pyme
        FROM adjudicaciones a
        JOIN licitaciones l ON l.id_externo = a.licitacion_id
        GROUP BY l.fuente
        HAVING COUNT(*) >= %s
        ORDER BY COUNT(*) DESC
    """
    with connect_read() as c:
        return typed_rows(CompletitudFuenteRow, rows_to_dicts(c.execute(sql, (min_filas,))))
