"""Opportunity scoring — puntuación 0-100 genérica para cualquier pliego.

Dimensiones (pesos configurables en ``settings.SCORING_WEIGHTS``, suman 100):

- **importe** (25): ratio P10-P90 del universo puntuable — el mercado abierto
  de hoy, no la tabla entera (ver ``load_importe_percentiles``). Sin importe →
  50% neutral + flag.
- **plazo** (15): escalones por días hasta vencimiento. Sin fecha → 50% neutral + flag.
- **competencia** (25): 1 - clamp((media_ofertas_CPV4-1)/9, 0, 1). Fallback a
  media global o neutral. Datos reales de adjudicaciones 24 meses.
- **margen** (20): 1 - min(baja_esperada/0.40, 1). Fuente: predicciones_baja.p50
  → fallback baja histórica CPV-4 → media global → neutral. Ese p50 puede venir
  de un modelo entrenado o del baseline histórico; cuál de los dos lo dice
  ``signals.margen_origen``.
- **afinidad** (15, opcional): similitud semántica con el portfolio explícito
  (keywords, CPVs y referencias contractuales) usando embeddings en lote. Si
  no están disponibles, conserva el fallback determinista ``min(hits/3, 1)``
  y coincidencia CPV. Sin portfolio, el peso se redistribuye. El portfolio sale
  del perfil personal y, cuando no lo hay, de la capacidad declarada de la
  organización (S2.4, ``affinity.resolve_portfolio``); cuál de las dos lo dice
  ``signals.afinidad_origen``.
- **senal_tecnica** (10): fuerza de la evidencia de tecnología, como el máximo
  entre el score derivado del texto de los pliegos y la probabilidad del
  clasificador. Sin señal → 50% neutral + flag. Es genérica: puntúa la
  tecnología que el request filtra, sea cual sea, y no lleva keywords propias.
- **riesgo** (penalización pura, fuera de la suma): sin_importe -5, sin_titulo -3,
  sin_plazo -2. fuera_de_rango -15 (importe fuera del rango del perfil de usuario).

Feature B: ``get_scoring`` acepta ``user_id`` opcional → carga el perfil del
usuario y usa sus pesos/keywords/rango. Sin perfil → settings globales.

Universo puntuable (modo top-N): oportunidades **vivas** — estado no terminal y
plazo por vencer. El recorte y su medición están en
``AggregateRepository.scoring_candidates``; el modo page-aligned (``ids``) no lo
aplica, porque ahí manda el listado.

Total = suma dimensiones + riesgo, clamp [0, 100].
Bandas: ≥75 Caliente / ≥50 Atractiva / ≥25 Tibia / Descarte.

El cálculo es por columnas (``_puntuar``): todas las filas a la vez con numpy,
y el modelo con su explicación solo para las que se devuelven.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import numpy as np
import numpy.typing as npt
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from config import settings
from config.scoring_weights import dimension_weights
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from observability.logging import get_logger
from services.ambito_mercado import AmbitoMercado, resolver_ambito
from services.analytics.affinity import PortfolioOrigen, resolve_portfolio, score_affinity_batch
from services.analytics.scoring_explicacion import HechosDeFila, explicar
from services.analytics.scoring_signals import (
    ORIGEN_DESCONOCIDO,
    SIGNAL_ERROR,
    CompetenciaStats,
    ImportePercentiles,
    MargenStats,
    con_p50_del_lote,
    load_competencia_stats,
    load_importe_percentiles,
    load_margen_stats,
)
from shared.cpv import cpv4 as _cpv4
from shared.dto import OrganizationSettings
from shared.identidad_placsp import expediente_natural

log = get_logger(__name__)

# ── F1.4: riesgo de anulación o desierto ────────────────────────────────────
#: Clave del peso de la penalización en `SCORING_WEIGHTS` / perfil, y nombre
#: del flag que emite. Son la misma cadena a propósito: el perfil la pone a
#: cero con el mismo nombre que el usuario ve en la tarjeta.
FLAG_ANULACION = "organo_anula_frecuente"

#: Expedientes resueltos mínimos para publicar una tasa. Por debajo no hay
#: señal (y la fila no lleva el flag): con cinco expedientes, uno anulado es
#: un 20 % que no dice nada del órgano.
ANULACION_MINIMO_EXPEDIENTES = 10

#: Tasa a partir de la cual el órgano «anula a menudo». La media del corpus
#: ronda el 5-10 %; un 25 % es uno de cada cuatro expedientes que no llega a
#: contrato, y ahí preparar la oferta es una apuesta distinta.
ANULACION_UMBRAL = 0.25


def tasa_anulacion(
    organo: Any,
    cpv: Any,
    tasas: dict[tuple[str, str], tuple[int, int]],
) -> tuple[float, int] | None:
    """``(tasa, n)`` que aplica a una fila, o ``None`` si no hay muestra.

    Primero el órgano en ese CPV-4 —anular obras no dice lo mismo que anular
    servicios de TI—, y si ese cruce no llega al mínimo, el órgano entero. Por
    debajo del mínimo en los dos, ``None``: sin señal, nunca una tasa de tres
    expedientes presentada como si fuera un hábito del órgano.
    """
    from db.repositories.tasas_anulacion import TODAS, clave_organo

    clave = clave_organo(organo if pd.notna(organo) else None)
    if clave is None:
        return None
    candidatos = []
    cpv4 = _cpv4(cpv)
    if cpv4 is not None:
        candidatos.append((clave, cpv4))
    candidatos.append((clave, TODAS))
    for par in candidatos:
        conteo = tasas.get(par)
        if conteo is None:
            continue
        n, fallidos = conteo
        if n >= ANULACION_MINIMO_EXPEDIENTES:
            return fallidos / n, n
    return None


_repo = AggregateRepository()


# ---------------------------------------------------------------------------
# DTOs (shape estable: solo cambian las keys internas de ``desglose``)
# ---------------------------------------------------------------------------


class ScoringFilters(BaseModel):
    """Query filters for scoring."""

    min_score: int = 0
    limit: int = 50
    band: str | None = None
    # El filtro se aplica en SQL, sobre el universo puntuable, y no en el
    # cliente sobre el top-N ya cortado: el Radar filtraba el top-24 global por
    # `tecnologia` en el navegador, y como el corpus vivo tiene 13 licitaciones
    # SAP entre 1.643, la bandeja filtrada salía vacía mientras la cabecera
    # seguía prometiendo "top-24 de SAP" (ADR-014, invariante 1).
    tecnologia: str | None = None
    # Page-aligned mode: cuando viene, se puntúan EXACTAMENTE esas licitaciones
    # (las filas visibles del listado) y se ignoran min_score/band/limit. El
    # listado paginado/ordenado/filtrado decide qué ids; el scoring solo se alinea.
    ids: list[str] | None = None
    # Saca del ranking lo que el usuario ya descartó, ANTES de ordenar y cortar,
    # para que el top-N se rellene con las siguientes. Filtrarlas en el cliente
    # dejaba la bandeja vacía a quien triaba las 24: las descartadas seguían
    # ocupando su plaza en el corte. Opt-in: solo el Radar lo pide.
    exclude_dismissed: bool = False


class ScoredOpportunity(BaseModel):
    """Single scored opportunity."""

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    # Campos que pinta la tarjeta del Radar. Sin ellos, consumir este ranking
    # obligaba a rehidratar cada id contra el listado —y el único endpoint de
    # hidratación por ids exige API key, no sesión—, así que el Radar acababa
    # ordenando "las 24 abiertas más recientes" en vez del top-N del mercado.
    # Todos salen de `_SCORING_COLS`, que ya los seleccionaba salvo
    # `ml_tech_principal` (añadido a la proyección con este cambio).
    fecha_limite: str | None = None
    tecnologia: str | None = None
    fecha_publicacion: str | None = None
    cpv: str | None = None
    ccaa: str | None = None
    ml_tech_principal: str | None = None
    url: str | None = None
    # Fuente de ingesta de la licitación ('placsp', 'ted', 'pscp'…). Acompaña a
    # `url`: el inspector etiquetaba ese enlace como «Ver en PLACSP» para todas,
    # y con TED o PSCP apunta a otro portal.
    fuente: str | None = None
    estado: str | None = None
    # Campos ADITIVOS (F1.7): código CODICE crudo; la etiqueta legible sale de
    # `GET /meta/filters` para que el Radar no guarde su propia copia.
    procedimiento: str | None = None
    tramitacion: str | None = None
    score: int
    band: str
    risk_flags: list[str] = Field(default_factory=list)
    desglose: dict[str, float] = Field(default_factory=dict)
    # Campo ADITIVO (F1.3): el mismo cálculo en castellano, tres o cuatro
    # frases. Se genera en backend con plantillas —sin LLM— para que la
    # consola no tenga que interpretar el desglose por su cuenta y para que
    # las frases sean idénticas en la tarjeta, el inspector y el PDF.
    explicacion: list[str] = Field(default_factory=list)

    # El número que publica el órgano, sin la clave interna: lo mismo que
    # `LicitacionSummary.expediente`, para que el Radar no enseñe `placsp:…:…`.
    expediente: str | None = None

    @model_validator(mode="after")
    def _expediente_desde_id(self) -> ScoredOpportunity:
        if self.expediente is None:
            self.expediente = expediente_natural(self.id_externo)
        return self


class ScoringSignalsHealth(BaseModel):
    """De qué estaba hecho el score de esta respuesta.

    Una señal caída y una señal sin datos producen el mismo resultado —todas
    las filas neutrales en esa dimensión— y hasta ahora eso no se distinguía
    de un score sano desde fuera: la señal de margen estuvo muerta semanas
    porque su query fallaba y el ``except`` devolvía stats vacías. Que el
    estado viaje con los datos es lo que convierte esa avería en algo visible
    en la UI en vez de en un ranking silenciosamente peor.
    """

    competencia: str = Field(description="ok | vacia | error")
    margen: str = Field(description="ok | vacia | error")
    # Campo ADITIVO (2026-09): `margen` dice si la señal funciona; esto dice de
    # qué está hecha. `predicciones_baja` guarda en las mismas columnas el p50
    # de un modelo entrenado (`model_version` con versión) y el del baseline
    # histórico (`model_version` NULL) — dos cosas que no valen lo mismo y que
    # el consumidor no podía separar. Se añade aparte en vez de ampliar el
    # vocabulario de `margen` a `ok_modelo`/`ok_baseline` porque `degradado`
    # compara contra `"ok"` literal: un valor nuevo ahí marcaría degradado todo
    # score sano. `desconocido` es lo que se publica cuando la señal no cargó.
    margen_origen: str = Field(
        default="desconocido",
        description="modelo | baseline | mixto | sin_predicciones | desconocido",
    )
    percentiles_fuente: str = Field(description="universo_vivo | global | lote_local | sin_datos")
    afinidad_metodo: str = Field(
        description="semantic_embeddings | keyword_cpv_fallback | unavailable"
    )
    # Campo ADITIVO (S2.4): `afinidad_metodo` dice *cómo* se comparó; esto dice
    # *contra qué*. Hasta ahora el portfolio salía sólo del perfil personal, y
    # quien no lo había rellenado —la mayoría— veía la afinidad neutral aunque
    # su organización tuviera referencias declaradas desde S2.2. Ahora la
    # capacidad corporativa suple al perfil ausente, y quién puso el portfolio
    # cambia lo que significa la dimensión: no es lo mismo «encaja con lo que
    # tú dijiste que haces» que «encaja con lo que ha hecho tu empresa».
    # `ninguno` no es una avería —por eso no entra en `degradado`—: es que no
    # hay ninguna señal declarada y la afinidad se apoya en las keywords
    # globales de configuración, que no describen a nadie en particular.
    afinidad_origen: str = Field(
        default="ninguno",
        description="perfil | organizacion | ninguno",
    )
    senal_tecnica: str = Field(default="ok", description="ok | error")
    perfil: str = Field(default="ok", description="ok | error")
    # Campo ADITIVO (F1.4): la penalización por órgano que anula a menudo.
    # `apagada` es una decisión del perfil (peso 0), no una avería.
    anulacion_organo: str = Field(default="ok", description="ok | apagada | error")

    @property
    def degradado(self) -> bool:
        """True si alguna señal no está aportando lo que debería."""
        return (
            self.competencia != "ok"
            or self.margen != "ok"
            or self.senal_tecnica != "ok"
            or self.perfil != "ok"
            or self.anulacion_organo == "error"
            or self.percentiles_fuente != "universo_vivo"
        )


class ScoringResult(BaseModel):
    """Combined scoring response."""

    opportunities: list[ScoredOpportunity] = Field(default_factory=list)
    total_scored: int = Field(
        default=0,
        description=(
            "Oportunidades que pasaron los filtros, antes del truncado a `limit`. "
            "Puede ser mayor que len(opportunities)."
        ),
    )
    signals: ScoringSignalsHealth | None = None


class ScoringPreviewItem(BaseModel):
    """Una oportunidad en la vista previa de un perfil que aún no se ha guardado.

    Lleva las dos puntuaciones a la vez —la del perfil de prueba y la del
    guardado— porque lo que el usuario necesita ver es el salto, y calcularlo
    en el cliente con dos peticiones compararía dos universos distintos si
    entre una y otra entrara una ingesta.
    """

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    score: int = Field(description="Score con el perfil de prueba.")
    band: str = Field(description="Banda con el perfil de prueba.")
    posicion: int = Field(ge=1, description="Puesto con el perfil de prueba; 1 es la primera.")
    score_actual: int = Field(description="Score con el perfil guardado (o los pesos globales).")
    posicion_actual: int = Field(ge=1, description="Puesto con el perfil guardado.")


class ScoringPreview(BaseModel):
    """Cómo quedaría el Radar con un perfil de prueba, frente a cómo está hoy."""

    opportunities: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description="Las primeras con el perfil de prueba, en ese orden.",
    )
    salen: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description=(
            "Las que hoy están entre las primeras y con el perfil de prueba dejan de "
            "estarlo, en su orden actual."
        ),
    )
    total_scored: int = Field(default=0, description="Tamaño del universo puntuado.")
    afinidad_origen: str = Field(
        default="ninguno",
        description="Con qué se comparó la afinidad de la prueba: perfil | organizacion | ninguno",
    )


# ---------------------------------------------------------------------------
# Contexto inmutable por request (evita accesos globales en _score_row)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScoringProfile:
    """Perfil de usuario para scoring personalizado (Feature B).

    Cuando es None, se usan los settings globales.
    """

    weights: dict[str, int] | None = None
    afinidad_keywords: list[str] | None = None
    cpvs: list[str] | None = None
    importe_min: float | None = None
    importe_max: float | None = None


@dataclass(frozen=True)
class _ScoringContext:
    """Parámetros globales del request de scoring."""

    imp_p10: float
    imp_p90: float
    # Pesos efectivos (ya redistribuidos si afinidad está vacía)
    weights: dict[str, int]
    keywords: list[str]
    affinity_scores: dict[str, float]
    affinity_method: str
    competencia_stats: CompetenciaStats
    margen_stats: MargenStats
    # De dónde salió el portfolio de este request (S2.4). Se resuelve **una
    # vez** al construir el contexto, no por fila: leer la capacidad de la
    # organización son cinco SELECT y hay hasta 500 filas por request.
    affinity_origen: PortfolioOrigen = "ninguno"
    percentiles_fuente: str = "sin_datos"
    # Fuerza de la señal técnica por id. None = la consulta falló (todas las
    # filas quedan neutras y la salud lo reporta); {} = consultada y sin datos
    # (cada fila sin entrada lleva su propio flag).
    tech_signal: dict[str, float] | None = None
    # Rango de importe del perfil de usuario (None = sin restricción)
    importe_min: float | None = None
    importe_max: float | None = None
    now: pd.Timestamp = field(default_factory=lambda: pd.Timestamp.now("UTC"))
    # F1.4 — puntos que resta `organo_anula_frecuente` (0 = apagada) y las
    # tasas de los órganos del lote, ``{(organo_key, cpv4): (n, fallidos)}``.
    # None = la consulta falló: ninguna fila lleva el flag y la salud lo dice.
    penalizacion_anulacion: int = 0
    tasas_anulacion: dict[tuple[str, str], tuple[int, int]] | None = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers puros
# ---------------------------------------------------------------------------


def _effective_weights(
    weights: dict[str, int],
    keywords: list[str],
) -> dict[str, int]:
    """Pesos efectivos: si no hay keywords, redistribuye el peso de afinidad.

    Función pura (sin efectos secundarios). Conserva la suma original de
    ``weights`` — no un 100 literal: no puede asumir que le llegan validados,
    y un perfil con otra suma debe salir con esa misma suma en vez de con una
    escala inventada.

    El residuo del redondeo cae en la dimensión **mayor**, donde pesa menos en
    términos relativos. El orden de reparto es determinista incluso con empates
    (por peso descendente y, a igualdad, por nombre), para que dos requests con
    el mismo perfil no puedan devolver scores distintos.
    """
    # Las penalizaciones (F1.4) comparten mapa con los pesos pero no son
    # dimensiones: ni suman ni reciben reparto.
    weights = dimension_weights(weights)
    if keywords or "afinidad" not in weights:
        return dict(weights)
    afinidad_peso = weights["afinidad"]
    resto = {k: v for k, v in weights.items() if k != "afinidad"}
    total_resto = sum(resto.values())
    if total_resto == 0:
        return dict(resto)

    objetivo = sum(weights.values())
    # De menor a mayor: el último en repartirse —y por tanto quien absorbe el
    # residuo— es el de más peso.
    items = sorted(resto.items(), key=lambda kv: (kv[1], kv[0]))
    result: dict[str, int] = {}
    acumulado = 0
    for i, (k, v) in enumerate(items):
        if i == len(items) - 1:
            result[k] = objetivo - acumulado
        else:
            extra = round(afinidad_peso * v / total_resto)
            result[k] = v + extra
            acumulado += v + extra
    return result


def _band(score: int) -> str:
    """Banda comercial de un score 0-100."""
    if score >= 75:
        return "Caliente"
    if score >= 50:
        return "Atractiva"
    if score >= 25:
        return "Tibia"
    return "Descarte"


# ---------------------------------------------------------------------------
# Construcción del contexto (separa la lectura de settings del cómputo puro)
# ---------------------------------------------------------------------------


def _load_tech_signal(df: pd.DataFrame, tecnologia: str | None) -> dict[str, float] | None:
    """Fuerza de la señal técnica por id, o None si la consulta falla."""
    if "id_externo" not in df.columns or df.empty:
        return {}
    ids = [str(value) for value in df["id_externo"].tolist()]
    try:
        return _repo.tech_signal_by_ids(ids, tecnologia=tecnologia)
    except Exception as exc:
        log.warning("scoring_signals_tecnica_error", error=str(exc))
        return None


def _load_tasas_anulacion(df: pd.DataFrame) -> dict[tuple[str, str], tuple[int, int]] | None:
    """Tasas de anulación de los órganos del lote, o None si la consulta falla."""
    if "organo_contratacion" not in df.columns or df.empty:
        return {}
    from db.repositories.tasas_anulacion import clave_organo, tasas_por_organos

    claves = [
        c for c in (clave_organo(v) for v in df["organo_contratacion"].dropna().tolist()) if c
    ]
    try:
        return tasas_por_organos(claves)
    except Exception as exc:
        log.warning("scoring_signals_anulacion_error", error=str(exc))
        return None


def _build_context(
    df: pd.DataFrame,
    profile: ScoringProfile | None = None,
    *,
    importe_percentiles: ImportePercentiles | None = None,
    tecnologia: str | None = None,
    organization_id: int | None = None,
    margen_stats: MargenStats | None = None,
) -> _ScoringContext:
    """Lee settings (o perfil de usuario) y carga señales para construir un contexto.

    Si se pasa un ``profile``, sus pesos y keywords tienen prioridad sobre settings.
    ``importe_percentiles`` permite inyectar los P10/P90 ya calculados en SQL
    sobre el universo puntuable (ADR-023) en vez de derivarlos del ``df``
    recibido — que tras la migración es una proyección acotada, no el dataset
    entero, y por tanto una referencia sesgada por los filtros del request.
    ``tecnologia`` (el filtro activo del request) decide de qué tecnología se
    mide la fuerza de la señal técnica.

    ``organization_id`` habilita el fallback de S2.4: sin perfil personal, el
    portfolio de afinidad sale de la capacidad declarada de la organización.
    Esta función corre **una vez por request** —los percentiles y las señales
    ya se cargan aquí por eso mismo—, así que la lectura de capacidad se paga
    una vez y no una por licitación puntuada.
    """
    if profile is not None and profile.weights:
        weights_raw = dict(profile.weights)
    else:
        weights_raw = dict(settings.SCORING_WEIGHTS)

    if profile is not None and profile.afinidad_keywords is not None:
        keywords = list(profile.afinidad_keywords)
    else:
        keywords = list(settings.SCORING_AFINIDAD_KEYWORDS)

    cpvs = list(profile.cpvs or []) if profile is not None else []
    # `contracts` no se lee del perfil personal: la columna no existe, así que
    # `raw_profile.get("contracts")` era siempre None y la rama de referencias
    # contractuales, inalcanzable. Las referencias que sí existen son las de la
    # organización (S2.2), y entran por `resolve_portfolio`.
    #
    # `tiene_perfil` distingue las keywords **del usuario** de las de
    # `settings.SCORING_AFINIDAD_KEYWORDS`, que es el valor por defecto de
    # `keywords` unas líneas más arriba. Sin esa distinción, una instalación
    # con keywords globales reportaría origen `perfil` para todo el mundo y la
    # capacidad de la organización no llegaría a leerse nunca.
    tiene_perfil = profile is not None and (
        profile.afinidad_keywords is not None or bool(profile.cpvs)
    )
    resolucion = resolve_portfolio(
        keywords=keywords,
        cpvs=cpvs,
        organization_id=organization_id,
        tiene_perfil=tiene_perfil,
    )
    portfolio = resolucion.portfolio
    eff_weights = _effective_weights(
        weights_raw,
        [*portfolio.keywords, *portfolio.cpvs, *portfolio.contracts],
    )
    affinity_batch = score_affinity_batch(df, portfolio)

    comp_stats = load_competencia_stats()
    # El p50 de baja solo de las licitaciones del lote, como la señal técnica.
    # Quien puntúa el mismo lote dos veces la pasa ya leída (`margen_stats`).
    if margen_stats is None:
        ids_lote = [str(v) for v in df["id_externo"].tolist()] if "id_externo" in df.columns else []
        margen_stats = con_p50_del_lote(load_margen_stats(), ids_lote)

    if importe_percentiles is not None:
        imp_p10, imp_p90 = importe_percentiles.p10, importe_percentiles.p90
        percentiles_fuente = importe_percentiles.fuente
    else:
        # `pd.Series(dtype=float)` y no `pd.Series([], dtype=float)`: pandas-stubs 3
        # tipa la lista vacía como `Series[str]` y `quantile` deja de tipar.
        valid_imp = df["importe"].dropna() if "importe" in df.columns else pd.Series(dtype=float)
        imp_p10 = float(valid_imp.quantile(0.10)) if len(valid_imp) > 0 else 0.0
        imp_p90 = float(valid_imp.quantile(0.90)) if len(valid_imp) > 0 else 0.0
        percentiles_fuente = "lote_local" if len(valid_imp) > 0 else "sin_datos"

    # Solo se consulta si la dimensión pesa: un perfil legado sin la clave no
    # paga la query.
    tech_signal = (
        _load_tech_signal(df, tecnologia) if eff_weights.get("senal_tecnica", 0) > 0 else {}
    )

    # F1.4: el perfil manda si trae la clave (ponerla a 0 la apaga); si no, la
    # configuración global. Un perfil anterior a la penalización no la apaga
    # por omisión.
    penalizacion = int(
        weights_raw.get(FLAG_ANULACION, settings.SCORING_WEIGHTS.get(FLAG_ANULACION, 0))
    )
    tasas = _load_tasas_anulacion(df) if penalizacion > 0 else {}

    return _ScoringContext(
        imp_p10=imp_p10,
        imp_p90=imp_p90,
        percentiles_fuente=percentiles_fuente,
        weights=eff_weights,
        # Las del portfolio con el que de verdad se puntuó, que con el fallback
        # de S2.4 pueden ser las de la organización y no las que entraron.
        keywords=list(portfolio.keywords),
        affinity_scores=affinity_batch.scores,
        affinity_method=affinity_batch.method,
        competencia_stats=comp_stats,
        margen_stats=margen_stats,
        affinity_origen=resolucion.origen,
        tech_signal=tech_signal,
        importe_min=profile.importe_min if profile else None,
        importe_max=profile.importe_max if profile else None,
        penalizacion_anulacion=penalizacion,
        tasas_anulacion=tasas,
    )


# ---------------------------------------------------------------------------
# Scoring por columnas
# ---------------------------------------------------------------------------
#
# El Radar puntuaba fila a fila: ``iterrows`` sobre las ~1,6 k candidatas, una
# ``pd.Series`` por fila, una docena de ``row.get``/``pd.notna`` por fila y un
# ``ScoredOpportunity`` con su explicación para cada una, aunque la respuesta
# devuelve 24 o 50. En producción la API es un único proceso en 1 vCPU, así
# que ese trabajo compite por el GIL con el event loop y retrasa todas las
# demás peticiones; y como la caché del endpoint es por usuario, cada usuario
# lo paga entero. Medido en local (2026-09-25, 2 k filas sintéticas, perfil con
# afinidad, top-50): ~1,5 s → ~75 ms por request; ``score_dataframe`` sobre las
# mismas filas, ~560 → ~22 ms.
#
# Ahora cada dimensión se calcula sobre la columna entera, y las banderas en
# lista, el desglose en dict y la explicación se materializan solo para las
# filas que se devuelven (``_Puntuaciones.fila``). El resultado tiene que ser
# el mismo bit a bit que el del bucle por filas —``tests/test_scoring_por_columnas.py``
# conserva aquel bucle como oráculo—, y eso fija tres cosas que parecen
# detalles y deciden el entero final:
#
# - ``min``/``max`` de Python y no ``np.clip`` (NaN y cero negativo),
# - ``round(x, 2)`` de Python y no ``np.round`` (valores a medio céntimo),
# - la suma de dimensiones con el algoritmo de ``sum`` (compensada desde 3.12).
#
# Las búsquedas por clave (CPV-4, id) siguen siendo un bucle de Python sobre
# listas planas: son ``dict.get`` y no hay nada que vectorizar en ellas. Lo
# caro era construir una ``Series`` por fila, no consultar el diccionario.

_Floats = npt.NDArray[np.float64]
_Bools = npt.NDArray[np.bool_]

#: ``sum`` de floats compensa el error de redondeo (Neumaier) desde CPython 3.12.
_SUMA_COMPENSADA = sys.version_info >= (3, 12)


class FilaPuntuada(NamedTuple):
    """Lo que el scoring sabe de una fila.

    Era una tupla anónima de cuatro y F1.3 la dejó en cinco, que es donde una
    tupla posicional deja de leerse: ``_, _, flags, desglose, _`` no dice nada
    en el sitio donde se usa. Sigue siendo desempaquetable, así que los
    llamantes que sólo quieren el score no cambian.
    """

    score: int
    band: str
    flags: list[str]
    desglose: dict[str, float]
    explicacion: list[str]


def _acotar_01(x: _Floats) -> _Floats:
    """``max(0.0, min(1.0, x))`` elemento a elemento, con la semántica de Python.

    No es ``np.clip``: ``min`` y ``max`` de Python se quedan con el primer
    argumento cuando la comparación es falsa, así que un NaN sale como 1.0 y
    un -0.0 como 0.0, mientras que ``np.clip`` devuelve NaN y -0.0.
    """
    tope = np.where(x < 1.0, x, 1.0)
    return np.where(tope > 0.0, tope, 0.0)


def _redondear_2(x: _Floats) -> _Floats:
    """``round(v, 2)`` de Python sobre una columna, bit a bit.

    ``np.round`` redondea ``x * 100``, que ya lleva el error de la
    multiplicación: a medio céntimo de un empate (``x,xx5``) puede ir hacia el
    otro lado, porque Python redondea el valor exacto del ``float``. Lejos de
    esa frontera los dos dan el mismo double (``rint`` redondea al par y la
    división por 100 es exacta al double más cercano, igual que la cadena
    decimal que reconstruye Python). En la frontera —y con valores no finitos o
    enormes— se recalcula con ``round``.
    """
    with np.errstate(invalid="ignore", over="ignore"):
        escalado = x * 100.0
        redondeado: _Floats = np.rint(escalado) / 100.0
        magnitud = np.abs(escalado)
        frontera = (
            ~np.isfinite(escalado)
            | (magnitud >= 2.0**52)
            | (np.abs(escalado - (np.floor(escalado) + 0.5)) <= 4 * np.spacing(magnitud))
        )
    if frontera.any():
        indices = np.flatnonzero(frontera)
        redondeado[indices] = [round(v, 2) for v in x[indices].tolist()]
    return redondeado


def _sumar_como_python(sumandos: list[_Floats]) -> _Floats:
    """``sum(...)`` de Python fila a fila, con el mismo algoritmo que CPython.

    El score es ``round(suma + riesgo)`` y, en una suma que cae en ``x,5``, un
    ulp decide el entero. ``sum`` de floats es compensada desde 3.12
    (``sum([0.1, 0.2, 0.3])`` da ``0.6``, no ``0.6000000000000001``) y sumar
    las columnas en orden, como haría numpy, no compensa. No es teórico: en
    60 000 filas aleatorias la suma en orden cambiaba el score de 78 (un
    0,13 %), un par por petición en un Radar de 1,6 k candidatas. Se reproduce
    ``builtin_sum_impl``: el arranque en el ``0`` entero, el término de
    compensación de Neumaier y el ajuste final solo si es finito.
    """
    suma = 0.0 + sumandos[0]
    if not _SUMA_COMPENSADA:
        for sumando in sumandos[1:]:
            suma = suma + sumando
        return suma
    compensacion = np.zeros_like(suma)
    with np.errstate(invalid="ignore", over="ignore"):
        for sumando in sumandos[1:]:
            parcial = suma + sumando
            compensacion = compensacion + np.where(
                np.abs(suma) >= np.abs(sumando),
                (suma - parcial) + sumando,
                (sumando - parcial) + suma,
            )
            suma = parcial
        ajustar = (compensacion != 0.0) & np.isfinite(compensacion)
        return np.where(ajustar, suma + compensacion, suma)


def _score_entero(total: _Floats) -> npt.NDArray[np.int64]:
    """``max(0, min(round(total), 100))`` fila a fila.

    ``np.rint`` redondea al par, igual que ``round`` de Python con un float. Un
    total NaN o infinito no tiene entero: el bucle por filas lanzaba ahí
    (``ValueError``/``OverflowError`` de ``round``) y se conserva ese error en
    vez de devolver un entero basura. Pasa, por ejemplo, con un p50 de baja NaN
    en ``predicciones_baja``.
    """
    if not np.isfinite(total).all():
        return np.array([max(0, min(round(v), 100)) for v in total.tolist()], dtype=np.int64)
    return np.clip(np.rint(total), 0, 100).astype(np.int64)


def _valores(df: pd.DataFrame, columna: str, defecto: object = None) -> list[object]:
    """Los valores crudos de una columna, como los daba ``row.get(columna, defecto)``."""
    if columna in df.columns:
        return df[columna].tolist()
    return [defecto] * len(df)


def _columna_float(df: pd.DataFrame, columna: str) -> tuple[_Floats, _Bools]:
    """``(valores, presentes)`` con la semántica de ``pd.notna(v)`` y ``float(v)``.

    Una columna numérica sale directa. Cualquier otra (objetos, extensiones) se
    convierte valor a valor con ``float``, como hacía el bucle por filas: un
    valor que no es un número lanza igual que antes, en vez de convertirse en
    un NaN que puntuaría como «sin importe».
    """
    n = len(df)
    if columna not in df.columns:
        return np.full(n, np.nan), np.zeros(n, dtype=bool)
    serie = df[columna]
    presentes = serie.notna().to_numpy(dtype=bool)
    if isinstance(serie.dtype, np.dtype) and serie.dtype.kind in "fiub":
        return serie.to_numpy(dtype=np.float64), presentes
    valores = [
        float(valor) if presente else np.nan
        for valor, presente in zip(serie.tolist(), presentes.tolist(), strict=True)
    ]
    return np.array(valores, dtype=np.float64), presentes


def _dias_hasta_limite(df: pd.DataFrame, ahora: pd.Timestamp) -> tuple[_Floats, _Bools]:
    """``((fecha_limite_dt - ahora).days, presentes)`` por fila.

    ``Series.dt.days`` y ``Timedelta.days`` salen de la misma rutina de pandas
    (redondeo hacia abajo: a -1 h quedan -1 días), así que la columna ya
    convertida se resta de una vez. Una columna de objetos —la fila suelta de
    ``_score_row`` o un llamante que no la convirtió— se resta valor a valor,
    con la misma expresión y los mismos errores que el bucle por filas.
    """
    n = len(df)
    if "fecha_limite_dt" not in df.columns:
        return np.zeros(n), np.zeros(n, dtype=bool)
    serie = df["fecha_limite_dt"]
    if pd.api.types.is_datetime64_any_dtype(serie.dtype):
        # `.dt.days` es entero sin NaT y float con NaT; se fija float64 (las
        # filas sin fecha quedan NaN y las descarta la máscara).
        dias = np.asarray(
            (serie - ahora).dt.days.to_numpy(dtype=np.float64, na_value=np.nan), dtype=np.float64
        )
        return dias, serie.notna().to_numpy(dtype=bool)
    valores = serie.tolist()
    presentes = [bool(pd.notna(valor)) and valor is not None for valor in valores]
    dias_lista = [
        float((valor - ahora).days) if presente else np.nan
        for valor, presente in zip(valores, presentes, strict=True)
    ]
    return np.array(dias_lista, dtype=np.float64), np.array(presentes, dtype=bool)


def _opcionales(valores: Sequence[float | None]) -> tuple[_Floats, _Bools]:
    """``(valores, presentes)`` de una lista con ``None`` donde no hay dato.

    La máscara sale de ``is None`` y no de ``isnan``: una señal que existe y
    vale NaN no es «sin dato», y el bucle por filas no la trataba como tal.
    """
    presentes = np.array([valor is not None for valor in valores], dtype=bool)
    numeros = np.array([np.nan if valor is None else valor for valor in valores], dtype=np.float64)
    return numeros, presentes


def _media_ofertas(cpv4s: list[str | None], stats: CompetenciaStats) -> list[float | None]:
    """Media de ofertas del CPV-4 de cada fila, o la global si el CPV no tiene."""
    medias: list[float | None] = []
    for cpv4 in cpv4s:
        media = stats.media_por_cpv4.get(cpv4) if cpv4 is not None else None
        medias.append(stats.media_global if media is None else media)
    return medias


def _baja_esperada(
    ids: list[str], cpv4s: list[str | None], stats: MargenStats
) -> list[float | None]:
    """p50 de la licitación → baja media del CPV-4 → baja media global."""
    bajas: list[float | None] = []
    for id_externo, cpv4 in zip(ids, cpv4s, strict=True):
        baja = stats.p50_por_licitacion.get(id_externo)
        if baja is None and cpv4 is not None:
            baja = stats.baja_media_por_cpv4.get(cpv4)
        bajas.append(stats.baja_media_global if baja is None else baja)
    return bajas


def _organo_anula(
    organos: list[object], cpvs: list[object], tasas: dict[tuple[str, str], tuple[int, int]]
) -> _Bools:
    """Filas cuyo órgano anula por encima del umbral (F1.4).

    Memoizado por ``(órgano, cpv)``: el lote repite mucho órgano y cada consulta
    son varias búsquedas y un ``pd.notna``. El tipo entra en la clave para que
    ``1`` y ``1.0`` —iguales para un dict— no compartan resultado, porque
    ``str`` los distingue.
    """
    memo: dict[tuple[type[object], object, type[object], object], bool] = {}
    marcas: list[bool] = []
    for organo, cpv in zip(organos, cpvs, strict=True):
        clave = (type(organo), organo, type(cpv), cpv)
        marca = memo.get(clave)
        if marca is None:
            medida = tasa_anulacion(organo, cpv, tasas)
            marca = medida is not None and medida[0] >= ANULACION_UMBRAL
            memo[clave] = marca
        marcas.append(marca)
    return np.array(marcas, dtype=bool)


@dataclass(frozen=True)
class _Puntuaciones:
    """El score de un lote, dimensión a dimensión, en columnas.

    Se calcula para todas las filas —ordenar y filtrar necesitan el score de
    todas—, pero lo que solo sirve para presentar una fila (banderas en lista,
    desglose en dict, explicación en frases) se materializa con :meth:`fila`
    únicamente para las que se devuelven.
    """

    ids: list[str]
    score: npt.NDArray[np.int64]
    bandas: list[str]
    #: Puntos por dimensión ya redondeados, en el orden del desglose y con
    #: ``riesgo`` al final.
    desglose: dict[str, _Floats]
    #: Fracción del peso por dimensión y máscara de «hay fracción» (``None``
    #: en ``HechosDeFila`` donde es falsa).
    fraccion: dict[str, tuple[_Floats, _Bools]]
    #: Una máscara por bandera, en el orden en que el scoring las emite.
    flags: dict[str, _Bools]
    media_ofertas: list[float | None]
    baja_esperada: list[float | None]
    margen_origen: str
    afinidad_metodo: str

    def fila(self, i: int, *, con_explicacion: bool = True) -> FilaPuntuada:
        """La fila ``i`` (posición en el lote) como la devolvía el bucle por filas."""
        score = int(self.score[i])
        flags = [nombre for nombre, marca in self.flags.items() if marca[i]]
        desglose = {dimension: float(puntos[i]) for dimension, puntos in self.desglose.items()}
        explicacion = (
            explicar(
                HechosDeFila(
                    score=score,
                    fraccion={
                        dimension: float(valores[i]) if hay[i] else None
                        for dimension, (valores, hay) in self.fraccion.items()
                    },
                    media_ofertas=self.media_ofertas[i],
                    baja_esperada=self.baja_esperada[i],
                    margen_origen=self.margen_origen,
                    afinidad_metodo=self.afinidad_metodo,
                    risk_flags=tuple(flags),
                )
            )
            if con_explicacion
            else []
        )
        return FilaPuntuada(score, self.bandas[i], flags, desglose, explicacion)


def _puntuar(df: pd.DataFrame, ctx: _ScoringContext) -> _Puntuaciones:
    """Puntúa todas las filas de ``df`` a la vez.

    Lee las columnas ``id_externo``, ``importe``, ``titulo``, ``cpv``,
    ``fecha_limite_dt`` y ``organo_contratacion``; la que falte cuenta como
    vacía en todas las filas, igual que ``row.get`` en el bucle por filas.
    """
    n = len(df)
    w = ctx.weights
    ids = [str(valor) for valor in _valores(df, "id_externo", "")]
    cpvs = _valores(df, "cpv")
    cpv4s = [_cpv4(valor) for valor in cpvs]
    ninguna = np.zeros(n, dtype=bool)
    desglose: dict[str, _Floats] = {}
    fraccion: dict[str, tuple[_Floats, _Bools]] = {}
    # Se rellenan en el orden en que el bucle por filas añadía cada bandera.
    flags: dict[str, _Bools] = {}

    # 1. Importe — sin importe → 50% neutral + flag (penaliza en riesgo, no aquí).
    importe, hay_importe = _columna_float(df, "importe")
    peso = w.get("importe", 0)
    if ctx.imp_p90 > ctx.imp_p10:
        con_rango = hay_importe
        with np.errstate(invalid="ignore"):
            ratio = _acotar_01((importe - ctx.imp_p10) / (ctx.imp_p90 - ctx.imp_p10))
    else:
        # Hay importe pero no percentiles con los que situarlo: neutral medido,
        # y sin frase porque no se puede decir si es alto.
        con_rango = ninguna
        ratio = np.zeros(n)
    desglose["importe"] = _redondear_2(np.where(con_rango, ratio * peso, peso * 0.5))
    fraccion["importe"] = (ratio, con_rango)
    flags["sin_importe"] = ~hay_importe

    # 2. Plazo — sin fecha → 50% neutral + flag. Mismo orden que el if/elif
    # de antes: `np.select` se queda con la primera condición cierta.
    dias, hay_fecha = _dias_hasta_limite(df, ctx.now)
    peso = w.get("plazo", 0)
    escalon = np.select(
        [
            (dias >= 7) & (dias <= 90),
            (dias >= 0) & (dias < 7),
            (dias > 90) & (dias <= 180),
            dias > 180,
        ],
        [1.0, 0.5, 0.7, 0.3],
        default=0.0,  # vencido
    )
    desglose["plazo"] = _redondear_2(np.where(hay_fecha, float(peso) * escalon, peso * 0.5))
    fraccion["plazo"] = (escalon, hay_fecha)
    flags["sin_plazo"] = ~hay_fecha

    # 3. Competencia — media de ofertas por CPV-4 en 24 meses; 1 oferta media =
    # 100% (sin competencia), ≥10 = 0%.
    medias = _media_ofertas(cpv4s, ctx.competencia_stats)
    media, hay_media = _opcionales(medias)
    peso = w.get("competencia", 0)
    f_competencia = 1.0 - _acotar_01((media - 1.0) / 9.0)
    desglose["competencia"] = _redondear_2(np.where(hay_media, f_competencia * peso, peso * 0.5))
    fraccion["competencia"] = (f_competencia, hay_media)
    flags["sin_historico_competencia"] = ~hay_media

    # 4. Margen — baja esperada (≥40% = guerra de precios = 0). `min(q, 1.0)`
    # de Python: 1.0 solo si `q > 1.0`, así que un NaN se queda NaN.
    bajas = _baja_esperada(ids, cpv4s, ctx.margen_stats)
    baja, hay_baja = _opcionales(bajas)
    peso = w.get("margen", 0)
    cociente = baja / 0.40
    f_margen = 1.0 - np.where(cociente > 1.0, 1.0, cociente)
    desglose["margen"] = _redondear_2(np.where(hay_baja, f_margen * peso, peso * 0.5))
    fraccion["margen"] = (f_margen, hay_baja)
    flags["sin_prediccion"] = ~hay_baja

    # 5. Afinidad — similitud precalculada en lote. Sin portfolio, la key se
    # omite del desglose (peso ya redistribuido).
    if ctx.affinity_scores and "afinidad" in w:
        afinidad = np.array(
            [ctx.affinity_scores.get(id_externo, 0.0) for id_externo in ids], dtype=np.float64
        )
        desglose["afinidad"] = _redondear_2(afinidad * w["afinidad"])
        fraccion["afinidad"] = (afinidad, np.ones(n, dtype=bool))

    # 6. Señal técnica. Peso 0 o ausente (perfiles anteriores a la dimensión):
    # key omitida, igual que afinidad — una barra a cero se lee como "sin señal".
    if w.get("senal_tecnica", 0) > 0:
        peso = w["senal_tecnica"]
        if ctx.tech_signal is None:
            # La consulta falló: neutral y sin flag por fila. No es un hueco de
            # esta licitación, y la salud de la respuesta ya lo reporta.
            d_tecnica = np.full(n, peso * 0.5)
            fraccion["senal_tecnica"] = (np.zeros(n), ninguna)
        else:
            fuerza, hay_fuerza = _opcionales([ctx.tech_signal.get(i) for i in ids])
            f_tecnica = _acotar_01(fuerza)
            d_tecnica = np.where(hay_fuerza, f_tecnica * peso, peso * 0.5)
            fraccion["senal_tecnica"] = (f_tecnica, hay_fuerza)
            flags["sin_senal_tecnica"] = ~hay_fuerza
        desglose["senal_tecnica"] = _redondear_2(d_tecnica)

    # 7. Riesgo — penalización pura, fuera de la suma. Son enteros pequeños:
    # restarlos en otro orden da el mismo double.
    sin_titulo = np.array(
        [not str(titulo or "").casefold().strip() for titulo in _valores(df, "titulo", "")],
        dtype=bool,
    )
    flags["sin_titulo"] = sin_titulo
    d_riesgo = np.zeros(n)
    d_riesgo -= np.where(hay_importe, 0.0, 5.0)
    d_riesgo -= np.where(sin_titulo, 3.0, 0.0)
    d_riesgo -= np.where(hay_fecha, 0.0, 2.0)

    # Importe fuera del rango del perfil de usuario (Feature B).
    if ctx.importe_min is not None or ctx.importe_max is not None:
        fuera = ninguna
        if ctx.importe_min is not None:
            fuera = fuera | (importe < ctx.importe_min)
        if ctx.importe_max is not None:
            fuera = fuera | (importe > ctx.importe_max)
        fuera = fuera & hay_importe
        d_riesgo -= np.where(fuera, 15.0, 0.0)
        flags["fuera_de_rango"] = fuera

    # F1.4 — órgano que anula o deja desiertos muchos expedientes. Solo con
    # muestra suficiente y solo si la penalización pesa: con peso 0 el flag
    # diría «penaliza» sin penalizar.
    if ctx.penalizacion_anulacion > 0 and ctx.tasas_anulacion:
        anula = _organo_anula(_valores(df, "organo_contratacion"), cpvs, ctx.tasas_anulacion)
        d_riesgo -= np.where(anula, float(ctx.penalizacion_anulacion), 0.0)
        flags[FLAG_ANULACION] = anula

    # Total: suma de dimensiones (sin riesgo), ya redondeadas, más el riesgo.
    suma = _sumar_como_python(list(desglose.values()))
    desglose["riesgo"] = _redondear_2(d_riesgo)
    score = _score_entero(suma + d_riesgo)
    bandas_por_score = {valor: _band(valor) for valor in set(score.tolist())}
    return _Puntuaciones(
        ids=ids,
        score=score,
        bandas=[bandas_por_score[valor] for valor in score.tolist()],
        desglose=desglose,
        fraccion=fraccion,
        flags=flags,
        media_ofertas=medias,
        baja_esperada=bajas,
        margen_origen=ctx.margen_stats.origen,
        afinidad_metodo=ctx.affinity_method,
    )


def _score_row(
    row: pd.Series,
    ctx: _ScoringContext,
    *,
    con_explicacion: bool = True,
) -> FilaPuntuada:
    """Devuelve (score 0-100, band, risk_flags, desglose, explicacion) para una fila.

    Es el mismo motor que el lote, sobre un lote de una fila: no hay una
    segunda implementación de la fórmula que mantener en paralelo, y los tests
    que fijan cada dimensión a través de esta función fijan la que corre en
    producción.

    ``con_explicacion=False`` omite la explicación (lista vacía).

    La explicación (F1.3) sale de los mismos hechos que el cálculo —la media de
    ofertas del CPV y la baja esperada que el desglose ya convirtió a puntos—
    y no de un segundo paso sobre el desglose: sin ellos las frases tendrían
    que rehacer el cálculo hacia atrás —dividir los puntos por el peso para
    adivinar el hecho—, que es la clase de derivación que ADR-014 prohíbe justo
    porque nadie la revisa.
    """
    return _puntuar(row.to_frame().T, ctx).fila(0, con_explicacion=con_explicacion)


def score_dataframe(
    base_df: pd.DataFrame,
    target_df: pd.DataFrame,
    *,
    importe_percentiles: ImportePercentiles | None = None,
    tecnologia: str | None = None,
) -> pd.DataFrame:
    """Puntúa ``target_df`` con contexto (percentiles, señales) calculado sobre
    ``base_df``. Con ``importe_percentiles`` (los del universo puntuable,
    calculados en SQL — ADR-023), ``base_df`` puede ser una proyección acotada:
    la afinidad es por-fila, así que calcularla sobre el subconjunto equivale a
    calcularla sobre la tabla completa y consultar esos ids.

    Sin perfil de usuario: pensado para endpoints compartidos/cacheados donde
    el score no puede personalizarse por usuario (ver ``get_scoring`` para la
    variante personalizada). Requiere que ``target_df`` tenga las columnas que
    ``_puntuar`` lee (``importe``, ``titulo``, ``cpv``, ``fecha_limite_dt``,
    ``id_externo``).

    Devuelve un DataFrame con columnas ``id_externo``, ``score``, ``band``.
    Aquí no se compone ninguna explicación: solo se devuelve score y banda.
    """
    if target_df.empty:
        return pd.DataFrame(columns=["id_externo", "score", "band"])

    ctx = _build_context(base_df, importe_percentiles=importe_percentiles, tecnologia=tecnologia)
    puntuaciones = _puntuar(target_df, ctx)
    return pd.DataFrame(
        {
            "id_externo": puntuaciones.ids,
            "score": puntuaciones.score.tolist(),
            "band": puntuaciones.bandas,
        }
    )


def _oportunidades(
    df: pd.DataFrame, puntuaciones: _Puntuaciones, seleccion: npt.NDArray[np.intp]
) -> list[ScoredOpportunity]:
    """Los ``ScoredOpportunity`` de las filas ``seleccion`` (posiciones), en ese orden.

    La máscara de presencia es ``Series.notna``, que aplica a cada celda la
    misma comprobación que ``pd.notna``. Es obligatoria: los NULL de Postgres
    llegan como NaN de pandas, que Pydantic rechazaría contra ``str | None``.
    """
    posiciones: list[int] = seleccion.tolist()
    filas = df.iloc[posiciones]

    # Any: celdas crudas de pandas; el tipo lo valida Pydantic al construir el modelo.
    def columna(nombre: str) -> tuple[list[Any], list[bool]]:
        if nombre not in filas.columns:
            return [None] * len(posiciones), [False] * len(posiciones)
        serie = filas[nombre]
        return serie.tolist(), serie.notna().tolist()

    def texto(nombre: str) -> list[str | None]:
        valores, presentes = columna(nombre)
        return [
            str(valor) if presente else None
            for valor, presente in zip(valores, presentes, strict=True)
        ]

    titulos, hay_titulo = columna("titulo")
    organos, hay_organo = columna("organo_contratacion")
    importes, hay_importe = columna("importe")
    fecha_limite = texto("fecha_limite")
    tecnologia = texto("tecnologia")
    fecha_publicacion = texto("fecha_publicacion")
    cpv = texto("cpv")
    ccaa = texto("ccaa")
    ml_tech_principal = texto("ml_tech_principal")
    url = texto("url")
    fuente = texto("fuente")
    estado = texto("estado")
    procedimiento = texto("procedimiento")
    tramitacion = texto("tramitacion")

    oportunidades: list[ScoredOpportunity] = []
    for k, i in enumerate(posiciones):
        fila = puntuaciones.fila(i)
        oportunidades.append(
            ScoredOpportunity(
                id_externo=puntuaciones.ids[i],
                titulo=titulos[k] if hay_titulo[k] else None,
                organo_contratacion=organos[k] if hay_organo[k] else None,
                importe=float(importes[k]) if hay_importe[k] else None,
                fecha_limite=fecha_limite[k],
                tecnologia=tecnologia[k],
                fecha_publicacion=fecha_publicacion[k],
                cpv=cpv[k],
                ccaa=ccaa[k],
                ml_tech_principal=ml_tech_principal[k],
                url=url[k],
                fuente=fuente[k],
                estado=estado[k],
                procedimiento=procedimiento[k],
                tramitacion=tramitacion[k],
                score=fila.score,
                band=fila.band,
                risk_flags=fila.flags,
                desglose=fila.desglose,
                explicacion=fila.explicacion,
            )
        )
    return oportunidades


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def ambito_del_radar(
    organization_id: int | None,
    perfil: dict[str, Any] | None = None,
) -> AmbitoMercado:
    """Ámbito de mercado efectivo del Radar (F6.1), con su procedencia.

    Aplica la precedencia declarada de :mod:`services.ambito_mercado`: perfil
    personal, luego organización, luego nada. Una lectura que falle degrada al
    ámbito global —el universo entero— y **nunca** a una bandeja vacía: quedarse
    sin Radar porque una consulta de configuración falló es peor que puntuar de
    más.
    """
    ajustes: OrganizationSettings | None = None
    if organization_id is not None:
        try:
            from db.repositories.organizations import OrganizationRepository
            from services.organizations import ajustes_guardados

            # `ajustes_guardados` y no `model_validate` sobre el blob: el
            # modelo declara `extra="forbid"`, así que una clave de otra
            # versión tiraba la configuración entera —tecnologías incluidas— y
            # el Radar de una consultora SAP volvía al corpus nacional. La
            # lectura tolerante está escrita una vez, en el servicio dueño.
            ajustes = ajustes_guardados(
                OrganizationRepository().get_settings(int(organization_id)),
                int(organization_id),
            )
        except Exception as exc:
            log.warning("scoring_org_settings_load_error", error=str(exc))
    return resolver_ambito(perfil, ajustes)


def _ambito_como_filtros(
    organization_id: int | None, tecnologia_manual: str | None
) -> LicitacionesFilters:
    """El ámbito de la organización (F6.1), traducido al filtro del universo.

    Es el ámbito por defecto del Radar cuando el usuario no filtra a mano: una
    consultora Microsoft no tiene por qué ver el top-24 de SAP. Sin
    organización, sin configuración o si la lectura falla se devuelve el filtro
    vacío —el Radar degrada al universo entero, nunca a una bandeja vacía.

    Se resolvían las seis dimensiones del ámbito y se usaba **una**: las CCAA,
    los CPV y el importe mínimo se calculaban y se tiraban, así que un admin que
    acotaba su mercado veía el Radar sin acotar y sin ningún aviso.

    Desde 2026-09-19 se aplican las siete, en SQL (``scoring_candidates``):

    - ``cpvs`` por **prefijo** (``cpv_prefijos``). Viajaba en ``cpv``, que es
      igualdad exacta contra la cadena unida: con dos CPV declarados
      (``72,48``) no casaba con ninguna fila y el Radar salía vacío; con uno
      solo, había que teclear los ocho dígitos.
    - ``importe_max``, igual que ``importe_min``: sin importe publicado la fila
      queda fuera en cuanto hay cota.
    - ``procedimientos_excluidos`` por código normalizado; un expediente sin
      procedimiento publicado **no** se excluye.
    - ``tipos_organo`` contra ``organos.tipo`` del maestro. Solo excluye los
      órganos con un tipo conocido y distinto: el maestro aún no rellena
      ``tipo``, y exigirlo vaciaría el Radar en silencio — justo lo que la
      regla «vacío = sin restricción» de :mod:`services.ambito_mercado` evita.
    """
    if tecnologia_manual:
        return LicitacionesFilters(tecnologia=tecnologia_manual)
    ambito = ambito_del_radar(organization_id)
    codigos = [t.strip().upper() for t in ambito.tecnologias if t.strip()]
    cpvs = [c.strip() for c in ambito.cpvs if c.strip()]
    ccaas = [c.strip() for c in ambito.ccaas if c.strip()]
    excluidos = [p.strip() for p in ambito.procedimientos_excluidos if p.strip()]
    tipos = [t.strip() for t in ambito.tipos_organo if t.strip()]
    return LicitacionesFilters(
        tecnologia=",".join(codigos) or None,
        cpv_prefijos=",".join(cpvs) or None,
        ccaa=",".join(ccaas) or None,
        importe_min=ambito.importe_min,
        importe_max=ambito.importe_max,
        procedimientos_excluidos=",".join(excluidos) or None,
        tipos_organo=",".join(tipos) or None,
    )


def _marco_puntuable(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Las filas del repositorio como DataFrame, con importe y plazo ya tipados."""
    df = pd.DataFrame(rows)
    return df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        fecha_limite_dt=pd.to_datetime(df["fecha_limite"], errors="coerce", utc=True),
    )


