"""Organo detail analytics — drill-down for a single contracting body.

Consume proyecciones ACOTADAS al órgano pedido (ADR-023):
``AggregateRepository.licitaciones_por_organo`` y tres agregados de
``AdjudicacionRepository`` (top adjudicatarios, lead-time mediano y mejor
adjudicación de los mejor puntuados), todos con los filtros del ámbito
en el ``WHERE`` — todo lo que pinta el panel (KPIs, adjudicatarios, lead-time,
estacionalidad y ranking) mide el mismo ámbito. Hasta 2026-08 cargaba
las dos tablas completas a pandas en el proceso API — bloqueado en Render por
el cortacircuitos full-table, que dejaba este endpoint vacío en producción.
Desde el 2026-12-01 los KPIs (``organo_kpis``) y la estacionalidad
(``organo_publicaciones_por_mes``) también se agregan en SQL, y ``licitaciones_por_organo``
solo alimenta el ranking: lee las ``TOPE_RANKING`` más recientes y, si el
órgano tiene más, la respuesta lo declara con ``ranking_truncado`` y
``ranking_corte`` (ADR-026, camino 2). Todo lo demás sigue midiendo el órgano
entero. De paso viven dos campos que llegaban siempre nulos: la
identidad del adjudicatario usa el maestro canónico cuando existe (el código
prefería ``nombre_canonico``, pero el loader raw nunca lo traía) y
``baja_pct`` se calcula de ``importe_adjudicado``/``importe_licitacion`` (el
loader raw tampoco traía esa columna derivada).
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from db.repositories.adjudicaciones import AdjudicacionRepository, MejorAdjudicacionRow
from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    OrganoLicitacionFila,
)
from observability.logging import get_logger
from services.analytics.scoring import score_dataframe
from services.analytics.scoring_signals import load_importe_percentiles
from services.classification import (
    ESTADO_LABELS,
    cpv_label,
    detect_project_type,
    tipo_contrato_label,
)

log = get_logger(__name__)

_repo = AggregateRepository()
_adj_repo = AdjudicacionRepository()

#: Licitaciones del órgano que puntúa el ranking, como mucho. Medido el
#: 2026-12-01 en producción: el órgano más grande tiene 5.233 y solo dos pasan
#: de 5.000; el p99,9 está en 2.522. Por encima, el ranking sale de las más
#: recientes y la respuesta lo declara (`ranking_truncado`).
TOPE_RANKING = 5000

#: Un bucket de mes bien escrito (``YYYY-MM``).
_MES = re.compile(r"\d{4}-\d{2}")


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class OrganoDetailFilters(BaseModel):
    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    ccaa: str | None = None
    tecnologia: str | None = None
    estado: str | None = None
    importe_min: float | None = None
    solo_abiertas: bool = False


class OrganoKpis(BaseModel):
    total_licitaciones: int = 0
    importe_total: float = 0.0
    importe_medio: float = 0.0
    pct_adjudicado: float = 0.0
    lead_time_medio: float | None = None
    top_adjudicatario: str | None = None
    top_adj_importe: float = 0.0


class TopAdjudicatario(BaseModel):
    nombre: str
    count: int
    importe: float


class Estacionalidad(BaseModel):
    mes_numero: int
    count: int


class TopScored(BaseModel):
    id_externo: str
    titulo: str | None = None
    importe: float | None = None
    score: float
    ccaa: str | None = None
    estado: str | None = None
    estado_desc: str | None = None
    banda: str | None = None
    empresa: str | None = None
    baja_pct: float | None = None
    fecha_adjudicacion: str | None = None
    modulos_str: str | None = None
    url: str | None = None
    tipo_proyecto: str | None = None
    tipo_contrato_desc: str | None = None
    cpv_desc: str | None = None


class OrganoDetailResult(BaseModel):
    kpis: OrganoKpis = Field(default_factory=OrganoKpis)
    top_adjudicatarios: list[TopAdjudicatario] = Field(default_factory=list)
    estacionalidad: list[Estacionalidad] = Field(default_factory=list)
    top_scored: list[TopScored] = Field(default_factory=list)
    # ADR-026, camino 2: el ranking puntúa las licitaciones más recientes, con
    # tope. Los KPIs, adjudicatarios y estacionalidad cubren el órgano entero.
    ranking_truncado: bool = Field(
        default=False,
        description=(
            "El órgano tiene más licitaciones que el tope del ranking: "
            "`top_scored` sale solo de las publicadas después de `ranking_corte`. "
            "Los KPIs, los adjudicatarios y la estacionalidad las cuentan todas."
        ),
    )
    ranking_corte: str | None = Field(
        default=None,
        description=(
            "Con `ranking_truncado`, el día de publicación (`YYYY-MM-DD`) a partir "
            "del cual (él incluido, hacia atrás) ninguna licitación entra en el "
            "ranking. "
            "`null` con `ranking_truncado` significa que solo quedaron fuera las "
            "que no tienen fecha."
        ),
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _to_repo_filters(filters: OrganoDetailFilters) -> LicitacionesFilters:
    return LicitacionesFilters(
        fecha_desde=filters.fecha_desde.isoformat() if filters.fecha_desde else None,
        fecha_hasta=filters.fecha_hasta.isoformat() if filters.fecha_hasta else None,
        ccaa=filters.ccaa,
        tecnologia=filters.tecnologia,
        estado=filters.estado,
        importe_min=filters.importe_min,
        solo_abiertas=filters.solo_abiertas,
    )


def _lead_time_median(adj_df: pd.DataFrame) -> float | None:
    """Mediana de días entre publicación y adjudicación.

    **Referencia de semántica**, no el camino de producción: desde C3.2 el
    drill-down la pide agregada en SQL
    (``AdjudicacionRepository.lead_time_mediano_por_organo``), y
    ``tests/test_organo_detail_sql_paridad.py`` compara las dos sobre la misma
    muestra. Se conserva porque es la definición legible de lo que el SQL
    tiene que devolver.

    Espera un DataFrame de adjudicaciones con columnas ``fecha_publicacion``
    (de la licitación asociada) y ``fecha_adjudicacion``. Solo cuenta diferencias
    positivas. Devuelve ``None`` si no hay pares válidos.
    """
    if adj_df.empty:
        return None
    if "fecha_publicacion" not in adj_df.columns or "fecha_adjudicacion" not in adj_df.columns:
        return None
    fp = pd.to_datetime(adj_df["fecha_publicacion"], errors="coerce", utc=True)
    fa = pd.to_datetime(adj_df["fecha_adjudicacion"], errors="coerce", utc=True)
    diff = (fa - fp).dt.days
    valid = diff[diff > 0]
    if valid.empty:
        return None
    return float(valid.median())


def _numero(valor: object) -> float | None:
    """``float`` de un importe, o ``None`` si falta o no es numérico (``to_numeric`` coerce)."""
    if valor is None:
        return None
    try:
        numero = float(str(valor))
    except ValueError:
        return None
    return None if math.isnan(numero) else numero


def _adj_lookup_for(filas: list[MejorAdjudicacionRow]) -> dict[str, dict[str, Any]]:
    """Empresa, baja y fecha de la mejor adjudicación de cada licitación.

    ``filas`` ya viene con una adjudicación por licitación —la de mayor
    importe— desde ``mejor_adjudicacion_por_licitacion``; aquí sólo se deriva
    la baja porcentual y se formatea la fecha.
    """
    lookup: dict[str, dict[str, Any]] = {}
    for row in filas:
        importe_lic = _numero(row.get("importe_licitacion"))
        importe_adj = _numero(row.get("importe_adjudicado"))
        baja = None
        if importe_adj is not None and importe_lic is not None and importe_lic > 0:
            baja = float((1 - importe_adj / importe_lic) * 100)
        fecha_adj = None
        fecha_cruda = row.get("fecha_adjudicacion")
        if fecha_cruda is not None and pd.notna(fecha_cruda):
            try:
                fecha_adj = str(pd.Timestamp(fecha_cruda).strftime("%d/%m/%Y"))
            except (ValueError, TypeError):
                pass
        lookup[str(row["licitacion_id"])] = {
            "empresa": str(row["nombre"]) if pd.notna(row.get("nombre")) else None,
            "baja_pct": baja,
            "fecha_adjudicacion": fecha_adj,
        }
    return lookup


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _estacionalidad(fechas: list[tuple[int, int]]) -> list[Estacionalidad]:
    """Media de publicaciones por mes de calendario, con denominador por mes.

    ``fechas`` son ``(año, mes)`` de cada publicación. El denominador de cada
    mes es **cuántas veces cae ese mes de calendario en el tramo con datos**
    —del primer mes con publicaciones al último—, no el número de años
    distintos. Con el ``n_years`` global que había, un tramo de marzo de 2024 a
    febrero de 2026 tiene tres años distintos pero solo dos marzos y dos
    febreros: todos los meses se dividían entre tres y la curva salía un tercio
    más baja, y un mes que cae dos veces valía lo mismo que uno que cae tres.
    Es la misma regla que ``forecast_svc.get_estacionalidad_organo`` (nota T5
    de ``docs/plans/2026-09-plan-arquitectura-v2.md``).

    Un mes de calendario que no cae en el tramo no sale (no hay denominador);
    uno que cae y no tiene publicaciones tampoco, igual que antes: la serie
    lista los meses con actividad.
    """
    if not fechas:
        return []
    ordinales = [anio * 12 + (mes - 1) for anio, mes in fechas]
    primero, ultimo = min(ordinales), max(ordinales)
    denominadores: dict[int, int] = {}
    for ordinal in range(primero, ultimo + 1):
        mes = ordinal % 12 + 1
        denominadores[mes] = denominadores.get(mes, 0) + 1
    numeradores: dict[int, int] = {}
    for ordinal in ordinales:
        mes = ordinal % 12 + 1
        numeradores[mes] = numeradores.get(mes, 0) + 1
    return [
        Estacionalidad(mes_numero=mes, count=round(numeradores[mes] / denominadores[mes]))
        for mes in sorted(numeradores)
    ]


def _recortar(leidas: list[OrganoLicitacionFila]) -> tuple[list[OrganoLicitacionFila], str | None]:
    """``(filas, corte)`` de una lectura que pasó el tope por una fila.

    El corte es el **día** de publicación de la fila sobrante, y las leídas de
    ese mismo día también salen: así el ranking cubre todas las publicadas
    después del corte y ninguna de ese día o anterior. Por día y no por cadena
    porque conviven ``2026-05-01`` y ``2026-05-01T10:00:00+00:00``, y comparando
    el texto entero el corte dejaba dentro parte del día que dice excluir.
    Con el corte en las filas sin fecha (van al final), salen esas y el corte
    es ``None``: están todas las fechadas y ninguna sin fecha.
    """
    sobrante = leidas[TOPE_RANKING]["fecha_publicacion"]
    corte = sobrante[:10] if sobrante else None
    return [f for f in leidas[:TOPE_RANKING] if _dia(f["fecha_publicacion"]) != corte], corte


def _dia(fecha: str | None) -> str | None:
    return fecha[:10] if fecha else None


def get_organo_detail(organo: str, filters: OrganoDetailFilters) -> OrganoDetailResult:
    """Drill-down for a single contracting body."""
    log.info("analytics_organo_detail_start", organo=organo)
    repo_filters = _to_repo_filters(filters)

    # KPIs y estacionalidad agregados en SQL sobre todas las licitaciones del
    # órgano; solo el ranking lee filas, con tope (ADR-026, camino 2).
    resumen = _repo.organo_kpis(organo, repo_filters)
    total = resumen["total"]
    if not total:
        return OrganoDetailResult()
    importe_total = resumen["importe_total"]
    con_importe = resumen["con_importe"]
    kpis = OrganoKpis(
        total_licitaciones=total,
        importe_total=importe_total,
        importe_medio=importe_total / con_importe if con_importe else 0.0,
        pct_adjudicado=resumen["adjudicadas"] / total * 100,
        lead_time_medio=None,
    )

    # Adjudicatarios del órgano, con el mismo ámbito que las licitaciones de
    # arriba: si el panel dice "13 licitaciones SAP", su top adjudicatario
    # tiene que salir de esas 13. Ranking y lead-time se agregan en SQL (C3.2):
    # antes se traían todas las adjudicaciones del órgano a un DataFrame para
    # quedarse con veinte filas y una mediana.
    top_adj = [
        TopAdjudicatario(
            nombre=str(fila["nombre"]),
            count=int(fila["count"]),
            importe=float(fila["importe"] or 0),
        )
        for fila in _adj_repo.top_adjudicatarios_por_organo(organo, repo_filters)
    ]
    kpis.lead_time_medio = _adj_repo.lead_time_mediano_por_organo(organo, repo_filters)

    # Top adjudicatario en kpis
    if top_adj:
        kpis.top_adjudicatario = top_adj[0].nombre
        kpis.top_adj_importe = top_adj[0].importe

    # Estacionalidad: publicaciones por mes en SQL. Antes salía de parsear las
    # fechas en pandas, que deduce el formato de la primera fila y descartaba
    # como NaT las de otro formato (fecha sola frente a fecha con hora). Un mes
    # mal escrito en una fila antigua (el CHECK de v59 no las cubre) se salta,
    # como pandas lo dejaba en NaT.
    estacionalidad = _estacionalidad(
        [
            (int(fila["mes"][:4]), int(fila["mes"][5:7]))
            for fila in _repo.organo_publicaciones_por_mes(organo, repo_filters)
            if _MES.fullmatch(fila["mes"])
            for _ in range(int(fila["publicaciones"]))
        ]
    )

    # Ranking: las más recientes, con tope. Si corta, lo dice la respuesta.
    leidas = _repo.licitaciones_por_organo(organo, repo_filters, limite=TOPE_RANKING + 1)
    ranking_truncado = len(leidas) > TOPE_RANKING
    rows, ranking_corte = _recortar(leidas) if ranking_truncado else (leidas, None)
    # Con columnas aunque el corte no deje ninguna fila: el resto opera sobre ellas.
    df = pd.DataFrame(rows, columns=list(OrganoLicitacionFila.__annotations__))
    df = df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        # Nombre que espera `_score_row` para la dimensión plazo.
        fecha_limite_dt=pd.to_datetime(df["fecha_limite"], errors="coerce", utc=True),
        id_externo=df["id_externo"].astype(str),
    )

    # Top scored — el mismo motor que el Radar, enriquecido con adjudicación.
    #
    # Hasta 2026-08 esto lo hacía un `_simple_score` propio, superviviente del
    # scoring pre-RFC: sumaba 5 puntos por cada keyword SAP del título, 10 si
    # el estado estaba en una allowlist que dejaba fuera `ADM` (el más común),
    # y bandas A/B/C/D incomparables con las del resto del producto. Dos
    # rankings distintos para la misma licitación, y el que se veía aquí era el
    # que el RFC de scoring genérico había eliminado.
    scored_df = score_dataframe(df, df, importe_percentiles=load_importe_percentiles())
    df = df.merge(scored_df.rename(columns={"score": "_score"}), on="id_externo", how="left")
    # `to_numeric`: si el corte no dejó filas, la columna llega vacía y `object`,
    # y `nlargest` no la acepta.
    df["_score"] = pd.to_numeric(df["_score"], errors="coerce").fillna(0)
    top_scored_df = df.nlargest(30, "_score").copy()
    adj_lookup = _adj_lookup_for(
        _adj_repo.mejor_adjudicacion_por_licitacion(
            organo, [str(i) for i in top_scored_df["id_externo"]], repo_filters
        )
    )

    top_scored = []
    for _, row in top_scored_df.iterrows():
        eid = str(row.get("id_externo", ""))
        adj_info = adj_lookup.get(eid, {})
        score = float(row["_score"])
        estado_raw = str(row["estado"]) if pd.notna(row.get("estado")) else None
        titulo_raw = str(row["titulo"]) if pd.notna(row.get("titulo")) else None
        tipo_contrato_raw = (
            str(row["tipo_contrato"]) if pd.notna(row.get("tipo_contrato")) else None
        )
        cpv_raw = str(row["cpv"]) if pd.notna(row.get("cpv")) else None
        top_scored.append(
            TopScored(
                id_externo=eid,
                titulo=titulo_raw,
                importe=float(row["importe"]) if pd.notna(row.get("importe")) else None,
                score=score,
                banda=str(row["band"]) if pd.notna(row.get("band")) else None,
                ccaa=str(row["ccaa"]) if pd.notna(row.get("ccaa")) else None,
                estado=estado_raw,
                estado_desc=ESTADO_LABELS.get(estado_raw.strip(), estado_raw)
                if estado_raw
                else None,
                # La proyección de stats nunca trajo modulos_str (derivado del
                # loader enriquecido, sin uso aquí) — se preserva el None.
                modulos_str=None,
                url=str(row["url"]) if pd.notna(row.get("url")) else None,
                tipo_proyecto=detect_project_type(titulo_raw) if titulo_raw else None,
                tipo_contrato_desc=tipo_contrato_label(tipo_contrato_raw)
                if tipo_contrato_raw
                else None,
                cpv_desc=cpv_label(cpv_raw) if cpv_raw else None,
                empresa=adj_info.get("empresa"),
                baja_pct=adj_info.get("baja_pct"),
                fecha_adjudicacion=adj_info.get("fecha_adjudicacion"),
            )
        )

    log.info("analytics_organo_detail_done", total=total)
    return OrganoDetailResult(
        kpis=kpis,
        top_adjudicatarios=top_adj,
        estacionalidad=estacionalidad,
        top_scored=top_scored,
        ranking_truncado=ranking_truncado,
        ranking_corte=ranking_corte,
    )
