"""Competitor analytics — market share, HHI, bidder rankings."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.adjudicaciones import LIMITE_COMPETIDORES
from db.sql_fragments import TOLERANCIA_SOBRECOSTE
from observability.logging import get_logger
from services.adjudicaciones import load_for_competitors
from services.normalization import nif_de_relleno, normalize_nif, parse_ute_members
from services.precalculo import Precalculo
from shared.normalization import NIF_TEXTOS_DE_RELLENO

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class CompetitorFilters(BaseModel):
    """Query filters for competitor analysis."""

    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    ccaa: str | None = None
    tecnologia: str | None = None
    estado: str | None = None
    importe_min: float | None = None
    limit: int = 20


class CompetitorEntry(BaseModel):
    """Single competitor entry."""

    nombre: str
    count: int
    importe: float
    cuota: float
    empresa_id: int | None = None
    nif: str | None = None
    empresa_ids: list[int] = Field(default_factory=list)
    nifs: list[str] = Field(default_factory=list)
    nombres_variantes: list[str] = Field(default_factory=list)
    es_agrupacion: bool = False
    contratos_por_anio: float = 0.0
    importe_medio: float = 0.0
    baja_media: float | None = None
    n_organos: int = 0
    ofertas_medias: float | None = None
    pct_monopolio: float | None = None
    pct_top_organo: float = 0.0
    ultima: str | None = None


class ScatterPoint(BaseModel):
    """Scatter data point for competitors."""

    nombre: str
    ticket_medio: float
    n_organos: int


class HeatmapCcaaCell(BaseModel):
    """Heatmap cell: empresa x CCAA."""

    ccaa: str
    empresa: str
    count: int


class EstacionalidadEntry(BaseModel):
    """Monthly seasonality entry."""

    mes: int
    count: int
    importe: float


class CompetitorResult(BaseModel):
    """Combined competitor response."""

    competitors: list[CompetitorEntry] = Field(default_factory=list)
    hhi: float = 0.0
    pct_oferta_unica: float = 0.0
    cobertura_ofertas_pct: float | None = None
    """Qué parte de las licitaciones del ámbito trae el número de ofertantes.

    Es la base de ``pct_oferta_unica``, que solo se calcula sobre las
    licitaciones que reportan ``n_ofertas_recibidas``: sin ella, un 60 % de
    oferta única puede ser el mercado entero o cuatro expedientes. Se mide en
    licitaciones y no en filas de adjudicación porque así se cuenta el
    porcentaje al que acompaña.

    ``None`` es «sin medir» —no hay adjudicaciones en el ámbito, o la carga no
    trae la columna— y ``0.0`` es «medido, y ninguna lo trae». El consumidor se
    abstiene en los dos casos, pero solo en el segundo tiene algo que contar.
    """

    total_adjudicaciones: int = 0
    total_empresas: int = 0
    importe_total: float = 0.0
    scatter_data: list[ScatterPoint] = Field(default_factory=list)
    heatmap_ccaa: list[HeatmapCcaaCell] = Field(default_factory=list)
    pct_pyme: float = 0.0
    estacionalidad: list[EstacionalidadEntry] = Field(default_factory=list)
    truncado: bool = False
    """El corte de filas mordió: esto describe una muestra, no el universo.

    ``load_for_competitors`` acota en SQL (``LIMITE_COMPETIDORES``) porque el
    resultado se materializa como DataFrame dentro del proceso HTTP y sin techo
    una petición sin filtros pedía el histórico entero — el patrón del OOM de
    julio. Cuando ese techo actúa, ``total_adjudicaciones``, ``importe_total``,
    el HHI y las cuotas se calculan sobre las ``limite_filas`` adjudicaciones
    **más recientes** y no sobre todas las que casan con el filtro.

    Se declara en vez de callarse porque la alternativa es servir una cuota de
    mercado que parece del universo entero y no lo es: quien lea el número tiene
    que poder saber que el remedio es acotar por fecha o por CCAA. El front
    puede ignorarlo (el campo es opcional y por defecto ``False``), pero
    entonces la omisión es una decisión suya y no un dato que nunca existió.
    """

    limite_filas: int = LIMITE_COMPETIDORES
    """Techo aplicado. Va en el resultado para que ``truncado`` sea accionable."""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


_GROUP_KEY = "_competitor_key"
_INVALID_NIF_KEYS = NIF_TEXTOS_DE_RELLENO | {"000000000"}

# Curated fallback while the ``grupos_empresariales`` master is populated.
# Only verified tax IDs are grouped: a shared word in a company name is not a
# sufficiently safe signal for joining distinct legal entities.
_CURATED_GROUPS_BY_NIF: dict[str, tuple[str, str]] = {
    "B81690471": ("deloitte", "Deloitte"),  # Deloitte Consulting, S.L.U.
    "B16436099": ("deloitte", "Deloitte"),  # Deloitte Technology & Transformation, S.L.U.
    "B86466448": ("deloitte", "Deloitte"),  # Deloitte Advisory, S.L.
}


def _clean_text(values: pd.Series) -> pd.Series:
    """Return trimmed nullable strings, treating blanks as missing."""
    cleaned = values.astype("string").str.strip()
    return cleaned.mask(cleaned.eq(""))


def _optional_text_column(df: pd.DataFrame, column: str) -> pd.Series:
    if column not in df.columns:
        return pd.Series(pd.NA, index=df.index, dtype="string")
    return _clean_text(df[column])


def _normalise_nif_keys(values: pd.Series) -> pd.Series:
    normalised = values.map(
        lambda value: normalize_nif(str(value)) if pd.notna(value) else None,
    ).astype("string")
    return normalised.mask(normalised.isin(_INVALID_NIF_KEYS))


def _corporate_group_name(df: pd.DataFrame) -> pd.Series:
    """Preferred display name of the row's corporate group, if any.

    The company master is authoritative. The small tax-ID map above only fills
    gaps while those same relationships are absent from the master.
    """
    master_names = _optional_text_column(df, "empresa_grupo_master")
    curated_names = (
        df["_nif_key"]
        .map(_CURATED_GROUPS_BY_NIF)
        .map(lambda value: value[1] if isinstance(value, tuple) else None)
        .astype("string")
    )
    return master_names.combine_first(curated_names)


def _optional_ints(values: pd.Series) -> list[int | None]:
    return [int(value) if pd.notna(value) else None for value in values]


def _sql_identity_keys(
    df: pd.DataFrame, effective_name: pd.Series, effective_nif: pd.Series
) -> list[str]:
    """Clave de competidor de cada fila: componentes conexos de sus señales.

    Dos filas son el mismo competidor si comparten, transitivamente, grupo del
    maestro o curado, ``empresa_id``, NIF o nombre normalizado. Se calcula en
    Postgres (``unaccent`` y CTE recursiva en
    ``db/repositories/competitor_identity.py``) sobre **las mismas filas** que
    ya se cargaron; la política —qué NIF es placeholder, qué NIF es de un grupo
    curado— viaja como parámetro: ``db/`` no importa de ``services/``. Nombre
    preferido, NIF canónico y trazabilidad siguen saliendo de pandas.

    Sustituyó al union-find de pandas el 2026-11-24, medido antes en
    producción: el cierre sobre las 130 163 adjudicaciones tardó 9,2 s y el
    componente mayor tenía 9 tokens. La etiqueta es ``MIN(token)`` del
    componente, estable frente al orden de las filas.
    """
    from db.repositories.competitor_identity import resolve_identity_for_rows

    master_ids = pd.to_numeric(
        df.get("empresa_grupo_id", pd.Series(pd.NA, index=df.index, dtype="Int64")),
        errors="coerce",
    )
    return resolve_identity_for_rows(
        nombres=[str(v) if pd.notna(v) else None for v in effective_name],
        nifs=[str(v) if pd.notna(v) else None for v in effective_nif],
        empresa_ids=_optional_ints(df["_empresa_id_key"]),
        grupo_ids=_optional_ints(master_ids),
        placeholder_nifs=sorted(_INVALID_NIF_KEYS),
        curated_groups={nif: key for nif, (key, _nombre) in _CURATED_GROUPS_BY_NIF.items()},
    )


def _preferred_names(df: pd.DataFrame) -> dict[str, str]:
    """Choose a stable display name, preferring master names over raw aliases."""
    candidates = pd.concat(
        [
            df[[_GROUP_KEY, "_corporate_group_name"]]
            .rename(columns={"_corporate_group_name": "candidate"})
            .assign(priority=0),
            df[[_GROUP_KEY, "_master_name"]]
            .rename(columns={"_master_name": "candidate"})
            .assign(priority=1),
            df[[_GROUP_KEY, "_raw_name"]]
            .rename(columns={"_raw_name": "candidate"})
            .assign(priority=2),
        ],
        ignore_index=True,
    ).dropna(subset=["candidate"])
    if candidates.empty:
        return {}
    ranked = (
        candidates.groupby([_GROUP_KEY, "priority", "candidate"], sort=False, observed=True)
        .size()
        .rename("frequency")
        .reset_index()
        .sort_values(
            [_GROUP_KEY, "priority", "frequency", "candidate"],
            ascending=[True, True, False, True],
        )
        .drop_duplicates(subset=[_GROUP_KEY])
    )
    return dict(ranked[[_GROUP_KEY, "candidate"]].itertuples(index=False, name=None))


def _unique_strings(values: pd.Series) -> list[str]:
    return sorted({str(value) for value in values.dropna() if str(value).strip()})


def _unique_ints(values: pd.Series) -> list[int]:
    return sorted({int(value) for value in values.dropna()})


def _prepare_company_identity(df: pd.DataFrame) -> pd.DataFrame:
    """Attach one traceable competitor identity to every award row.

    Matching signals are exact after normalisation: canonical ``empresa_id``,
    NIF/CIF, or company name. This intentionally groups equal names with
    different NIFs for market analysis, without mutating the conservative
    company master or pretending that an ambiguous group has one profile id.
    """
    prepared = df.copy()
    raw_column = "adjudicatario" if "adjudicatario" in prepared.columns else "nombre"
    prepared["_raw_name"] = _optional_text_column(prepared, raw_column)
    prepared["_master_name"] = _optional_text_column(prepared, "empresa_nombre_master")
    effective_name = prepared["_master_name"].combine_first(prepared["_raw_name"])

    prepared["_raw_nif"] = _optional_text_column(prepared, "nif")
    prepared["_master_nif"] = _optional_text_column(prepared, "empresa_nif_master")
    effective_nif = prepared["_master_nif"].combine_first(prepared["_raw_nif"])
    # `0` o `*****0413**` no identifican a nadie: como clave juntaban licitadores
    # distintos en un competidor. Fuera antes de la clave y del SQL de identidad,
    # cuya lista de placeholders es literal y no ve el enmascarado.
    de_relleno = effective_nif.map(lambda v: isinstance(v, str) and nif_de_relleno(v))
    effective_nif = effective_nif.mask(de_relleno.astype(bool))
    prepared["_nif_key"] = _normalise_nif_keys(effective_nif)
    prepared["_corporate_group_name"] = _corporate_group_name(prepared)

    empresa_id_values = (
        prepared["empresa_id"]
        if "empresa_id" in prepared.columns
        else pd.Series(pd.NA, index=prepared.index, dtype="Int64")
    )
    prepared["_empresa_id_key"] = pd.to_numeric(
        empresa_id_values,
        errors="coerce",
    ).astype("Int64")
    prepared[_GROUP_KEY] = pd.Categorical(
        _sql_identity_keys(prepared, effective_name, effective_nif)
    )

    name_map = _preferred_names(prepared)
    prepared["empresa"] = (
        prepared[_GROUP_KEY].astype("string").map(name_map).fillna("Empresa sin identificar")
    )
    return prepared.drop(
        columns=[
            "_master_name",
            "_raw_nif",
            "_corporate_group_name",
        ]
    )


def _identity_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Return traceability metadata once per analytical competitor group."""
    summary = (
        df.groupby(_GROUP_KEY, sort=False, observed=True)
        .agg(
            empresa_ids=("_empresa_id_key", _unique_ints),
            nifs=("_nif_key", _unique_strings),
            nombres_variantes=("_raw_name", _unique_strings),
            master_nifs=("_master_nif", _unique_strings),
        )
        .reset_index()
    )
    summary["empresa_id"] = summary["empresa_ids"].map(
        lambda values: values[0] if len(values) == 1 else None
    )
    single_nif = summary["nifs"].str.len().eq(1)
    # combine_first y no fillna: sin ningún maestro la columna sale float64 y
    # pandas 4 dejará de aceptar rellenarla con texto.
    preferred_nif = summary["master_nifs"].str[0].combine_first(summary["nifs"].str[0])
    summary["nif"] = preferred_nif.where(single_nif)
    summary["es_agrupacion"] = (
        summary["empresa_ids"].str.len().gt(1)
        | summary["nifs"].str.len().gt(1)
        | summary["nombres_variantes"].str.len().gt(1)
    )
    return summary.drop(columns=["master_nifs"])


