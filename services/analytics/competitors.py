"""Competitor analytics — market share, HHI, bidder rankings."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.adjudicaciones import LIMITE_COMPETIDORES
from db.repositories.base import csv_values
from db.sql_fragments import TOLERANCIA_SOBRECOSTE
from observability.logging import get_logger
from services.adjudicaciones import load_for_competitors
from services.analytics import _competitors_detalle as detalle
from services.analytics._competitors_detalle import GROUP_KEY as _GROUP_KEY
from services.analytics._competitors_detalle import (
    ContratoGanado,
    DetalleCompetidor,
    MesDeActividad,
    PeriodoAnterior,
    SegmentoCompetencia,
    indice_hhi,
    media,
)
from services.normalization import nif_de_relleno, normalize_nif, parse_ute_members
from services.precalculo import Precalculo
from shared.dates import ANIO_MINIMO_PLAUSIBLE, hoy_peninsular
from shared.normalization import NIF_TEXTOS_DE_RELLENO

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


#: Por qué se ordena el ranking, que es también por qué se corta en ``limit``.
Orden = Literal["contratos", "importe"]


class CompetitorFilters(BaseModel):
    """Query filters for competitor analysis."""

    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    ccaa: str | None = None
    tecnologia: str | None = None
    estado: str | None = None
    importe_min: float | None = None
    limit: int = 20
    orden: Orden = "contratos"


class CompetitorEntry(DetalleCompetidor):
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
    comparables: int = 0
    """Contratos con presupuesto comparable: los que promedia ``baja_media``."""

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
    importe: float = 0.0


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

    ``None`` es «sin medir» —no hay adjudicaciones en el ámbito— y ``0.0`` es
    «medido, y ninguna lo trae». El consumidor se abstiene en los dos casos,
    pero solo en el segundo tiene algo que contar.
    """

    total_adjudicaciones: int = 0
    total_empresas: int = 0
    importe_total: float = 0.0
    scatter_data: list[ScatterPoint] = Field(default_factory=list)
    heatmap_ccaa: list[HeatmapCcaaCell] = Field(default_factory=list)
    pct_pyme: float = 0.0
    """Sobre todas las adjudicaciones: lo no declarado cuenta como «no es pyme».

    Se conserva para quien ya la lee. Para enseñarla, ``pct_pyme_declaradas``.
    """

    pct_pyme_declaradas: float | None = None
    """Sobre las adjudicaciones que declaran si el adjudicatario es pyme.

    ``None`` si ninguna lo declara.
    """

    cobertura_pyme_pct: float | None = None
    """Qué parte de las adjudicaciones declara si es pyme: la base de ``pct_pyme_declaradas``.

    ``None`` y ``0.0`` significan lo mismo que en ``cobertura_ofertas_pct``. Se mide en
    filas de adjudicación porque así se cuenta el porcentaje al que acompaña.
    """

    estacionalidad: list[EstacionalidadEntry] = Field(default_factory=list)
    baja_media: float | None = None
    """Media de las adjudicaciones con presupuesto comparable, no de las empresas."""

    comparables: int = 0
    primera_fecha: str | None = None
    """La adjudicación más antigua de las contadas: hasta dónde llega si ``truncado``."""

    meses: list[MesDeActividad] = Field(default_factory=list)
    """Los últimos doce meses del periodo, o los que tenga."""

    ultimos: list[ContratoGanado] = Field(default_factory=list)
    segmentos: list[SegmentoCompetencia] = Field(default_factory=list)
    anterior: PeriodoAnterior | None = None
    """El mismo tramo del año anterior.

    ``None`` si el filtro no tiene principio, si no hay adjudicaciones ahora o no las
    hubo entonces, o si uno de los dos tramos llega a ``limite_filas``: comparar una muestra con un
    periodo entero daría un cambio que no existe.
    """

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


