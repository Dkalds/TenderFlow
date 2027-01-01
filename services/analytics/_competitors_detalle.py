"""Qué hace cada competidor y cómo se reparte el ámbito, sobre las filas ya resueltas.

Lo que la portada de Competencia enseña además del ranking: actividad mes a mes,
con qué gana cada uno, quién le compra, los últimos contratos, quién domina en
cada segmento y el mismo periodo del año anterior. Todo sale de las mismas filas
que ``services/analytics/competitors.py`` carga una vez, así que cuadra con él.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from services.classification import cpv_nombre
from shared.dates import ANIO_MINIMO_PLAUSIBLE

GROUP_KEY = "_competitor_key"

#: Meses que lleva la actividad: un año cabe en el resumen de una empresa.
MESES_DE_ACTIVIDAD = 12
_ULTIMOS = 12
_ORGANOS_POR_EMPRESA = 3
_SEGMENTOS_POR_DIMENSION = 20
_LIDERES = 3

Dimension = Literal["ccaa", "organo", "cpv", "tecnologia"]


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class Parte(BaseModel):
    """Una parte de lo adjudicado: una tecnología o un órgano."""

    valor: str
    count: int
    importe: float


class ContratoGanado(BaseModel):
    """Una adjudicación con quien la ganó, para enseñarla y poder abrirla."""

    licitacion_id: str
    titulo: str | None
    organo: str | None
    empresa: str
    importe: float | None
    fecha: str | None


class MesDeActividad(BaseModel):
    """Adjudicaciones de un mes concreto (``AAAA-MM``)."""

    mes: str
    count: int
    importe: float


class LiderDeSegmento(BaseModel):
    """Una de las empresas que más importe ganan en un segmento."""

    empresa: str
    cuota: float


class SegmentoCompetencia(BaseModel):
    """Cómo se reparte una comunidad, un órgano, un tipo de trabajo o una tecnología."""

    dimension: Dimension
    valor: str
    nombre: str
    """El valor en palabras: la clase CPV lleva su denominación oficial."""

    count: int
    importe: float
    hhi: float
    baja_media: float | None
    comparables: int
    lideres: list[LiderDeSegmento]


class EntradaAnterior(BaseModel):
    """Lo que ganó la misma empresa en el periodo anterior."""

    count: int
    importe: float


class DetalleCompetidor(BaseModel):
    """Lo que la portada enseña de una empresa además de su fila del ranking.

    Vacío cuando se pide el ranking solo (``incluir_graficos=False``).
    """

    organos: list[Parte] = Field(default_factory=list)
    """Los que más le compran, por importe."""

    tecnologias: list[Parte] = Field(default_factory=list)
    actividad: list[int] = Field(default_factory=list)
    """Contratos de cada mes, en el orden de ``CompetitorResult.meses``."""

    mayor: ContratoGanado | None = None
    anterior: EntradaAnterior | None = None


class CompetidorAusente(BaseModel):
    """Ganó en el periodo anterior y en este no ha ganado nada."""

    nombre: str
    count: int
    importe: float


class PeriodoAnterior(BaseModel):
    """El mismo tramo del calendario, un año (o los que haga falta) antes."""

    desde: str
    hasta: str
    total_adjudicaciones: int
    total_empresas: int
    importe_total: float
    hhi: float
    baja_media: float | None
    comparables: int
    pct_oferta_unica: float | None
    cobertura_ofertas_pct: float
    ya_no_ganan: list[CompetidorAusente] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Periodos
# ---------------------------------------------------------------------------


def ventana_anterior(desde: date | None, hasta: date | None, hoy: date) -> tuple[date, date] | None:
    """El mismo tramo del calendario, los años enteros que hagan falta antes.

    Se comparan las mismas fechas y no los N días previos porque la contratación
    pública es estacional: un trimestre contra el anterior mide el calendario.
    Un tramo que aún no ha acabado se corta en hoy, para no compararlo con uno
    entero. Sin principio, o con un año a medio teclear, no hay tramo que mover.
    """
    fin = min(hasta or hoy, hoy)
    if desde is None or desde > fin or desde.year < ANIO_MINIMO_PLAUSIBLE:
        return None

    def antes(dia: date, anios: int) -> date:
        movido: date = (pd.Timestamp(dia) - pd.DateOffset(years=anios)).date()
        return movido

    anios = 1
    while antes(fin, anios) > desde:
        anios += 1
    return antes(desde, anios), min(antes(fin, anios), desde - timedelta(days=1))


def meses_del_periodo(
    fechas: pd.Series, desde: date | None, hasta: date | None, hoy: date
) -> list[str]:
    """Los últimos meses del periodo (``AAAA-MM``), como mucho :data:`MESES_DE_ACTIVIDAD`."""
    fin = pd.Period(min(hasta or hoy, hoy), freq="M")
    primera = desde or fechas.min()
    inicio = fin if pd.isna(primera) else pd.Period(f"{primera:%Y-%m}", freq="M")
    meses = pd.period_range(max(inicio, fin - MESES_DE_ACTIVIDAD + 1), fin, freq="M")
    return [str(mes) for mes in meses]


# ---------------------------------------------------------------------------
# Cálculo
# ---------------------------------------------------------------------------


def media(valores: pd.Series) -> float | None:
    """La media, o ``None`` si no hay ningún valor que promediar."""
    m = valores.mean()
    return float(m) if pd.notna(m) else None


def indice_hhi(importes: pd.Series) -> float:
    """Herfindahl (0-10.000) de una serie de importes, uno por empresa."""
    total = float(importes.sum())
    return float(((importes / total * 100) ** 2).sum()) if total else 0.0


def por_tecnologia(df: pd.DataFrame, permitidas: Collection[str]) -> pd.DataFrame:
    """Una fila por contrato y tecnología; un contrato con dos cuenta en las dos.

    ``permitidas`` son las del ámbito: un contrato de SAP que además lleva nube no
    convierte la nube en parte de un mercado que solo pide SAP.
    """
    exploded = df.assign(tecnologia=df["tecnologia"].astype("string").str.split(",")).explode(
        "tecnologia", ignore_index=True
    )
    exploded["tecnologia"] = exploded["tecnologia"].astype("string").str.strip()
    validas = exploded["tecnologia"].fillna("").ne("")
    if permitidas:
        validas &= exploded["tecnologia"].isin(list(permitidas))
    return exploded[validas]


def _partes(df: pd.DataFrame, columna: str, maximo: int | None = None) -> dict[str, list[Parte]]:
    """Lo que cada empresa gana por ``columna``, de más a menos importe."""
    tabla = (
        df.dropna(subset=[columna])
        .groupby([GROUP_KEY, columna], observed=True)
        .agg(count=("licitacion_id", "size"), importe=("importe", "sum"))
        .reset_index()
        .sort_values(["importe", "count", columna], ascending=[False, False, True])
    )
    partes: dict[str, list[Parte]] = {}
    for clave, valor, count, importe in tabla.itertuples(index=False, name=None):
        suyas = partes.setdefault(str(clave), [])
        if maximo is None or len(suyas) < maximo:
            suyas.append(Parte(valor=str(valor), count=count, importe=importe))
    return partes


def _texto(valor: object) -> str | None:
    return str(valor) if isinstance(valor, str) and valor.strip() else None


def contratos(df: pd.DataFrame) -> list[ContratoGanado]:
    """Las filas de ``df`` como contratos, en su orden."""
    columnas = [
        *("licitacion_id", "titulo", "organo_contratacion"),
        *("empresa", "importe", "fecha_adjudicacion"),
    ]
    return [
        ContratoGanado(
            licitacion_id=str(licitacion_id),
            titulo=_texto(titulo),
            organo=_texto(organo),
            empresa=str(empresa),
            importe=float(importe) if pd.notna(importe) else None,
            fecha=f"{fecha:%Y-%m-%d}" if pd.notna(fecha) else None,
        )
        for licitacion_id, titulo, organo, empresa, importe, fecha in df[columnas].itertuples(
            index=False, name=None
        )
    ]


def ultimos_contratos(df: pd.DataFrame) -> list[ContratoGanado]:
    """Los últimos que se han adjudicado en el ámbito, el más reciente primero."""
    recientes = df.dropna(subset=["fecha_adjudicacion"]).sort_values(
        ["fecha_adjudicacion", "importe", "licitacion_id"], ascending=[False, False, True]
    )
    return contratos(recientes.head(_ULTIMOS))


class DetallePorEmpresa:
    """Lo que hace cada empresa, calculado de una vez para todas las del ranking."""

    def __init__(
        self, df: pd.DataFrame, tecnologias: pd.DataFrame, previas: pd.DataFrame, meses: list[str]
    ) -> None:
        self._organos = _partes(df, "organo_contratacion", _ORGANOS_POR_EMPRESA)
        self._tecnologias = _partes(tecnologias, "tecnologia")
        por_mes = (
            df.groupby([GROUP_KEY, "_mes"], observed=True)
            .size()
            .unstack(fill_value=0)
            .reindex(columns=meses, fill_value=0)
        )
        self._sin_actividad = [0] * len(meses)
        self._actividad = dict(
            zip(por_mes.index.astype(str), por_mes.to_numpy().tolist(), strict=True)
        )
        con_importe = df.dropna(subset=["importe"]).sort_values(
            ["importe", "licitacion_id"], ascending=[False, True]
        )
        mayores = con_importe.drop_duplicates(GROUP_KEY)
        self._mayor = dict(zip(mayores[GROUP_KEY].astype(str), contratos(mayores), strict=True))
        self._anterior = {
            str(clave): EntradaAnterior(count=count, importe=importe)
            for clave, _nombre, count, importe in (
                _por_empresa(previas).itertuples(name=None) if len(previas) else ()
            )
        }

    def de(self, clave: str) -> DetalleCompetidor:
        return DetalleCompetidor(
            organos=self._organos.get(clave, []),
            tecnologias=self._tecnologias.get(clave, []),
            actividad=self._actividad.get(clave, self._sin_actividad),
            mayor=self._mayor.get(clave),
            anterior=self._anterior.get(clave),
        )


def _por_empresa(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby(GROUP_KEY, observed=True).agg(
        nombre=("empresa", "first"), count=("licitacion_id", "size"), importe=("importe", "sum")
    )


def meses_de_actividad(df: pd.DataFrame, meses: list[str]) -> list[MesDeActividad]:
    """El ámbito entero mes a mes; un mes sin adjudicaciones es un cero medido."""
    por_mes = df.groupby("_mes").agg(count=("licitacion_id", "size"), importe=("importe", "sum"))
    return [
        MesDeActividad(mes=mes, count=count, importe=importe)
        for mes, count, importe in por_mes.reindex(meses, fill_value=0).itertuples(name=None)
    ]


def segmentos(df: pd.DataFrame, tecnologias: pd.DataFrame) -> list[SegmentoCompetencia]:
    """Quién domina en cada comunidad, órgano, clase CPV y tecnología del ámbito."""
    # Las cuatro cifras de la clase: con la división («72») todo cae en dos filas.
    clases = df.assign(clase=df["cpv"].astype("string").str.strip().str[:4])
    clases = clases[clases["clase"].str.fullmatch(r"\d{4}").fillna(False)]
    cortes: tuple[tuple[Dimension, pd.DataFrame, str], ...] = (
        ("ccaa", df, "ccaa"),
        ("organo", df, "organo_contratacion"),
        ("cpv", clases, "clase"),
        ("tecnologia", tecnologias, "tecnologia"),
    )
    return [
        segmento
        for dimension, tabla, columna in cortes
        for segmento in _segmentos_de(dimension, tabla, columna)
    ]


def _segmentos_de(
    dimension: Dimension, df: pd.DataFrame, columna: str
) -> list[SegmentoCompetencia]:
    tabla = df.dropna(subset=[columna])
    if tabla.empty:
        return []
    totales = (
        tabla.groupby(columna, observed=True)
        .agg(
            count=("licitacion_id", "size"),
            importe=("importe", "sum"),
            baja_media=("_baja", "mean"),
            comparables=("_baja", "count"),
        )
        .sort_values(["importe", "count"], ascending=False)
        .head(_SEGMENTOS_POR_DIMENSION)
    )
    de_empresas = (
        tabla[tabla[columna].isin(totales.index)]
        .groupby([columna, GROUP_KEY], observed=True)
        .agg(nombre=("empresa", "first"), importe=("importe", "sum"))
        .sort_values("importe", ascending=False)
    )
    resultado = []
    for valor, count, importe, baja_media, comparables in totales.itertuples(name=None):
        empresas = de_empresas.loc[valor]
        lideres = empresas[(empresas["importe"] > 0) & (importe > 0)].head(_LIDERES)
        resultado.append(
            SegmentoCompetencia(
                dimension=dimension,
                valor=str(valor),
                nombre=(cpv_nombre(str(valor)) if dimension == "cpv" else None) or str(valor),
                count=count,
                importe=importe,
                hhi=indice_hhi(empresas["importe"]),
                baja_media=float(baja_media) if pd.notna(baja_media) else None,
                comparables=comparables,
                lideres=[
                    LiderDeSegmento(empresa=str(nombre), cuota=suyo / importe * 100)
                    for nombre, suyo in lideres[["nombre", "importe"]].itertuples(
                        index=False, name=None
                    )
                ],
            )
        )
    return resultado


def periodo_anterior(
    previas: pd.DataFrame,
    actuales: pd.DataFrame,
    ventana: tuple[date, date],
    con_ofertas: pd.Series,
) -> PeriodoAnterior:
    """Las cifras del ámbito en ``ventana`` y quién dejó de ganar desde entonces."""
    empresas = _por_empresa(previas)
    ausentes = empresas[~empresas.index.isin(actuales[GROUP_KEY].unique())].sort_values(
        ["count", "importe"], ascending=False
    )
    return PeriodoAnterior(
        desde=ventana[0].isoformat(),
        hasta=ventana[1].isoformat(),
        total_adjudicaciones=len(previas),
        total_empresas=len(empresas),
        importe_total=float(empresas["importe"].sum()),
        hhi=indice_hhi(empresas["importe"]),
        baja_media=media(previas["_baja"]),
        comparables=int(previas["_baja"].count()),
        pct_oferta_unica=float((con_ofertas <= 1).mean() * 100) if len(con_ofertas) else None,
        cobertura_ofertas_pct=len(con_ofertas) / previas["licitacion_id"].nunique() * 100,
        ya_no_ganan=[
            CompetidorAusente(nombre=str(nombre), count=count, importe=importe)
            for nombre, count, importe in ausentes.head(3).itertuples(index=False, name=None)
        ],
    )