def cargar_adjudicaciones_resueltas(
    *, ccaa: str | None = None, tecnologia: str | None = None, cpv: str | None = None
) -> tuple[pd.DataFrame, bool]:
    """Adjudicaciones del segmento **con la identidad de empresa resuelta**, y si se truncó.

    `empresa_key` no sale del SQL: la calcula `_prepare_company_identity`
    (componentes conexos en SQL sobre NIF y nombre normalizados), así que cualquier consumidor
    que agrupe por ella tiene que pasar por aquí. Agrupar sobre las filas
    crudas del repositorio era un `KeyError: 'empresa_key'`, es decir un 500.

    ``cpv`` es un prefijo y se aplica en SQL, antes del tope de filas. El
    segundo elemento es la misma señal de truncado que ``CompetitorResult``.
    """
    df, truncado = _load_df(CompetitorFilters(ccaa=ccaa, tecnologia=tecnologia), cpv_prefijo=cpv)
    if df.empty:
        return df, truncado

    # Adaptación de nombres, no cálculo nuevo. `services/partners.py` se
    # escribió contra un DataFrame que ningún cargador producía —era código sin
    # consumidor hasta F3.3—, así que documenta `empresa_key`, `nombre_canonico`
    # e `id` mientras la identidad resuelta se llama `_competitor_key` y el
    # nombre preferido `empresa`. Traducir aquí, en el borde, evita que dos
    # módulos discutan sobre cómo se llama la misma columna.
    adaptado = df.copy()
    adaptado["empresa_key"] = adaptado[_GROUP_KEY].astype("string")
    adaptado["nombre_canonico"] = adaptado["empresa"]
    # `id` sólo se usa para contar filas; la clave del expediente sirve y no
    # obliga a proyectar la primaria de `adjudicaciones`.
    adaptado["id"] = adaptado["licitacion_id"]
    # `es_ute` no es una columna de la tabla: se deduce del nombre del
    # adjudicatario, que es de donde `build_partnership_graph` ya la saca.
    adaptado["es_ute"] = _optional_text_column(adaptado, "nombre").apply(
        lambda n: len(parse_ute_members(n)) >= 2
    )
    return adaptado, truncado