#: Lo que se usa de cada adjudicación; una columna que la carga no traiga queda vacía.
_COLUMNAS = (
    *("licitacion_id", "nombre", "nif", "empresa_id", "es_pyme", "importe_adjudicado"),
    *("fecha_adjudicacion", "ccaa", "n_ofertas_recibidas", "organo_contratacion", "tecnologia"),
    *("estado", "importe_licitacion", "cpv", "titulo", "presupuesto_efectivo"),
    *("empresa_nombre_master", "empresa_nif_master", "empresa_grupo_id", "empresa_grupo_master"),
)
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
    curated = {nif: nombre for nif, (_key, nombre) in _CURATED_GROUPS_BY_NIF.items()}
    curated_names = df["_nif_key"].map(curated).astype("string")
    return _clean_text(df["empresa_grupo_master"]).combine_first(curated_names)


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

    return resolve_identity_for_rows(
        nombres=[str(v) if pd.notna(v) else None for v in effective_name],
        nifs=[str(v) if pd.notna(v) else None for v in effective_nif],
        empresa_ids=_optional_ints(df["_empresa_id_key"]),
        grupo_ids=_optional_ints(pd.to_numeric(df["empresa_grupo_id"], errors="coerce")),
        placeholder_nifs=sorted(_INVALID_NIF_KEYS),
        curated_groups={nif: key for nif, (key, _nombre) in _CURATED_GROUPS_BY_NIF.items()},
    )


