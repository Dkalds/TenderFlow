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

import re
from collections import Counter
from datetime import date
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from db.repositories.adjudicaciones import AdjudicacionRepository, MejorAdjudicacionRow
from db.repositories.aggregates import AggregateRepository, OrganoLicitacionFila
from observability.logging import get_logger
from services.analytics._comun import filas_sin_nulos, to_repo_filters
from services.analytics.corte import recortar_por_dia
from services.analytics.scoring import score_dataframe
from services.analytics.scoring_signals import load_importe_percentiles
from services.classification import (
    cpv_label,
    detect_project_type,
    estado_label,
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
    #: Cuenta como la ficha de ``/organos`` y no como el ranking (``where_de_organo``).
    como_ficha: bool = False


class OrganoKpis(BaseModel):
    con_peso: int = 0
    peso_mediano: float | None = None
    con_solvencia: int = 0
    modificadas: int = 0
    fin_proximo: int = 0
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


class MayorAdjudicatario(BaseModel):
    nombre: str
    empresa_id: int | None = None
    importe: float


class Estacionalidad(BaseModel):
    mes_numero: int
    count: int = Field(description="`media` redondeada al entero.")
    media: float | None = Field(
        default=None,
        description="Media de licitaciones publicadas ese mes del año, con un decimal.",
    )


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
    top_adjudicatarios: list[TopAdjudicatario] = Field(
        default_factory=list, description="Los que más contratos ganan, hasta 20."
    )
    mayores_adjudicatarios: list[MayorAdjudicatario] = Field(
        default_factory=list, description="Los que más importe suman, hasta 5."
    )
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


def _adj_lookup_for(filas: list[MejorAdjudicacionRow]) -> dict[str, dict[str, Any]]:
    """Empresa, baja y fecha de la mejor adjudicación de cada licitación.

    ``filas`` ya viene con una adjudicación por licitación —la de mayor
    importe— desde ``mejor_adjudicacion_por_licitacion``; aquí sólo se deriva
    la baja porcentual y se formatea la fecha.
    """
    lookup: dict[str, dict[str, Any]] = {}
    for row in filas:
        importe_lic, importe_adj = row["importe_licitacion"], row["importe_adjudicado"]
        baja = None
        if importe_adj is not None and importe_lic is not None and importe_lic > 0:
            baja = float((1 - importe_adj / importe_lic) * 100)
        fecha_adj = None
        if row["fecha_adjudicacion"]:
            try:
                fecha_adj = pd.Timestamp(row["fecha_adjudicacion"]).strftime("%d/%m/%Y")
            except (ValueError, TypeError):
                pass
        lookup[str(row["licitacion_id"])] = {
            "empresa": row["nombre"],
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
    Es la misma regla que ``forecast_svc.get_estacionalidad_organo``.

    Un mes de calendario que no cae en el tramo no sale (no hay denominador);
    uno que cae y no tiene publicaciones tampoco, igual que antes: la serie
    lista los meses con actividad.

    ``media`` va con un decimal: en ``count``, a entero, 1,4 y 0,6 pintan la misma
    barra y un órgano pequeño se queda en cero.
    """
    if not fechas:
        return []
    ordinales = [anio * 12 + (mes - 1) for anio, mes in fechas]
    denominadores = Counter(o % 12 + 1 for o in range(min(ordinales), max(ordinales) + 1))
    numeradores = Counter(o % 12 + 1 for o in ordinales)
    medias = {mes: numeradores[mes] / denominadores[mes] for mes in sorted(numeradores)}
    return [
        Estacionalidad(mes_numero=mes, count=round(media), media=round(media, 1))
        for mes, media in medias.items()
    ]


def get_organo_detail(organo: str, filters: OrganoDetailFilters) -> OrganoDetailResult:
    """Drill-down for a single contracting body."""
    log.info("analytics_organo_detail_start", organo=organo)
    repo_filters = to_repo_filters(filters)

    # KPIs y estacionalidad agregados en SQL sobre todas las licitaciones del
    # órgano; solo el ranking lee filas, con tope (ADR-026, camino 2).
    resumen = _repo.organo_kpis(organo, repo_filters)
    total = resumen["total"]
    if not total:
        return OrganoDetailResult()
    importe_total = resumen["importe_total"]
    con_importe = resumen["con_importe"]
    kpis = OrganoKpis(
        con_peso=resumen.get("con_peso", 0),
        peso_mediano=resumen.get("peso_mediano") if resumen.get("con_peso", 0) >= 5 else None,
        con_solvencia=resumen.get("con_solvencia", 0),
        modificadas=resumen.get("modificadas", 0),
        fin_proximo=resumen.get("fin_proximo", 0),
        total_licitaciones=total,
        importe_total=importe_total,
        importe_medio=importe_total / con_importe if con_importe else 0.0,
        pct_adjudicado=resumen["adjudicadas"] / total * 100,
        lead_time_medio=_adj_repo.lead_time_mediano_por_organo(organo, repo_filters),
    )

    # Adjudicatarios del órgano, con el mismo ámbito que las licitaciones de
    # arriba: si el panel dice "13 licitaciones SAP", su top adjudicatario
    # tiene que salir de esas 13. Ranking y lead-time se agregan en SQL (C3.2):
    # antes se traían todas las adjudicaciones del órgano a un DataFrame para
    # quedarse con veinte filas y una mediana.
    top_adj = [
        TopAdjudicatario(**fila)
        for fila in _adj_repo.top_adjudicatarios_por_organo(organo, repo_filters)
    ]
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
    rows, ranking_corte = recortar_por_dia(leidas, "fecha_publicacion", TOPE_RANKING)
    # Con columnas aunque el corte no deje ninguna fila: el resto opera sobre ellas.
    df = pd.DataFrame(rows, columns=list(OrganoLicitacionFila.__annotations__))
    df = df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        # Nombre que espera `_puntuar` para la dimensión plazo.
        fecha_limite_dt=pd.to_datetime(
            df["fecha_limite"], format="mixed", errors="coerce", utc=True
        ),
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
    top_scored_df = df.nlargest(30, "_score")
    adj_lookup = _adj_lookup_for(
        _adj_repo.mejor_adjudicacion_por_licitacion(
            organo, top_scored_df["id_externo"].tolist(), repo_filters
        )
    )

    # `modulos_str` se queda en None: la proyección de stats nunca lo trajo.
    top_scored = [
        TopScored(
            id_externo=row["id_externo"],
            titulo=row["titulo"],
            importe=row["importe"],
            score=row["_score"],
            banda=row["band"],
            ccaa=row["ccaa"],
            estado=row["estado"],
            estado_desc=estado_label(row["estado"]) if row["estado"] else None,
            url=row["url"],
            tipo_proyecto=detect_project_type(row["titulo"]) if row["titulo"] else None,
            tipo_contrato_desc=(
                tipo_contrato_label(row["tipo_contrato"]) if row["tipo_contrato"] else None
            ),
            cpv_desc=cpv_label(row["cpv"]) if row["cpv"] else None,
            **adj_lookup.get(row["id_externo"], {}),
        )
        for row in filas_sin_nulos(top_scored_df)
    ]

    log.info("analytics_organo_detail_done", total=total)
    return OrganoDetailResult(
        kpis=kpis,
        top_adjudicatarios=top_adj,
        mayores_adjudicatarios=[
            MayorAdjudicatario(**fila)
            for fila in _adj_repo.mayores_adjudicatarios_por_organo(organo, repo_filters)
        ],
        estacionalidad=estacionalidad,
        top_scored=top_scored,
        ranking_truncado=ranking_truncado,
        ranking_corte=ranking_corte,
    )