def _load_df(
    filters: CompetitorFilters, *, cpv_prefijo: str | None = None
) -> tuple[pd.DataFrame, bool]:
    """Carga adjudicaciones ya filtradas+proyectadas en SQL, y si se truncó.

    Los filtros son solo SQL (``tests/test_analytics_competitors_sql_filters.py``
    los fija contra Postgres); la copia en pandas que los repetía se retiró con
    el union-find.

    El segundo elemento del par es la señal de truncado. Se deduce del número de
    filas —``load_for_competitors`` acota en SQL con ``LIMITE_COMPETIDORES`` y un
    resultado de exactamente ese tamaño significa que había más— y no de un
    contador que el repositorio devuelva, porque contar el total exacto exigiría
    una segunda pasada por el mismo join de cinco tablas: el coste que el techo
    existe para no pagar. El falso positivo posible (justo ``limite_filas``
    filas y ni una más) sobreestima la incertidumbre, que es el lado seguro.
    """
    rows = load_for_competitors(
        ccaa=filters.ccaa,
        tecnologia=filters.tecnologia,
        estado=filters.estado,
        fecha_desde=filters.fecha_desde.isoformat() if filters.fecha_desde else None,
        fecha_hasta=filters.fecha_hasta.isoformat() if filters.fecha_hasta else None,
        importe_min=filters.importe_min,
        cpv_prefijo=cpv_prefijo,
    )
    truncado = len(rows) >= LIMITE_COMPETIDORES
    df = pd.DataFrame(rows)
    if not df.empty:
        if "fecha_adjudicacion" in df.columns:
            df["fecha_adjudicacion"] = pd.to_datetime(
                df["fecha_adjudicacion"],
                errors="coerce",
                utc=True,
            )
        df["importe"] = pd.to_numeric(
            df.get(
                "importe_adjudicado",
                df.get("importe_adjudicacion", df.get("importe", pd.Series(dtype=float))),
            ),
            errors="coerce",
        )
        # Una sola clave analítica combina maestro, CIF y nombre normalizados.
        df = _prepare_company_identity(df)
    return df, truncado