def _preferred_names(df: pd.DataFrame) -> dict[str, str]:
    """Choose a stable display name, preferring master names over raw aliases."""
    candidates = pd.concat(
        [
            df[[_GROUP_KEY, column]].rename(columns={column: "candidate"}).assign(priority=priority)
            for priority, column in enumerate(
                ("_corporate_group_name", "_master_name", "_raw_name")
            )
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
    prepared["_raw_name"] = _clean_text(df["nombre"])
    prepared["_master_name"] = _clean_text(df["empresa_nombre_master"])
    effective_name = prepared["_master_name"].combine_first(prepared["_raw_name"])

    prepared["_master_nif"] = _clean_text(df["empresa_nif_master"])
    effective_nif = prepared["_master_nif"].combine_first(_clean_text(df["nif"]))
    # `0` o `*****0413**` no identifican a nadie: como clave juntaban licitadores
    # distintos en un competidor. Fuera antes de la clave y del SQL de identidad,
    # cuya lista de placeholders es literal y no ve el enmascarado.
    de_relleno = effective_nif.map(lambda v: isinstance(v, str) and nif_de_relleno(v))
    effective_nif = effective_nif.mask(de_relleno.astype(bool))
    prepared["_nif_key"] = _normalise_nif_keys(effective_nif)
    prepared["_corporate_group_name"] = _corporate_group_name(prepared)

    prepared["_empresa_id_key"] = pd.to_numeric(df["empresa_id"], errors="coerce").astype("Int64")
    prepared[_GROUP_KEY] = pd.Categorical(
        _sql_identity_keys(prepared, effective_name, effective_nif)
    )

    name_map = _preferred_names(prepared)
    prepared["empresa"] = (
        prepared[_GROUP_KEY].astype("string").map(name_map).fillna("Empresa sin identificar")
    )
    return prepared.drop(columns=["_master_name", "_corporate_group_name"])


def cargar_adjudicaciones_resueltas(
    *, ccaa: str | None = None, cpv: str | None = None
) -> tuple[pd.DataFrame, bool]:
    """Adjudicaciones del segmento **con la identidad de empresa resuelta**, y si se truncó.

    `empresa_key` no sale del SQL: la calcula `_prepare_company_identity`
    (componentes conexos en SQL sobre NIF y nombre normalizados), así que cualquier consumidor
    que agrupe por ella tiene que pasar por aquí. Agrupar sobre las filas
    crudas del repositorio era un `KeyError: 'empresa_key'`, es decir un 500.

    ``cpv`` es un prefijo y se aplica en SQL, antes del tope de filas. El
    segundo elemento es la misma señal de truncado que ``CompetitorResult``.
    """
    df, truncado = _load_df(CompetitorFilters(ccaa=ccaa), cpv_prefijo=cpv)
    if df.empty:
        return df, truncado

    # Adaptación de nombres, no cálculo nuevo. `services/partners.py` se
    # escribió contra un DataFrame que ningún cargador producía —era código sin
    # consumidor hasta F3.3—, así que documenta `empresa_key`, `nombre_canonico`
    # e `id` mientras la identidad resuelta se llama `_competitor_key` y el
    # nombre preferido `empresa`. Traducir aquí, en el borde, evita que dos
    # módulos discutan sobre cómo se llama la misma columna.
    adaptado = df.assign(
        empresa_key=df[_GROUP_KEY].astype("string"),
        nombre_canonico=df["empresa"],
        # `id` sólo se usa para contar filas; la clave del expediente sirve y no
        # obliga a proyectar la primaria de `adjudicaciones`.
        id=df["licitacion_id"],
        # `es_ute` no es una columna de la tabla: se deduce del nombre del
        # adjudicatario, que es de donde `build_partnership_graph` ya la saca.
        es_ute=_clean_text(df["nombre"]).apply(lambda n: len(parse_ute_members(n)) >= 2),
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
    df, truncado = _cargar_filas(filters, cpv_prefijo=cpv_prefijo)
    # Una sola clave analítica combina maestro, CIF y nombre normalizados.
    return (df if df.empty else _prepare_company_identity(df)), truncado


def _cargar_filas(
    filters: CompetitorFilters, *, cpv_prefijo: str | None = None
) -> tuple[pd.DataFrame, bool]:
    """Las filas de ``_load_df`` antes de resolver la identidad de empresa."""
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
    if not rows:
        return pd.DataFrame(), truncado
    df = pd.DataFrame(rows, columns=_COLUMNAS)
    fechas = pd.to_datetime(df["fecha_adjudicacion"], errors="coerce", utc=True)
    # Las fuentes publican alguna del año 26 o de 2033: cuenta como sin fecha.
    plausibles = fechas.between(
        pd.Timestamp(f"{ANIO_MINIMO_PLAUSIBLE}-01-01", tz="UTC"),
        pd.Timestamp(hoy_peninsular() + timedelta(days=1), tz="UTC"),
        inclusive="left",
    )
    df["fecha_adjudicacion"] = fechas.where(plausibles)
    df["importe"] = pd.to_numeric(df["importe_adjudicado"], errors="coerce")
    return df, truncado


def _cargar_con_anterior(
    filters: CompetitorFilters, ventana: tuple[date, date] | None
) -> tuple[pd.DataFrame, pd.DataFrame, bool]:
    """Las filas del periodo, las de ``ventana`` y si el periodo se truncó.

    La identidad se resuelve sobre las dos juntas: por separado, la misma empresa
    podía salir con una clave distinta en cada una y nadie se compararía consigo.
    """
    df, truncado = _cargar_filas(filters)
    previas = pd.DataFrame()
    if ventana and not df.empty and not truncado:
        previas, corto = _cargar_filas(
            filters.model_copy(update={"fecha_desde": ventana[0], "fecha_hasta": ventana[1]})
        )
        if corto:
            previas = pd.DataFrame()
    if df.empty:
        return df, previas, truncado
    todas = _prepare_company_identity(
        pd.concat(
            [
                tabla.assign(_previa=es)
                for tabla, es in ((df, False), (previas, True))
                if len(tabla)
            ],
            ignore_index=True,
        )
    )
    todas["_baja"] = _baja(todas)
    # Señal de "oferta única" basada en el número REAL de ofertantes
    # (``n_ofertas_recibidas``), no en el nº de adjudicatarios: la tabla
    # ``adjudicaciones`` solo contiene ganadores, así que contar adjudicatarios
    # distintos por licitación da ~1 siempre y no mide competencia. Solo se
    # consideran licitaciones que reportan el dato (cobertura parcial según fuente).
    todas["_ofertas"] = pd.to_numeric(todas["n_ofertas_recibidas"], errors="coerce")
    por_licitacion = todas.groupby(["_previa", "licitacion_id"])["_ofertas"]
    todas["_ofertas_licitacion"] = por_licitacion.transform("max")
    es_previa = todas["_previa"]
    return todas[~es_previa].copy(), todas[es_previa].copy(), truncado


def _baja(df: pd.DataFrame) -> pd.Series:
    """Baja de cada fila (%) sobre el presupuesto efectivo (``VALID_PAIR_LOTE``).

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
    imp_adj = df["importe"]
    imp_lic = pd.to_numeric(df["presupuesto_efectivo"], errors="coerce")
    return ((1 - imp_adj / imp_lic) * 100).where(
        (imp_lic > 0) & (imp_adj > 0) & (imp_adj <= imp_lic * TOLERANCIA_SOBRECOSTE)
    )


def _con_ofertas(df: pd.DataFrame) -> pd.Series:
    """Ofertas de cada licitación distinta de ``df`` que reporta el dato."""
    return df.drop_duplicates("licitacion_id")["_ofertas_licitacion"].dropna()


def _entrada(grupo: pd.DataFrame, cuota: float) -> CompetitorEntry:
    """Fila del ranking de un competidor, a partir de sus adjudicaciones."""
    count, importe = len(grupo), float(grupo["importe"].sum())
    empresa_ids = _unique_ints(grupo["_empresa_id_key"])
    nifs = _unique_strings(grupo["_nif_key"])
    variantes = _unique_strings(grupo["_raw_name"])
    fechas = grupo["fecha_adjudicacion"].dropna()
    por_organo = grupo["organo_contratacion"].value_counts()
    con_ofertas = _con_ofertas(grupo)
    return CompetitorEntry(
        nombre=str(grupo["empresa"].iloc[0]),
        count=count,
        importe=importe,
        cuota=cuota,
        empresa_id=empresa_ids[0] if len(empresa_ids) == 1 else None,
        nif=[*_unique_strings(grupo["_master_nif"]), *nifs][0] if len(nifs) == 1 else None,
        empresa_ids=empresa_ids,
        nifs=nifs,
        nombres_variantes=variantes,
        es_agrupacion=max(len(empresa_ids), len(nifs), len(variantes)) > 1,
        contratos_por_anio=count / max(fechas.dt.year.nunique(), 1),
        importe_medio=importe / count,
        baja_media=media(grupo["_baja"]),
        comparables=int(grupo["_baja"].count()),
        n_organos=len(por_organo),
        ofertas_medias=media(grupo["_ofertas"]),
        pct_monopolio=float((con_ofertas <= 1).mean() * 100) if len(con_ofertas) else None,
        pct_top_organo=float(por_organo.max() / count * 100) if len(por_organo) else 0.0,
        ultima=fechas.max().strftime("%Y-%m-%d") if len(fechas) else None,
    )


def _calcular_visualizaciones(result: CompetitorResult, df: pd.DataFrame, top: pd.Index) -> None:
    """Rellena scatter, heatmap CCAA x empresa y estacionalidad mensual."""
    result.scatter_data = [
        ScatterPoint(nombre=e.nombre, ticket_medio=e.importe_medio, n_organos=e.n_organos)
        for e in result.competitors
    ]
    # Desglose CCAA x empresa para las empresas listadas (``filters.limit``).
    # El heatmap del front muestra su propio top 10, pero el drill-down de
    # cualquier competidor de la tabla necesita su desglose: limitar a 10 aquí
    # dejaba vacío el panel de detalle para las posiciones 11..N.
    por_ccaa = (
        df[df[_GROUP_KEY].isin(top)]
        .groupby(["ccaa", _GROUP_KEY], observed=True)
        .agg(empresa=("empresa", "first"), count=(_GROUP_KEY, "count"), importe=("importe", "sum"))
        .reset_index("ccaa")
    )
    result.heatmap_ccaa = [
        HeatmapCcaaCell.model_validate(celda) for celda in por_ccaa.to_dict("records")
    ]
    por_mes = (
        df.groupby(df["fecha_adjudicacion"].dt.month.rename("mes"))
        .agg(count=(_GROUP_KEY, "count"), importe=("importe", "sum"))
        .reset_index()
    )
    result.estacionalidad = [
        EstacionalidadEntry.model_validate(mes) for mes in por_mes.to_dict("records")
    ]


def _completar_detalle(
    result: CompetitorResult,
    df: pd.DataFrame,
    previas: pd.DataFrame,
    top: pd.Index,
    filters: CompetitorFilters,
    hoy: date,
) -> None:
    """Rellena lo que hace cada empresa y cómo se reparte el ámbito."""
    fechas = df["fecha_adjudicacion"]
    desde = filters.fecha_desde
    if result.truncado and fechas.notna().any():
        # El mes en el que se corta la muestra está a medias, y los de antes no vinieron.
        desde = (fechas.min() + pd.offsets.MonthBegin()).date()
    meses = detalle.meses_del_periodo(fechas, desde, filters.fecha_hasta, hoy)
    con_mes = df.assign(_mes=fechas.dt.strftime("%Y-%m"))
    tecnologias = detalle.por_tecnologia(df, csv_values(filters.tecnologia))
    empresas = detalle.DetallePorEmpresa(con_mes, tecnologias, previas, meses)
    result.competitors = [
        entrada.model_copy(update=dict(empresas.de(str(clave))))
        for clave, entrada in zip(top, result.competitors, strict=True)
    ]
    result.baja_media = media(df["_baja"])
    result.comparables = int(df["_baja"].count())
    result.primera_fecha = f"{fechas.min():%Y-%m-%d}" if fechas.notna().any() else None
    result.meses = detalle.meses_de_actividad(con_mes, meses)
    result.ultimos = detalle.ultimos_contratos(df)
    result.segmentos = detalle.segmentos(df, tecnologias)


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
    hoy = hoy_peninsular()
    # También al exportar: las filas de antes deciden qué nombres son la misma empresa, y sin
    # ellas el fichero podía separar en dos a la que la pantalla enseña junta.
    ventana = detalle.ventana_anterior(filters.fecha_desde, filters.fecha_hasta, hoy)
    df, previas, truncado = _cargar_con_anterior(filters, ventana)

    if df.empty:
        log.info("analytics_competitors_done", total=0, truncado=truncado)
        return CompetitorResult(truncado=truncado)

    con_ofertas = _con_ofertas(df)
    es_pyme = pd.to_numeric(df["es_pyme"], errors="coerce").dropna()

    claves = ["importe", "count"] if filters.orden == "importe" else ["count", "importe"]
    ranking = (
        df.groupby(_GROUP_KEY, sort=False, observed=True)
        .agg(count=(_GROUP_KEY, "count"), importe=("importe", "sum"))
        .sort_values(claves, ascending=False)
    )
    importe_total = float(ranking["importe"].sum())
    # El `or 1.0` solo protege la división: devolverlo decía «1 €» de mercado.
    cuotas = ranking["importe"] / (importe_total or 1.0) * 100
    top = ranking.index[: filters.limit]
    grupos = df[df[_GROUP_KEY].isin(top)].groupby(_GROUP_KEY, observed=True)

    result = CompetitorResult(
        competitors=[_entrada(grupos.get_group(key), float(cuotas[key])) for key in top],
        hhi=indice_hhi(ranking["importe"]),
        pct_oferta_unica=float((con_ofertas <= 1).mean() * 100) if len(con_ofertas) else 0.0,
        # Misma base que el porcentaje: licitaciones distintas, no filas.
        cobertura_ofertas_pct=len(con_ofertas) / df["licitacion_id"].nunique() * 100,
        total_adjudicaciones=len(df),
        total_empresas=len(ranking),
        importe_total=importe_total,
        pct_pyme=float(es_pyme.astype(bool).sum() / len(df) * 100),
        pct_pyme_declaradas=float(es_pyme.astype(bool).mean() * 100) if len(es_pyme) else None,
        cobertura_pyme_pct=len(es_pyme) / len(df) * 100,
        truncado=truncado,
    )
    if incluir_graficos:
        _calcular_visualizaciones(result, df, top)
        _completar_detalle(result, df, previas, top, filters, hoy)
        if ventana and len(previas):
            result.anterior = detalle.periodo_anterior(previas, df, ventana, _con_ofertas(previas))
    log.info("analytics_competitors_done", total=len(df), hhi=result.hhi, truncado=truncado)
    return result


#: Lo que pide la pantalla con el mercado entero, sin filtros.
_FILTROS_DE_ENTRADA = CompetitorFilters(limit=500, orden="importe")

COMPETIDORES = Precalculo(
    "cm_competidores_v5",
    TypeAdapter(CompetitorResult),
    lambda: _calcular_competidores(_FILTROS_DE_ENTRADA),
)
