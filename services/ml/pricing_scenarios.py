"""Escenarios V1 de precio basados exclusivamente en distribuciones observadas.

No estima P(ganar): el histórico solo contiene adjudicatarios y no ofrece
labels de ofertas perdedoras vinculadas al portfolio del usuario. La salida
expone tamaño muestral, cohorte usada y cuantiles para evitar falsa precisión.

**Por lote (S3.1).** Un expediente dividido en lotes no se puja entero: se puja
un lote, con su presupuesto. Con ``lote_id`` el denominador de los tres
escenarios es el importe **de ese lote** y no el del expediente.

**Por competencia.** Lo que más mueve la baja es cuántos se presentan, y no se sabe al
ofertar. Por eso se da una estimación por banda de ofertas, con su ``n``, y aparte lo
probable que es cada banda donde está comprobado. Ni sabiendo el número real se estrecha
mucho el intervalo: p10-p90 pasa de 38 a 33 puntos (2027-01-01).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, NamedTuple, Protocol, TypedDict

import numpy as np
from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.pricing import PricingRepository
from observability.logging import get_logger
from services._data_cache import SignalAwareCache
from services.precalculo import Precalculo
from shared.cpv import cpv4
from shared.dates import hace_meses
from shared.procedimientos import NEGOCIADO_SIN_PUBLICIDAD
from shared.tender_facts import RateCardFact

_MIN_INDICATIVE_N = 8
_MIN_ROBUST_N = 30
_MAX_COMPARABLES = 20

#: Cuánto histórico entra: la ventana con la que se comprobaron las probabilidades.
VENTANA_MESES = 24

#: Peso del nivel de arriba en :func:`_probabilidad`, en contratos. Elegido con lo
#: publicado en jul-dic de 2025 y comprobado con lo de ene-sep de 2026.
_PESO_NIVEL_SUPERIOR = 20
_MIN_UNIVERSO_PROBABILIDAD = 100

#: Por qué no se estima cuántos se presentarán, aquí y en la competencia esperada.
SIN_PUBLICIDAD = "Es un negociado sin publicidad: el órgano decide a cuántos invita."

Banda = Literal["1", "2-4", "5+"]
_BANDAS: tuple[Banda, ...] = ("1", "2-4", "5+")

log = get_logger(__name__)


class HistoricalDistribution(BaseModel):
    n: int
    p10_discount: float
    p25_discount: float
    p50_discount: float
    p75_discount: float
    p90_discount: float
    observed_interval: tuple[float, float]


class MargenImplicito(BaseModel):
    """F2.4 — qué margen deja este precio, si el pliego publica tarifas.

    Sólo existe cuando la ficha trae ``rate_cards`` **con tarifa y horas**: el
    coste estimado es la suma de tarifa por horas de cada perfil, y sin las dos
    mitades no hay coste que restar. Por eso no se calcula «con lo que haya»:
    un margen con la mitad de los perfiles es un margen equivocado, y encima
    optimista, que es la dirección peligrosa.
    """

    #: Coste que se deduce de las tarifas máximas del pliego.
    coste_estimado_eur: float = Field(ge=0)
    #: Precio menos coste, en euros. Puede ser negativo: ofertar por debajo de
    #: coste es una decisión que se toma a veces, y esconderla no ayuda.
    margen_eur: float
    #: Sobre el precio ofertado, 0-1. `None` con precio cero.
    margen_pct: float | None = None
    #: De dónde sale el coste. Se declara porque las tarifas del pliego son
    #: **máximos**, no los costes reales de la empresa: el margen es un techo,
    #: no una previsión.
    fuente: str = (
        "Tarifas máximas por perfil publicadas en el pliego y horas estimadas; "
        "es un margen techo, no el coste real de la organización."
    )
    #: Perfiles que sostienen el cálculo.
    perfiles: int = Field(ge=1)


class PriceScenario(BaseModel):
    name: Literal["defensivo", "central", "competitivo"]
    discount: float
    price_eur: float
    basis: str
    #: Campo ADITIVO (F2.4). `None` cuando el pliego no publica tarifas y
    #: horas: la UI no enseña la columna en vez de enseñarla vacía.
    margen_implicito: MargenImplicito | None = None


class WinProbabilityGate(BaseModel):
    """Condiciones pendientes antes de publicar una probabilidad numérica."""

    available: bool = False
    blockers: list[str] = Field(
        default_factory=lambda: [
            "faltan ofertas perdedoras y outcomes propios vinculados al precio ofertado",
            "falta validación temporal fuera de muestra por segmento",
            "falta calibración (Brier score y curva por deciles) frente al baseline",
        ]
    )


class ProbabilidadBanda(BaseModel):
    banda: Banda
    #: De 0 a 1; las tres suman 1 salvo redondeo.
    probabilidad: float = Field(ge=0, le=1)


class ProbabilidadCompetencia(BaseModel):
    """Lo probable que es cada número de ofertas. No es la probabilidad de ganar.

    Es el reparto observado de todo el universo, corregido por el del CPV-4, el del CPV,
    el del órgano y el del órgano en ese CPV-4, cada uno según los contratos que tiene.
    Medido el 2027-01-01 sobre 4.345 contratos publicados de enero a septiembre de 2026:
    lo dicho y lo ocurrido difieren de 2 a 3 puntos de media por quintil, 5 en el peor.
    """

    bandas: list[ProbabilidadBanda]
    ventana_meses: int = VENTANA_MESES
    #: Contratos con el número de ofertas publicado en cada nivel.
    n_universo: int = Field(ge=1)
    n_cpv4: int = Field(ge=0)
    n_organo: int = Field(ge=0)
    n_organo_cpv4: int = Field(ge=0)


class EscenarioCompetencia(BaseModel):
    """A qué baja se adjudicó cuando se presentaron tantos como dice ``banda``."""

    banda: Banda
    cohort: list[str]
    sample_quality: Literal["robusta", "indicativa", "insuficiente"]
    #: Con su ``n``. ``None`` si ningún contrato comparable cayó en la banda.
    distribution: HistoricalDistribution | None = None
    scenarios: list[PriceScenario] = Field(default_factory=list)


class ContratoComparable(BaseModel):
    """Uno de los contratos de la cohorte: lo que se cuenta se puede abrir."""

    licitacion_id: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    #: ``lotes.numero`` cuando lo adjudicado fue un lote y no el expediente.
    lote_numero: str | None = None
    #: El presupuesto con el que se compara, sin IVA: el del lote o el del expediente.
    presupuesto_eur: float
    discount: float
    fecha_adjudicacion: str | None = None


BaseImporte = Literal["sin_iva", "con_iva", "desconocido"]

_METHODOLOGY_EXPEDIENTE = "Distribución empírica de bajas en adjudicaciones comparables observadas."


class PriceScenariosResult(BaseModel):
    licitacion_id: str
    tender_amount_eur: float
    expected_competition: int | None = None
    cohort: list[str] = Field(default_factory=list)
    sample_quality: Literal["robusta", "indicativa", "insuficiente"]
    distribution: HistoricalDistribution | None = None
    scenarios: list[PriceScenario] = Field(default_factory=list)
    win_probability_gate: WinProbabilityGate = Field(default_factory=WinProbabilityGate)
    # C1.1 / ADR-032 — sobre qué base de importe se calculó la distribución.
    base: str = "sin_iva"
    methodology: str = _METHODOLOGY_EXPEDIENTE
    disclaimer: str = (
        "Estos escenarios NO son una P(ganar) causal ni garantizan adjudicación. "
        "Son referencias descriptivas del histórico observado; no incluyen ofertas perdedoras."
    )
    #: Campos ADITIVOS (S3.1). Con valor **solo** cuando el escenario es el de
    #: un lote: ahí ``tender_amount_eur`` es el presupuesto de ese lote y no el
    #: del expediente, y quien lo consume tiene que poder verlo sin adivinarlo.
    #:
    #: Van con ``null`` en el caso del expediente en vez de desaparecer de la
    #: respuesta. Omitirlos —con un ``model_serializer`` de envoltura— dejaba la
    #: respuesta del expediente byte a byte como antes de S3.1, pero vacía el
    #: esquema OpenAPI del modelo entero (Pydantic no sabe deducir la forma de
    #: salida de un serializador propio, y ``PriceScenariosResult`` pasaba a
    #: publicarse sin una sola propiedad). Entre un payload idéntico y un
    #: contrato tipado gana el contrato: el invariante 5 de AGENTS.md existe
    #: para que el frontend no tenga que redeclarar la forma a mano.
    lote_id: int | None = None
    #: Identidad estable del lote (``lotes.numero``): ``lotes.id`` se renumera
    #: en cada re-ingesta (ver la cabecera de la revisión ``v110``).
    lote_numero: str | None = None
    #: ADR-032 — la base de ``tender_amount_eur`` y, con ella, la de cada
    #: ``price_eur``. No es ``base``, que habla de las bajas del histórico.
    #: Solo se calculan escenarios si el presupuesto publicado es sin IVA.
    tender_amount_base: BaseImporte = "desconocido"
    #: ADITIVO. Los mismos tres precios para cada número de ofertas: uno por banda, en
    #: orden. El de la banda de ``expected_competition`` es el de ``scenarios``.
    por_competencia: list[EscenarioCompetencia] = Field(default_factory=list)
    #: ADITIVO. ``None`` donde no está comprobada; ``sin_probabilidad`` dice por qué.
    probabilidad_competencia: ProbabilidadCompetencia | None = None
    sin_probabilidad: str | None = None
    #: ADITIVO. Los contratos de ``distribution``, del más reciente al más antiguo y 20
    #: como mucho: con ``distribution.n`` se sabe cuántos faltan.
    comparables: list[ContratoComparable] = Field(default_factory=list)


class PricingDataSource(Protocol):
    def get_target(self, licitacion_id: str) -> dict[str, Any] | None: ...

    def get_lote_target(self, licitacion_id: str, lote_id: int) -> dict[str, Any] | None: ...

    def load_history(self) -> list[dict[str, Any]]: ...

    def nombres(self, ids: list[str]) -> dict[str, tuple[str | None, str | None]]: ...


class _HistoryRow(NamedTuple):
    """Tupla y no dataclass: se guarda como lista JSON en ``kpi_snapshots``."""

    organ: str
    cpv: str
    cpv4: str
    tender_amount: float
    competition_band: Banda | None
    discount: float
    negociado: bool
    licitacion_id: str
    lote_numero: str | None
    fecha: str


def _cpv4(value: object) -> str:
    return cpv4(value) or ""


def _competition_band(value: object) -> Banda | None:
    if not isinstance(value, int | float | str | Decimal):
        return None
    try:
        offers = int(value)
    except ValueError:
        return None
    if offers <= 1:
        return "1"
    if offers <= 4:
        return "2-4"
    return "5+"


def _normalise_history(rows: list[dict[str, Any]]) -> list[_HistoryRow]:
    result: list[_HistoryRow] = []
    for row in rows:
        try:
            tender = float(row["importe_licitacion"])
            awarded = float(row["importe_adjudicado"])
        except (KeyError, TypeError, ValueError):
            continue
        if tender <= 0 or awarded <= 0 or awarded > tender:
            continue
        discount = 1.0 - awarded / tender
        if not 0.0 <= discount <= 0.8:
            continue
        result.append(
            _HistoryRow(
                organ=str(row.get("organo_contratacion") or "").strip().casefold(),
                cpv=str(row.get("cpv") or ""),
                cpv4=_cpv4(row.get("cpv")),
                tender_amount=tender,
                competition_band=_competition_band(row.get("n_ofertas_recibidas")),
                discount=discount,
                negociado=row.get("procedimiento") == NEGOCIADO_SIN_PUBLICIDAD,
                licitacion_id=str(row.get("licitacion_id") or ""),
                lote_numero=row.get("lote_numero"),
                fecha=str(row.get("fecha_adjudicacion") or "")[:10],
            )
        )
    return result


#: El histórico comparable, igual para cualquier expediente: solo cambia con la
#: ingesta. Son menos de 20.000 filas (5 MB), así que el proceso las conserva en
#: memoria hasta la señal de la siguiente en vez de releerlas en cada ficha.
HISTORICO = Precalculo(
    "pr_historico_sin_iva",
    TypeAdapter(list[_HistoryRow]),
    lambda: _normalise_history(
        PricingRepository().load_history(desde=hace_meses(VENTANA_MESES).date().isoformat())
    ),
)
_historico_cache: SignalAwareCache[list[_HistoryRow]] = SignalAwareCache(ttl=3600)


def clear_historico_cache() -> None:
    """Olvida el histórico en memoria (para tests)."""
    _historico_cache.clear()


def _select_cohort(
    rows: list[_HistoryRow],
    *,
    organ: str,
    cpv4: str,
    amount: float,
) -> tuple[list[_HistoryRow], list[str]]:
    # No fingir una dimensión ausente: la que no se conoce no entra en ``matches``.
    matches: dict[str, Callable[[_HistoryRow], bool]] = {
        "importe": lambda row: amount * 0.5 <= row.tender_amount <= amount * 2.0,
        "global": lambda _row: True,
    }
    if organ:
        matches["organo"] = lambda row: row.organ == organ
    if cpv4:
        matches["cpv4"] = lambda row: row.cpv4 == cpv4

    first_non_empty: tuple[list[_HistoryRow], list[str]] | None = None
    for dimensions in (
        ["organo", "cpv4", "importe"],
        ["cpv4", "importe"],
        ["cpv4"],
        ["importe"],
        ["global"],
    ):
        if not matches.keys() >= set(dimensions):
            continue
        cohort = rows
        for dimension in dimensions:
            cohort = [row for row in cohort if matches[dimension](row)]
        if cohort and first_non_empty is None:
            first_non_empty = (cohort, dimensions)
        if len(cohort) >= _MIN_INDICATIVE_N:
            return cohort, dimensions
    return first_non_empty or ([], ["global"])


def _cohorte_de_banda(
    rows: list[_HistoryRow], *, cpv4: str, banda: Banda
) -> tuple[list[_HistoryRow], list[str]]:
    """Los contratos de la banda en el CPV-4 o, con menos de 30, en todo el universo.

    Sabida la banda, estrechar por órgano o por importe empeora la estimación: medido el
    2027-01-01 sobre 2.100 contratos, 11,6 puntos de error contra 10,3 con esta regla.
    """
    de_la_banda = [row for row in rows if row.competition_band == banda]
    del_cpv = [row for row in de_la_banda if row.cpv4 == cpv4] if cpv4 else []
    if len(del_cpv) >= _MIN_ROBUST_N:
        return del_cpv, ["cpv4", "competencia"]
    return de_la_banda, ["global", "competencia"]


def _probabilidad(
    rows: list[_HistoryRow], *, organ: str, cpv: str
) -> ProbabilidadCompetencia | None:
    """Reparto por bandas, de lo general a lo concreto; ``None`` sin universo suficiente."""
    cpv4 = _cpv4(cpv)
    universo: Counter[Banda] = Counter()
    del_cpv4: Counter[Banda] = Counter()
    del_cpv: Counter[Banda] = Counter()
    del_organo: Counter[Banda] = Counter()
    del_organo_cpv4: Counter[Banda] = Counter()
    for row in rows:
        if (banda := row.competition_band) is None:
            continue
        universo[banda] += 1
        en_cpv4 = bool(cpv4) and row.cpv4 == cpv4
        if en_cpv4:
            del_cpv4[banda] += 1
            if row.cpv == cpv:
                del_cpv[banda] += 1
        if organ and row.organ == organ:
            del_organo[banda] += 1
            if en_cpv4:
                del_organo_cpv4[banda] += 1

    total = universo.total()
    if total < _MIN_UNIVERSO_PROBABILIDAD:
        return None
    reparto = {banda: universo[banda] / total for banda in _BANDAS}
    for nivel in (del_cpv4, del_cpv, del_organo, del_organo_cpv4):
        n = nivel.total()
        reparto = {
            banda: (nivel[banda] + _PESO_NIVEL_SUPERIOR * reparto[banda])
            / (n + _PESO_NIVEL_SUPERIOR)
            for banda in _BANDAS
        }
    return ProbabilidadCompetencia(
        bandas=[ProbabilidadBanda(banda=b, probabilidad=round(reparto[b], 3)) for b in _BANDAS],
        n_universo=total,
        n_cpv4=del_cpv4.total(),
        n_organo=del_organo.total(),
        n_organo_cpv4=del_organo_cpv4.total(),
    )


def _distribution(discounts: list[float]) -> HistoricalDistribution:
    p10, p25, p50, p75, p90 = np.quantile(discounts, [0.10, 0.25, 0.50, 0.75, 0.90])
    return HistoricalDistribution(
        n=len(discounts),
        p10_discount=round(float(p10), 4),
        p25_discount=round(float(p25), 4),
        p50_discount=round(float(p50), 4),
        p75_discount=round(float(p75), 4),
        p90_discount=round(float(p90), 4),
        observed_interval=(round(float(p10), 4), round(float(p90), 4)),
    )


@dataclass(frozen=True)
class _Ambito:
    """La unidad sobre la que se puja: el expediente entero, o uno de sus lotes."""

    amount: float
    amount_base: BaseImporte
    organ: str
    cpv: str
    lote_id: int | None
    lote_numero: str | None
    methodology: str
    negociado: bool
    #: Por qué no se da la probabilidad de cada banda, o ``None`` si se puede dar.
    sin_probabilidad: str | None


def _sin_probabilidad(target: Mapping[str, object], *, por_lotes: bool) -> str | None:
    """La calibración solo se comprobó en concursos con anuncio y de un solo lote."""
    if target.get("adjudicado"):
        return "El expediente ya está adjudicado."
    if target.get("procedimiento") == NEGOCIADO_SIN_PUBLICIDAD:
        return SIN_PUBLICIDAD
    if por_lotes:
        return "Va por lotes, y la probabilidad solo está comprobada en contratos sin lotes."
    return None


def _ambito_expediente(target: dict[str, Any]) -> _Ambito:
    tipo = target.get("importe_tipo")
    importe = target.get("importe")
    if tipo == "sin_iva":
        if target.get("importe_base_sin_iva") is None:
            tipo = "desconocido"
        else:
            importe = target["importe_base_sin_iva"]
    return _Ambito(
        amount=float(importe or 0.0),
        amount_base=tipo if tipo in ("sin_iva", "con_iva") else "desconocido",
        organ=str(target.get("organo_contratacion") or "").strip().casefold(),
        cpv=str(target.get("cpv") or ""),
        lote_id=None,
        lote_numero=None,
        methodology=_METHODOLOGY_EXPEDIENTE,
        negociado=target.get("procedimiento") == NEGOCIADO_SIN_PUBLICIDAD,
        sin_probabilidad=_sin_probabilidad(target, por_lotes=(target.get("n_lotes") or 0) > 1),
    )


def _ambito_lote(lote: dict[str, Any]) -> _Ambito:
    """Ámbito de un lote. El importe es el suyo; si no lo publica, no hay otro.

    Repartir el presupuesto del expediente entre sus lotes daría un
    denominador inventado y tres precios con él (ADR-014: sin denominador no se
    pinta). Un lote sin importe cae por el mismo camino que un expediente sin
    importe: ``sample_quality='insuficiente'`` y ningún escenario.
    """
    hereda = not _cpv4(lote.get("cpv_lote"))
    cpv = str(lote.get("cpv_expediente" if hereda else "cpv_lote") or "")
    numero = lote.get("lote_numero")
    lote_numero = None if numero is None else str(numero)
    identificador = int(lote["lote_id"])
    partes = [
        "Distribución empírica de bajas en adjudicaciones comparables observadas; "
        f"el denominador es el importe del lote {lote_numero or identificador}.",
    ]
    if hereda and _cpv4(cpv):
        partes.append(" El CPV se hereda del expediente: el lote no publica uno propio.")
    # F2.4 no se puede servir por lote: ``rate_cards`` sale de la ficha del
    # pliego, que describe el expediente. Restarle a un precio de lote el coste
    # de todos los perfiles del expediente daría un margen falso —y negativo—,
    # así que aquí no hay margen implícito y se dice por qué.
    partes.append(" Sin margen implícito: las tarifas del pliego son del expediente completo.")
    tipo = lote.get("importe_tipo")
    return _Ambito(
        amount=float(lote.get("importe") or 0.0),
        amount_base=tipo if tipo in ("sin_iva", "con_iva") else "desconocido",
        organ=str(lote.get("organo_contratacion") or "").strip().casefold(),
        cpv=cpv,
        lote_id=identificador,
        lote_numero=lote_numero,
        methodology="".join(partes),
        negociado=lote.get("procedimiento") == NEGOCIADO_SIN_PUBLICIDAD,
        sin_probabilidad=_sin_probabilidad(lote, por_lotes=(lote.get("n_lotes") or 0) > 1),
    )


def _historico(repository: PricingDataSource | None, *, negociado: bool) -> list[_HistoryRow]:
    """El histórico comparable: el de los negociados sin publicidad o el del resto."""
    filas = (
        _historico_cache.get(HISTORICO.obtener)
        if repository is None
        else _normalise_history(repository.load_history())
    )
    return [fila for fila in filas if fila.negociado == negociado]


class _Precios(TypedDict):
    """Lo que comparten :class:`PriceScenariosResult` y :class:`EscenarioCompetencia`."""

    sample_quality: Literal["robusta", "indicativa", "insuficiente"]
    distribution: HistoricalDistribution | None
    scenarios: list[PriceScenario]


def _precios(cohort: list[_HistoryRow], amount: float, tarifas: list[RateCardFact]) -> _Precios:
    """Calidad, reparto y los tres precios de una cohorte."""
    if not cohort:
        return {"sample_quality": "insuficiente", "distribution": None, "scenarios": []}
    distribution = _distribution([row.discount for row in cohort])
    quality: Literal["robusta", "indicativa", "insuficiente"]
    quality = (
        "robusta"
        if distribution.n >= _MIN_ROBUST_N
        else ("indicativa" if distribution.n >= _MIN_INDICATIVE_N else "insuficiente")
    )
    quantiles: list[tuple[Literal["defensivo", "central", "competitivo"], float, str]] = [
        ("defensivo", distribution.p25_discount, "percentil 25 de la baja observada"),
        ("central", distribution.p50_discount, "mediana de la baja observada"),
        ("competitivo", distribution.p75_discount, "percentil 75 de la baja observada"),
    ]
    return {
        "sample_quality": quality,
        "distribution": distribution,
        "scenarios": [
            PriceScenario(
                name=name,
                discount=discount,
                price_eur=(precio := round(amount * (1.0 - discount), 2)),
                basis=basis,
                margen_implicito=margen_de(precio, tarifas) if tarifas else None,
            )
            for name, discount, basis in quantiles
        ],
    }


def _comparables(cohort: list[_HistoryRow], repo: PricingDataSource) -> list[ContratoComparable]:
    """Los más recientes de la cohorte, con su nombre."""
    recientes = sorted(
        (row for row in cohort if row.licitacion_id),
        key=lambda row: (row.fecha, row.licitacion_id, row.lote_numero or ""),
        reverse=True,
    )[:_MAX_COMPARABLES]
    nombres = repo.nombres(sorted({row.licitacion_id for row in recientes})) if recientes else {}
    salida: list[ContratoComparable] = []
    for row in recientes:
        titulo, organo = nombres.get(row.licitacion_id, (None, None))
        salida.append(
            ContratoComparable(
                licitacion_id=row.licitacion_id,
                titulo=titulo,
                organo_contratacion=organo,
                lote_numero=row.lote_numero,
                presupuesto_eur=row.tender_amount,
                discount=round(row.discount, 4),
                fecha_adjudicacion=row.fecha or None,
            )
        )
    return salida


def probabilidad_competencia(
    licitacion_id: str,
) -> tuple[ProbabilidadCompetencia | None, str | None]:
    """``(probabilidad, por qué no la hay)`` de un expediente, la misma que va con sus precios."""
    target = PricingRepository().get_target(licitacion_id)
    if target is None:
        return None, None
    ambito = _ambito_expediente(target)
    return _probabilidad_de(ambito, _historico(None, negociado=ambito.negociado))


def _probabilidad_de(
    ambito: _Ambito, history: list[_HistoryRow]
) -> tuple[ProbabilidadCompetencia | None, str | None]:
    if ambito.sin_probabilidad is not None:
        return None, ambito.sin_probabilidad
    probabilidad = _probabilidad(history, organ=ambito.organ, cpv=ambito.cpv)
    if probabilidad is None:
        return None, "No hay contratos comparables suficientes."
    return probabilidad, None


def get_price_scenarios(
    licitacion_id: str,
    *,
    lote_id: int | None = None,
    expected_competition: int | None = None,
    repository: PricingDataSource | None = None,
) -> PriceScenariosResult | None:
    """Calcula tres referencias de precio; ``None`` significa que no hay objeto.

    Sin ``lote_id`` el objeto es el expediente y ``None`` significa "licitación
    inexistente", como siempre. Con ``lote_id`` el objeto es ese lote y
    ``None`` significa que **no pertenece a esa licitación** (o que ni el uno ni
    la otra existen): el repositorio comprueba la pertenencia en el mismo
    WHERE, así que no hay forma de servir el lote de otro expediente.
    """
    repo = repository or PricingRepository()
    if lote_id is None:
        target = repo.get_target(licitacion_id)
        if target is None:
            return None
        ambito = _ambito_expediente(target)
    else:
        lote = repo.get_lote_target(licitacion_id, lote_id)
        if lote is None:
            return None
        ambito = _ambito_lote(lote)

    # Un expediente ya adjudicado no es su propio comparable.
    history = [
        fila
        for fila in _historico(repository, negociado=ambito.negociado)
        if fila.licitacion_id != licitacion_id
    ]
    probabilidad, sin_probabilidad = _probabilidad_de(ambito, history)
    base: dict[str, Any] = {
        "licitacion_id": licitacion_id,
        "expected_competition": expected_competition,
        "lote_id": ambito.lote_id,
        "lote_numero": ambito.lote_numero,
        "tender_amount_base": ambito.amount_base,
        "methodology": ambito.methodology,
        "probabilidad_competencia": probabilidad,
        "sin_probabilidad": sin_probabilidad,
    }
    amount = ambito.amount
    if amount <= 0 or ambito.amount_base != "sin_iva":
        return PriceScenariosResult(
            tender_amount_eur=amount,
            sample_quality="insuficiente",
            **base,
        )

    cpv4 = _cpv4(ambito.cpv)
    # F2.4: el margen implícito sólo aparece si el pliego publicó tarifas Y
    # horas. Se leen una vez —no una por escenario— y una ficha que no exista
    # todavía deja los tres escenarios sin margen, que es lo correcto. Por lote
    # no se leen siquiera: ver el comentario de ``_ambito_lote``.
    tarifas = _tarifas_del_pliego(licitacion_id) if ambito.lote_id is None else []
    por_competencia: list[EscenarioCompetencia] = []
    de_cada_banda: dict[Banda, list[_HistoryRow]] = {}
    for banda in _BANDAS:
        cohort, dimensions = _cohorte_de_banda(history, cpv4=cpv4, banda=banda)
        de_cada_banda[banda] = cohort
        precios = _precios(cohort, amount, tarifas)
        por_competencia.append(EscenarioCompetencia(banda=banda, cohort=dimensions, **precios))

    # Con una competencia esperada, los tres precios son los de su banda y no otra
    # estimación de lo mismo. Sin ningún contrato en ella, los de siempre.
    esperada = _competition_band(expected_competition)
    elegido = next((e for e in por_competencia if e.banda == esperada and e.scenarios), None)
    if elegido is not None:
        cohort, dimensions = de_cada_banda[elegido.banda], elegido.cohort
        precios = {
            "sample_quality": elegido.sample_quality,
            "distribution": elegido.distribution,
            "scenarios": elegido.scenarios,
        }
    else:
        cohort, dimensions = _select_cohort(history, organ=ambito.organ, cpv4=cpv4, amount=amount)
        precios = _precios(cohort, amount, tarifas)
        # Con pocos contratos muy parecidos puede salirse de las tres bandas.
        base["methodology"] += (
            " Sin una competencia esperada, los tres precios salen de los contratos más"
            " parecidos y no de las bandas de ofertas, que miran un mercado más amplio."
        )

    return PriceScenariosResult(
        tender_amount_eur=amount,
        cohort=dimensions,
        por_competencia=por_competencia,
        comparables=_comparables(cohort, repo),
        **precios,
        **base,
    )


def coste_de_tarifas(rate_cards: list[RateCardFact]) -> tuple[float, int] | None:
    """``(coste, perfiles)`` a partir de las tarifas del pliego, o ``None``.

    Sólo cuentan los perfiles que traen **tarifa y horas**. Si ninguno las
    trae completas, devuelve ``None`` y no hay margen que enseñar: sumar los
    que sí y ignorar los que no daría un coste bajo y por tanto un margen
    alto, que es exactamente el error que nadie querría cometer fijando un
    precio.
    """
    completos = [
        (float(rc.max_rate_eur_hour), float(rc.estimated_hours))
        for rc in rate_cards
        if rc.max_rate_eur_hour is not None and rc.estimated_hours is not None
    ]
    if not completos:
        return None
    return round(sum(tarifa * horas for tarifa, horas in completos), 2), len(completos)


def margen_de(precio_eur: float, rate_cards: list[RateCardFact]) -> MargenImplicito | None:
    """El margen implícito de un precio, o ``None`` si no se puede calcular."""
    calculado = coste_de_tarifas(rate_cards)
    if calculado is None:
        return None
    coste, perfiles = calculado
    margen = round(precio_eur - coste, 2)
    return MargenImplicito(
        coste_estimado_eur=coste,
        margen_eur=margen,
        margen_pct=round(margen / precio_eur, 4) if precio_eur > 0 else None,
        perfiles=perfiles,
    )


def _tarifas_del_pliego(licitacion_id: str) -> list[RateCardFact]:
    """Las tarifas de la ficha, o lista vacía.

    Best-effort: el margen es información añadida y quedarse sin escenarios de
    precio porque la ficha no se pudo leer sería un mal negocio.
    """
    try:
        from services.rag.fact_sheet import get_fact_sheet

        record = get_fact_sheet(licitacion_id)
    except Exception:
        # Sin traza, «este pliego no publica tarifas» y «la ficha no se pudo
        # leer» serían el mismo hueco en la pantalla, y sólo uno de los dos es
        # un fallo que alguien tiene que arreglar.
        log.warning("pricing_tarifas_ficha_error", licitacion_id=licitacion_id, exc_info=True)
        return []
    return list(record.facts.rate_cards) if record and record.facts else []