def _sin_descartadas(df: pd.DataFrame, user_id: int) -> tuple[pd.DataFrame, int]:
    """``df`` sin lo que el usuario descartó en el Radar, y cuántas eran.

    Si la lectura falla se puntúa el universo entero: un ranking con filas de
    más es mejor que ninguno.
    """
    try:
        from db import radar_dismissals

        descartadas = set(radar_dismissals.list_ids(user_id=user_id))
    except Exception as exc:
        log.warning("scoring_dismissals_load_error", error=str(exc))
        descartadas = set()
    if descartadas:
        df = df[~df["id_externo"].astype(str).isin(descartadas)]
    return df, len(descartadas)


def _perfil_guardado(
    organization_id: int | None, user_id: int
) -> tuple[ScoringProfile | None, str]:
    """Perfil que aplica al usuario y el estado de su lectura (``ok`` | ``error``)."""
    try:
        from db.repositories.user_profiles import (
            get_own_user_profile,
            get_user_profile,
        )

        # El repositorio ya no decide en silencio qué hacer sin
        # organización: cada semántica tiene su función y aquí se
        # elige de forma explícita.
        raw_profile = (
            get_user_profile(organization_id, user_id=user_id)
            if organization_id is not None
            else get_own_user_profile(user_id=user_id)
        )
    except Exception as exc:
        log.warning("scoring_profile_load_error", error=str(exc))
        return None, "error"
    if raw_profile is None:
        return None, "ok"
    return (
        ScoringProfile(
            weights=raw_profile.get("weights"),
            afinidad_keywords=raw_profile.get("afinidad_keywords"),
            cpvs=raw_profile.get("cpvs"),
            importe_min=raw_profile.get("importe_min"),
            importe_max=raw_profile.get("importe_max"),
        ),
        "ok",
    )