def _compute_hhi(shares: pd.Series) -> float:
    """Herfindahl-Hirschman Index from market share percentages (0-10000)."""
    return float((shares**2).sum())


@dataclass(frozen=True, slots=True)
class _ResumenIdentidad:
    """Trazabilidad resuelta para un grupo analítico de competidor."""

    empresa_id: int | None
    nif: str | None
    empresa_ids: list[int]
    nifs: list[str]
    nombres_variantes: list[str]
    es_agrupacion: bool


@dataclass(frozen=True, slots=True)
class _MetricasEmpresas:
    """Métricas agregadas por empresa y cobertura de ofertas del ámbito."""

    active_years: dict[str, int]
    baja_media: dict[str, float]
    n_organos: dict[str, int]
    ofertas_medias: dict[str, float]
    pct_monopolio: dict[str, float]
    pct_top_organo: dict[str, float]
    ultima: dict[str, str]
    pct_oferta_unica: float
    cobertura_ofertas_pct: float | None


@dataclass(frozen=True, slots=True)
class _VisualizacionesCompetidores:
    """Series exclusivas de gráficos (scatter, heatmap CCAA y estacionalidad)."""

    scatter_data: list[ScatterPoint] = field(default_factory=list)
    heatmap_ccaa: list[HeatmapCcaaCell] = field(default_factory=list)
    estacionalidad: list[EstacionalidadEntry] = field(default_factory=list)