def get_scoring(
    filters: ScoringFilters,
    organization_id: int | None = None,
    *,
    user_id: int | None = None,
) -> ScoringResult:
    """Puntúa licitaciones y devuelve resultados filtrados/ordenados.

    Si ``user_id`` se pasa, carga el perfil del usuario y aplica sus pesos/keywords,
    y descarta lo que descartó en el Radar. Sin perfil, usa los settings globales.
    """
    log.info(
        "analytics_scoring_start",
        filters=filters.model_dump(exclude_none=True),
        personalized=user_id is not None,
        organization_id=organization_id,
    )
    # ADR-023: proyección acotada desde SQL en vez de la tabla completa.
    # Sin `ids`, el universo puntuable son las oportunidades vivas: estado no
    # terminal Y plazo por vencer (ver `scoring_candidates`, que documenta por
    # qué el estado por sí solo no acotaba nada — el 91% de la tabla lo pasa).
    # En modo page-aligned (`ids`) se traen exactamente esas filas, cualquiera
    # sea su estado y su plazo, para no romper el alineado con el listado.
    if filters.ids:
        rows = _repo.licitaciones_by_ids([str(i) for i in filters.ids])
    else:
        rows = _repo.scoring_candidates(
            hoy_iso=pd.Timestamp.now("UTC").strftime("%Y-%m-%d"),
            filters=_ambito_como_filtros(organization_id, filters.tecnologia),
        )

    if not rows:
        log.info("analytics_scoring_done", total=0)
        return ScoringResult()

    df = _marco_puntuable(rows)

    # Descartes: fuera del universo antes de ordenar, para que el top-N se
    # rellene con las siguientes. En modo page-aligned no aplica: ahí manda el
    # listado, y una fila que el usuario descartó sigue mereciendo su score.
    if filters.exclude_dismissed and user_id is not None and not filters.ids:
        df, descartadas = _sin_descartadas(df, user_id)
        if df.empty:
            log.info("analytics_scoring_done", total=0, descartadas=descartadas)
            return ScoringResult()

    # Cargar perfil del usuario si se proporciona
    profile: ScoringProfile | None = None
    profile_status = "ok"
    if user_id is not None:
        profile, profile_status = _perfil_guardado(organization_id, user_id)

    # Construir contexto inmutable (P10/P90 del universo vivo vía SQL cacheado
    # + señales + settings/perfil). Los percentiles se calculan en Postgres
    # sobre el mismo universo puntuable, no sobre la proyección acotada de este
    # request ni sobre la tabla entera.
    ctx = _build_context(
        df,
        profile=profile,
        importe_percentiles=load_importe_percentiles(),
        tecnologia=filters.tecnologia,
        organization_id=organization_id,
    )

    # Todas las filas se puntúan de una vez; el modelo, solo las devueltas.
    puntuaciones = _puntuar(df, ctx)

    if filters.ids:
        # Page-aligned mode: la restricción por ids ya viene aplicada desde
        # SQL. min_score/band/limit no aplican en este modo.
        seleccion = np.arange(len(df))
        total = len(df)
    else:
        pasa = puntuaciones.score >= filters.min_score
        if filters.band:
            pasa &= np.array([banda == filters.band for banda in puntuaciones.bandas], dtype=bool)
        candidatas = np.flatnonzero(pasa)
        # Se cuenta ANTES de truncar: `total_scored` es cuántas oportunidades
        # pasaron los filtros, no cuántas caben en la página. Con el conteo
        # posterior al corte, un `limit=24` siempre reportaba 24 y no había
        # forma de saber si detrás había 25 o 900.
        total = int(candidatas.size)
        # Orden estable por score descendente: a igual score, el orden de
        # llegada, como el `sort(reverse=True)` de la lista de modelos.
        orden = candidatas[np.argsort(-puntuaciones.score[candidatas], kind="stable")]
        seleccion = orden[: filters.limit]
    scored = _oportunidades(df, puntuaciones, seleccion)

    result = ScoringResult(
        opportunities=scored,
        total_scored=total,
        signals=ScoringSignalsHealth(
            competencia=ctx.competencia_stats.status,
            margen=ctx.margen_stats.status,
            margen_origen=(
                ctx.margen_stats.origen
                if ctx.margen_stats.status != SIGNAL_ERROR
                else ORIGEN_DESCONOCIDO
            ),
            percentiles_fuente=ctx.percentiles_fuente,
            afinidad_metodo=ctx.affinity_method,
            afinidad_origen=ctx.affinity_origen,
            senal_tecnica="error" if ctx.tech_signal is None else "ok",
            perfil=profile_status,
            anulacion_organo=(
                "apagada"
                if ctx.penalizacion_anulacion <= 0
                else "error"
                if ctx.tasas_anulacion is None
                else "ok"
            ),
        ),
    )
    log.info("analytics_scoring_done", total=total, devueltas=len(scored))
    return result


def previsualizar_scoring(
    perfil: ScoringProfile,
    *,
    user_id: int,
    organization_id: int | None = None,
    limit: int = 10,
) -> ScoringPreview:
    """Cómo quedaría el Radar con ``perfil``, sin guardarlo.

    Puntúa dos veces el mismo universo —el del Radar: vivo, en el ámbito de la
    organización y sin lo descartado— con el perfil de prueba y con el que el
    usuario tiene guardado, y devuelve las primeras de la prueba con el puesto
    que ocupan hoy. Las dos pasadas comparten filas y percentiles: lo único
    que cambia entre ellas es el perfil, que es lo que se quiere medir.

    No lee ni escribe la caché del ranking ni toca ``user_profiles``.
    """
    rows = _repo.scoring_candidates(
        hoy_iso=pd.Timestamp.now("UTC").strftime("%Y-%m-%d"),
        filters=_ambito_como_filtros(organization_id, None),
    )
    if not rows:
        return ScoringPreview()

    df, _descartadas = _sin_descartadas(_marco_puntuable(rows), user_id)
    if df.empty:
        return ScoringPreview()

    guardado, _estado = _perfil_guardado(organization_id, user_id)
    percentiles = load_importe_percentiles()
    ctx_actual = _build_context(
        df, profile=guardado, importe_percentiles=percentiles, organization_id=organization_id
    )
    # El mismo p50 en las dos pasadas: leído dos veces, un upsert del job de ML
    # entre lecturas movería puestos sin que el perfil cambiara.
    ctx_prueba = _build_context(
        df,
        profile=perfil,
        importe_percentiles=percentiles,
        organization_id=organization_id,
        margen_stats=ctx_actual.margen_stats,
    )
    actual = _puntuar(df, ctx_actual)
    prueba = _puntuar(df, ctx_prueba)

    # Mismo desempate que `get_scoring`: orden estable por score descendente.
    orden_actual = np.argsort(-actual.score, kind="stable")
    orden_prueba = np.argsort(-prueba.score, kind="stable")
    puestos = np.arange(1, len(df) + 1)
    puesto_actual = np.empty(len(df), dtype=np.intp)
    puesto_actual[orden_actual] = puestos
    puesto_prueba = np.empty(len(df), dtype=np.intp)
    puesto_prueba[orden_prueba] = puestos

    primeras = orden_prueba[:limit]
    dentro = set(primeras.tolist())
    desplazadas = np.array(
        [i for i in orden_actual[:limit].tolist() if i not in dentro], dtype=np.intp
    )

    def filas(seleccion: npt.NDArray[np.intp]) -> list[ScoringPreviewItem]:
        return [
            ScoringPreviewItem(
                id_externo=oportunidad.id_externo,
                titulo=oportunidad.titulo,
                organo_contratacion=oportunidad.organo_contratacion,
                importe=oportunidad.importe,
                fecha_limite=oportunidad.fecha_limite,
                score=oportunidad.score,
                band=oportunidad.band,
                posicion=int(puesto_prueba[i]),
                score_actual=int(actual.score[i]),
                posicion_actual=int(puesto_actual[i]),
            )
            for oportunidad, i in zip(
                _oportunidades(df, prueba, seleccion), seleccion.tolist(), strict=True
            )
        ]

    preview = ScoringPreview(
        opportunities=filas(primeras),
        salen=filas(desplazadas),
        total_scored=len(df),
        afinidad_origen=ctx_prueba.affinity_origen,
    )
    log.info(
        "analytics_scoring_preview_done",
        total=len(df),
        organization_id=organization_id,
        salen=len(preview.salen),
    )
    return preview