def _mapa_identidad(df: pd.DataFrame) -> dict[str, _ResumenIdentidad]:
    """Construye el mapa de trazabilidad por ``_GROUP_KEY``."""
    summary = _identity_summary(df)
    cols = summary[
        [
            _GROUP_KEY,
            "empresa_id",
            "nif",
            "empresa_ids",
            "nifs",
            "nombres_variantes",
            "es_agrupacion",
        ]
    ]
    mapa: dict[str, _ResumenIdentidad] = {}
    for group_key, rep_id, rep_nif, emp_ids, nifs, variantes, es_agrup in cols.itertuples(
        index=False, name=None
    ):
        mapa[str(group_key)] = _ResumenIdentidad(
            empresa_id=int(rep_id) if pd.notna(rep_id) else None,
            nif=str(rep_nif) if pd.notna(rep_nif) else None,
            empresa_ids=[int(v) for v in emp_ids],
            nifs=[str(v) for v in nifs],
            nombres_variantes=[str(v) for v in variantes],
            es_agrupacion=bool(es_agrup),
        )
    return mapa


def _agregar_competidores(df: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Agrupa adjudicaciones por competidor, ordena y calcula cuotas."""
    g = (
        df.groupby(_GROUP_KEY, sort=False, observed=True)
        .agg(
            empresa=("empresa", "first"),
            count=(_GROUP_KEY, "count"),
            importe=("importe", "sum"),
        )
        .sort_values(["count", "importe"], ascending=False)
        .reset_index()
    )
    total_importe = float(g["importe"].sum(skipna=True))
    # El `or 1.0` solo protege la división: devolverlo decía «1 €» de mercado.
    g["cuota"] = g["importe"] / (total_importe or 1.0) * 100
    return g, total_importe


def _calcular_actividad_temporal(df: pd.DataFrame) -> tuple[dict[str, int], dict[str, str]]:
    """Años distintos con actividad y última fecha de adjudicación por empresa."""
    if "fecha_adjudicacion" not in df.columns:
        return {}, {}
    active_years: dict[str, int] = {}
    dated = df.dropna(subset=["fecha_adjudicacion"]).copy()
    if not dated.empty:
        dated["_activity_year"] = dated["fecha_adjudicacion"].dt.year
        active_years = {
            str(key): max(int(value), 1)
            for key, value in dated.groupby(_GROUP_KEY, observed=True)["_activity_year"]
            .nunique()
            .items()
        }
    last_dates = df.groupby(_GROUP_KEY, observed=True)["fecha_adjudicacion"].max().dropna()
    ultima_map = {str(key): str(value.strftime("%Y-%m-%d")) for key, value in last_dates.items()}
    return active_years, ultima_map


def _calcular_baja_por_empresa(df: pd.DataFrame) -> dict[str, float]:
    """Baja media por empresa sobre el presupuesto efectivo (``VALID_PAIR_LOTE``).

    Denominador = presupuesto REAL de cada fila (el del lote si lo tiene,
    v65_lotes) vía ``presupuesto_efectivo``, no ``l.importe`` del expediente
    completo: la baja es por fila de adjudicación, así que usar el presupuesto
    total sobreestimaría la baja media de cualquier empresa con adjudicaciones
    en expedientes multi-lote. Solo cuentan los pares con el mismo filtro y la
    misma base que ``VALID_PAIR_LOTE`` (``db/sql_fragments.py``): importes
    positivos y un adjudicado que no pase de ``TOLERANCIA_SOBRECOSTE`` veces el
    presupuesto. Más allá es un error de la fuente, y una sola fila así
    (87.095 € sobre un lote de 100 €) hundía la media de una empresa con 1.600
    adjudicaciones a -1.692 %.
    """
    if "importe_adjudicado" not in df.columns or "presupuesto_efectivo" not in df.columns:
        return {}
    adj_col = df.get("importe_adjudicado")
    lic_col = df.get("presupuesto_efectivo")
    if adj_col is None or lic_col is None:
        return {}
    imp_adj = pd.to_numeric(adj_col, errors="coerce")
    imp_lic = pd.to_numeric(lic_col, errors="coerce")
    df_baja = df.copy()
    df_baja["_baja"] = ((1 - imp_adj / imp_lic) * 100).where(
        (imp_lic > 0) & (imp_adj > 0) & (imp_adj <= imp_lic * TOLERANCIA_SOBRECOSTE)
    )
    baja_means = df_baja.groupby(_GROUP_KEY, observed=True)["_baja"].mean()
    return {str(k): float(v) for k, v in baja_means.items() if pd.notna(v)}


def _calcular_organos_por_empresa(df: pd.DataFrame) -> tuple[dict[str, int], dict[str, float]]:
    """Nº de órganos distintos y concentración en el primer órgano por empresa."""
    if "organo_contratacion" not in df.columns:
        return {}, {}
    n_organos_map = {
        str(k): int(v)
        for k, v in df.groupby(_GROUP_KEY, observed=True)["organo_contratacion"].nunique().items()
    }
    pct_top_organo_map: dict[str, float] = {}
    organ_rows = df.dropna(subset=["organo_contratacion"])
    organ_counts = organ_rows.groupby([_GROUP_KEY, "organo_contratacion"], observed=True).size()
    if not organ_counts.empty:
        top_organ = organ_counts.groupby(level=0, observed=True).max()
        group_sizes = df.groupby(_GROUP_KEY, observed=True).size()
        pct_top_organo_map = {
            str(key): float(value)
            for key, value in (top_organ / group_sizes * 100).dropna().items()
        }
    return n_organos_map, pct_top_organo_map


def _calcular_ofertas_y_monopolio(
    df: pd.DataFrame,
) -> tuple[dict[str, float], dict[str, float], float, float | None]:
    """Ofertas medias, % monopolio por empresa, % oferta única global y cobertura.

    Señal de "oferta única" basada en el número REAL de ofertantes
    (``n_ofertas_recibidas``), no en el nº de adjudicatarios: la tabla
    ``adjudicaciones`` solo contiene ganadores, así que contar adjudicatarios
    distintos por licitación da ~1 siempre y no mide competencia. Solo se
    consideran licitaciones que reportan el dato (cobertura parcial según fuente).
    """
    if "n_ofertas_recibidas" not in df.columns:
        return {}, {}, 0.0, None
    ofertas_num = pd.to_numeric(df["n_ofertas_recibidas"], errors="coerce")
    df_of = df.assign(_ofertas=ofertas_num)
    ofertas_map = {
        str(k): float(v)
        for k, v in df_of.groupby(_GROUP_KEY, observed=True)["_ofertas"].mean().items()
        if pd.notna(v)
    }

    lic_id_col = "id_externo" if "id_externo" in df.columns else "licitacion_id"
    if lic_id_col not in df.columns:
        return ofertas_map, {}, 0.0, None

    per_lic = df_of.dropna(subset=["_ofertas"])
    ofertas_por_lic = per_lic.groupby(lic_id_col)["_ofertas"].max()
    lics_con_ofertas = set(ofertas_por_lic.index)
    single_bid_lics = set(ofertas_por_lic[ofertas_por_lic <= 1].index)
    # Misma base que el porcentaje: licitaciones distintas, no filas.
    lics_ambito = int(df[lic_id_col].nunique())
    cobertura_ofertas = (len(lics_con_ofertas) / lics_ambito * 100) if lics_ambito else None

    pct_monopolio_map: dict[str, float] = {}
    if lics_con_ofertas:
        covered = df[df[lic_id_col].isin(lics_con_ofertas)]
        covered_counts = covered.groupby(_GROUP_KEY, observed=True)[lic_id_col].nunique()
        single_counts = (
            covered[covered[lic_id_col].isin(single_bid_lics)]
            .groupby(_GROUP_KEY, observed=True)[lic_id_col]
            .nunique()
            .reindex(covered_counts.index, fill_value=0)
        )
        pct_monopolio_map = {
            str(key): float(value) for key, value in (single_counts / covered_counts * 100).items()
        }

    total_lics = len(lics_con_ofertas)
    pct_unica = (len(single_bid_lics) / total_lics * 100) if total_lics else 0.0
    return ofertas_map, pct_monopolio_map, pct_unica, cobertura_ofertas


def _calcular_metricas_empresas(df: pd.DataFrame) -> _MetricasEmpresas:
    """Agrupa las métricas por empresa y la cobertura de ofertas del ámbito."""
    active_years, ultima_map = _calcular_actividad_temporal(df)
    baja_by_empresa = _calcular_baja_por_empresa(df)
    n_organos_map, pct_top_organo_map = _calcular_organos_por_empresa(df)
    ofertas_map, pct_monopolio_map, pct_unica, cobertura_ofertas = _calcular_ofertas_y_monopolio(df)
    return _MetricasEmpresas(
        active_years=active_years,
        baja_media=baja_by_empresa,
        n_organos=n_organos_map,
        ofertas_medias=ofertas_map,
        pct_monopolio=pct_monopolio_map,
        pct_top_organo=pct_top_organo_map,
        ultima=ultima_map,
        pct_oferta_unica=pct_unica,
        cobertura_ofertas_pct=cobertura_ofertas,
    )


def _construir_entradas(
    top_df: pd.DataFrame,
    identity_by_group: Mapping[str, _ResumenIdentidad],
    metricas: _MetricasEmpresas,
) -> list[CompetitorEntry]:
    """Ensambla las filas tabulares del ranking de competidores."""
    entries: list[CompetitorEntry] = []
    entry_columns = top_df[[_GROUP_KEY, "empresa", "count", "importe", "cuota"]]
    for group_key, empresa, count, importe, cuota in entry_columns.itertuples(
        index=False, name=None
    ):
        key = str(group_key)
        identity = identity_by_group.get(key)
        entries.append(
            CompetitorEntry(
                nombre=str(empresa),
                count=int(count),
                importe=float(importe or 0),
                cuota=float(cuota),
                empresa_id=identity.empresa_id if identity else None,
                nif=identity.nif if identity else None,
                empresa_ids=list(identity.empresa_ids) if identity else [],
                nifs=list(identity.nifs) if identity else [],
                nombres_variantes=list(identity.nombres_variantes) if identity else [],
                es_agrupacion=identity.es_agrupacion if identity else False,
                contratos_por_anio=float(count) / metricas.active_years.get(key, 1),
                importe_medio=float(importe or 0) / max(int(count), 1),
                baja_media=metricas.baja_media.get(key),
                n_organos=int(metricas.n_organos.get(key, 0)),
                ofertas_medias=metricas.ofertas_medias.get(key),
                pct_monopolio=metricas.pct_monopolio.get(key),
                pct_top_organo=metricas.pct_top_organo.get(key, 0.0),
                ultima=metricas.ultima.get(key),
            )
        )
    return entries


def _calcular_pct_pyme(df: pd.DataFrame) -> float:
    """Porcentaje de adjudicaciones a PYMEs en el ámbito."""
    if "es_pyme" not in df.columns or df.empty:
        return 0.0
    pyme_vals = pd.to_numeric(df["es_pyme"], errors="coerce").fillna(0)
    return float(pyme_vals.astype(bool).sum() / len(df) * 100)


def _calcular_visualizaciones(
    df: pd.DataFrame,
    top_df: pd.DataFrame,
    n_organos_map: Mapping[str, int],
) -> _VisualizacionesCompetidores:
    """Calcula scatter, heatmap CCAA x empresa y estacionalidad mensual."""
    scatter_data = [
        ScatterPoint(
            nombre=str(empresa),
            ticket_medio=float(importe or 0) / max(int(count), 1),
            n_organos=int(n_organos_map.get(str(group_key), 1)),
        )
        for group_key, empresa, count, importe in top_df[
            [_GROUP_KEY, "empresa", "count", "importe"]
        ].itertuples(index=False, name=None)
    ]

    # Desglose CCAA x empresa para las empresas listadas (``filters.limit``).
    # El heatmap del front muestra su propio top 10, pero el drill-down de
    # cualquier competidor de la tabla necesita su desglose: limitar a 10 aquí
    # dejaba vacío el panel de detalle para las posiciones 11..N.
    heatmap_ccaa: list[HeatmapCcaaCell] = []
    if "ccaa" in df.columns:
        hm_df = df[df[_GROUP_KEY].isin(top_df[_GROUP_KEY])]
        hm_counts = (
            hm_df.groupby(["ccaa", _GROUP_KEY], observed=True)
            .agg(empresa=("empresa", "first"), count=(_GROUP_KEY, "count"))
            .reset_index()
        )
        heatmap_ccaa = [
            HeatmapCcaaCell(ccaa=str(ccaa), empresa=str(empresa), count=int(count))
            for ccaa, empresa, count in hm_counts[["ccaa", "empresa", "count"]].itertuples(
                index=False, name=None
            )
        ]

    estacionalidad: list[EstacionalidadEntry] = []
    if "fecha_adjudicacion" in df.columns:
        monthly = df.dropna(subset=["fecha_adjudicacion"]).copy()
        if not monthly.empty:
            monthly["_mes"] = monthly["fecha_adjudicacion"].dt.month
            agg_m = (
                monthly.groupby("_mes")
                .agg(_count=(_GROUP_KEY, "count"), _importe=("importe", "sum"))
                .reset_index()
            )
            estacionalidad = [
                EstacionalidadEntry(
                    mes=int(month),
                    count=int(count),
                    importe=float(importe or 0),
                )
                for month, count, importe in agg_m[["_mes", "_count", "_importe"]].itertuples(
                    index=False, name=None
                )
            ]

    return _VisualizacionesCompetidores(
        scatter_data=scatter_data,
        heatmap_ccaa=heatmap_ccaa,
        estacionalidad=estacionalidad,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_competitors(
    filters: CompetitorFilters,
    incluir_graficos: bool = True,
) -> CompetitorResult:
    """Compute competitor rankings, HHI, and single-bid percentage.

    Cuando ``incluir_graficos=False`` omite scatter, heatmap CCAA y
    estacionalidad (devolviendo listas vacías en esos campos): sirve para
    exportaciones tabulares donde esas visualizaciones se descartan.

    Deliberadamente **no** excluye a la organización que consulta, aunque desde
    S2.1 su identidad fiscal se conozca (``organization_nifs``). Esto es
    análisis de mercado: la cuota, el HHI y el porcentaje de oferta única
    describen un mercado del que la propia organización forma parte, y quitarla
    de la muestra daría una concentración que no es la real y una cuota propia
    que nadie podría leer. La exclusión pertenece a las listas que responden
    «con quién ir» y «contra quién se va» —``services/competitive/socios.py``,
    que sí la aplica— y no a la fotografía del mercado.
    """
    if incluir_graficos and filters == _FILTROS_DE_ENTRADA:
        return COMPETIDORES.obtener()
    return _calcular_competidores(filters, incluir_graficos=incluir_graficos)


def _calcular_competidores(
    filters: CompetitorFilters, *, incluir_graficos: bool = True
) -> CompetitorResult:
    log.info("analytics_competitors_start", filters=filters.model_dump(exclude_none=True))
    df, truncado = _load_df(filters)

    if df.empty or "empresa" not in df.columns:
        log.info("analytics_competitors_done", total=0, truncado=truncado)
        return CompetitorResult(truncado=truncado)

    total = len(df)
    identity_by_group = _mapa_identidad(df)
    g, total_importe = _agregar_competidores(df)
    top_df = g.head(filters.limit)
    metricas = _calcular_metricas_empresas(df)
    entries = _construir_entradas(top_df, identity_by_group, metricas)
    hhi = _compute_hhi(g["cuota"])
    pct_pyme = _calcular_pct_pyme(df)
    visualizaciones = (
        _calcular_visualizaciones(df, top_df, metricas.n_organos)
        if incluir_graficos
        else _VisualizacionesCompetidores()
    )

    result = CompetitorResult(
        competitors=entries,
        hhi=hhi,
        pct_oferta_unica=metricas.pct_oferta_unica,
        cobertura_ofertas_pct=metricas.cobertura_ofertas_pct,
        total_adjudicaciones=total,
        total_empresas=len(g),
        importe_total=total_importe,
        scatter_data=visualizaciones.scatter_data,
        heatmap_ccaa=visualizaciones.heatmap_ccaa,
        pct_pyme=pct_pyme,
        estacionalidad=visualizaciones.estacionalidad,
        truncado=truncado,
    )
    log.info("analytics_competitors_done", total=total, hhi=hhi, truncado=truncado)
    return result


#: Lo que pide la pantalla al abrirse: el mercado entero, sin filtros.
_FILTROS_DE_ENTRADA = CompetitorFilters(limit=100)

COMPETIDORES = Precalculo(
    "cm_competidores_v2",
    TypeAdapter(CompetitorResult),
    lambda: _calcular_competidores(_FILTROS_DE_ENTRADA),
)
