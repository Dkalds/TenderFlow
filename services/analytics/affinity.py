"""Afinidad semántica entre oportunidades y el portfolio explícito del usuario.

El portfolio se construye únicamente con señales declaradas: keywords, CPVs y
referencias/contratos aportados por el perfil. Nunca se infiere una empresa por
nombre. Si el motor de embeddings no está disponible (o falla), se conserva el
fallback determinista histórico de coincidencias de keywords.

**S2.4 — de dónde sale el portfolio.** Hasta 2026-09 solo había una fuente: el
perfil personal de quien mira el Radar. Quien no lo había rellenado —la
mayoría— veía la afinidad neutral en todas las filas, aunque su organización
tuviera declaradas referencias y tecnologías desde S2.2. Ahora hay dos fuentes
y un orden: el perfil personal manda, y la capacidad de la organización lo
suple cuando no lo hay (:func:`resolve_portfolio`). Cuál de las dos se usó no
se calla: viaja en ``PortfolioResolution.origen`` para que el desglose del
Radar pueda decirlo.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import islice
from typing import Any, Literal

import numpy as np
import pandas as pd
from pandas.api.types import infer_dtype

from observability.logging import get_logger
from shared.dto import OrganizationCapabilities

log = get_logger(__name__)

#: De dónde salió el portfolio con el que se puntuó la afinidad. ``ninguno``
#: significa que no había ninguna señal declarada —ni personal ni corporativa—
#: y la afinidad es la que dan las keywords globales de configuración, que no
#: describen a nadie en particular.
PortfolioOrigen = Literal["perfil", "organizacion", "ninguno"]


@dataclass(frozen=True)
class AffinityPortfolio:
    """Señales explícitas que describen el trabajo que una organización sabe hacer."""

    keywords: tuple[str, ...] = ()
    cpvs: tuple[str, ...] = ()
    contracts: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return bool(self.keywords or self.cpvs or self.contracts)


@dataclass(frozen=True)
class AffinityBatch:
    """Resultado reproducible para un lote de oportunidades."""

    scores: dict[str, float] = field(default_factory=dict)
    method: str = "unavailable"


#: Tope de keywords de afinidad que se puntúan, y de caracteres por keyword.
#:
#: ``_keyword_pattern`` compila **una** alternancia con todas y la evalúa sobre
#: las ~1.600 candidatas del Radar en cada carga: con decenas de miles de
#: keywords de tres letras, la regex bloqueaba el GIL de todo el proceso. El
#: perfil las rechaza con 422 (``UserProfileBody``); aquí se acota también lo
#: que ya estaba guardado, que no pasó por esa validación.
MAX_KEYWORDS_AFINIDAD = 50
MAX_LONGITUD_KEYWORD = 60


def _clean(values: Sequence[object] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _clean_keywords(values: Sequence[object] | None) -> tuple[str, ...]:
    """:func:`_clean` más el tope de :data:`MAX_KEYWORDS_AFINIDAD`.

    Una keyword demasiado larga se descarta en vez de recortarla: cortada a mitad
    de palabra casaría con otra cosa. Se descartan antes de contar, así que una
    larga no gasta un hueco de las 50.
    """
    limpias = (kw for kw in _clean(values) if len(kw) <= MAX_LONGITUD_KEYWORD)
    return tuple(islice(limpias, MAX_KEYWORDS_AFINIDAD))


def build_portfolio(
    *,
    keywords: list[str] | None = None,
    cpvs: list[str] | None = None,
    contracts: list[Any] | None = None,
) -> AffinityPortfolio:
    """Normaliza un perfil, aceptando contratos como texto o mappings tipados."""
    contract_texts: list[str] = []
    for contract in contracts or []:
        if isinstance(contract, str):
            contract_texts.append(contract)
            continue
        if isinstance(contract, dict):
            parts = [
                str(contract.get(key) or "").strip() for key in ("titulo", "descripcion", "cpv")
            ]
            text = " · ".join(part for part in parts if part)
            if text:
                contract_texts.append(text)
    return AffinityPortfolio(
        keywords=_clean_keywords(keywords),
        cpvs=_clean(cpvs),
        contracts=_clean(contract_texts),
    )


@dataclass(frozen=True)
class PortfolioResolution:
    """El portfolio con el que se puntúa y de dónde salió."""

    portfolio: AffinityPortfolio
    origen: PortfolioOrigen


def build_portfolio_from_capabilities(
    capabilities: OrganizationCapabilities,
    tecnologias: list[str] | None = None,
) -> AffinityPortfolio:
    """Portfolio derivado del perfil de capacidad de la organización (S2.2).

    Las referencias entran por dos caminos porque miden cosas distintas: su
    ``tecnologia`` es una *keyword* (casa por palabra en título y descripción,
    igual que las del perfil personal) y su texto completo —órgano, tecnología
    y expediente— es un *contract*, que es lo que el motor de embeddings
    compara semánticamente. Las familias declaradas en la configuración de la
    organización se suman como keywords: son lo que dice que vende, aunque
    todavía no tenga una referencia que lo acredite.
    """
    keywords: list[str] = [
        referencia.tecnologia for referencia in capabilities.referencias if referencia.tecnologia
    ]
    keywords.extend(tecnologias or [])
    contracts: list[str] = []
    for referencia in capabilities.referencias:
        partes = [
            referencia.organo,
            referencia.tecnologia or "",
            referencia.expediente_id or "",
        ]
        texto = " · ".join(parte for parte in partes if parte)
        if texto:
            contracts.append(texto)
    return AffinityPortfolio(
        keywords=_clean_keywords(keywords),
        cpvs=(),
        contracts=_clean(contracts),
    )


def build_organization_portfolio(organization_id: int) -> AffinityPortfolio:
    """Lee capacidad y familias declaradas de la organización y las convierte.

    Import diferido: ``services/analytics/*`` se importa desde el scorer, que
    corre en caliente en cada request del Radar, y arrastrar los repositorios
    en el import del módulo encarecería incluso a quien no tenga organización.
    """
    from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
    from db.repositories.organizations import OrganizationRepository

    capabilities = OrganizationCapabilities.model_validate(
        OrganizationCapabilitiesRepository().get(organization_id)
    )
    ajustes = OrganizationRepository().get_settings(organization_id)
    crudas = ajustes.get("tecnologias")
    tecnologias = [str(valor) for valor in crudas] if isinstance(crudas, list) else []
    return build_portfolio_from_capabilities(capabilities, tecnologias)


def resolve_portfolio(
    *,
    keywords: list[str] | None = None,
    cpvs: list[str] | None = None,
    organization_id: int | None = None,
    tiene_perfil: bool = False,
) -> PortfolioResolution:
    """Decide con qué portfolio se puntúa y declara de dónde salió.

    Orden: perfil personal → capacidad de la organización → nada. El perfil
    manda porque es la señal más específica —quien lo rellenó dijo a qué se
    dedica *él*—, y la organización lo suple en vez de mezclarse con él: una
    mezcla haría que el Radar de un especialista se pareciera al de su empresa
    sin que él lo hubiera pedido.

    ``tiene_perfil`` distingue las keywords del usuario de las de
    ``settings.SCORING_AFINIDAD_KEYWORDS``, que el scorer usa como valor por
    defecto. Sin esa distinción, cualquier instalación con keywords globales
    reportaría origen ``perfil`` para todo el mundo.
    """
    personal = build_portfolio(keywords=keywords, cpvs=cpvs)
    if tiene_perfil and personal.available:
        return PortfolioResolution(portfolio=personal, origen="perfil")
    if organization_id is not None:
        try:
            corporativo = build_organization_portfolio(organization_id)
        except Exception as exc:
            log.warning("scoring_affinity_org_portfolio_error", error=str(exc)[:200])
            corporativo = AffinityPortfolio()
        if corporativo.available:
            return PortfolioResolution(portfolio=corporativo, origen="organizacion")
    return PortfolioResolution(portfolio=personal, origen="ninguno")


def _candidate_text(titulo: object, descripcion: object, cpv: object) -> str:
    parts = [
        str(titulo or "").strip(),
        str(descripcion or "").strip(),
        str(cpv or "").strip(),
    ]
    return " · ".join(part for part in parts if part)


@lru_cache(maxsize=256)
def _prefijos_cpv(portfolio_cpvs: tuple[str, ...]) -> tuple[str, ...]:
    """Por dónde empieza todo lo que cubre cada CPV del perfil.

    Los ceros finales de un CPV son relleno: ``72000000`` es la división 72
    entera y ``72200000``, el grupo 722. Comparados a cuatro dígitos («7200»)
    no casaban con casi nada de lo que cuelga de ellos. Un código más fino se
    queda en sus cuatro primeros y cubre a sus hermanos de clase. La división
    son siempre dos dígitos: en ``30000000`` el cero del 30 no es relleno.
    """
    return tuple(cpv[:4].rstrip("0").ljust(2, "0") for cpv in portfolio_cpvs if len(cpv) >= 4)


def _cpv_similarity(candidate: Any, portfolio_cpvs: tuple[str, ...]) -> float:
    """1,0 con el mismo código; 0,8 si cae dentro de lo que cubre alguno del perfil."""
    candidate_cpv = str(candidate or "").strip()
    if candidate_cpv in portfolio_cpvs:
        return 1.0
    return 0.8 if candidate_cpv.startswith(_prefijos_cpv(portfolio_cpvs)) else 0.0


def _keyword_pattern(keywords: tuple[str, ...]) -> re.Pattern[str] | None:
    """Alternancia con límites de palabra, compilada una vez por lote.

    El fallback comparaba con ``in``: "sap" daba positivo dentro de
    "pasaporte" y "erp" dentro de "superposición", así que la afinidad —cuyo
    peso por defecto es 15— premiaba coincidencias que no existen. Es el mismo
    patrón que ya usa ``scraper/filters.py`` para decidir qué entra a la BD.
    """
    limpias = [kw.strip() for kw in keywords if kw.strip()]
    if not limpias:
        return None
    return re.compile(
        r"\b(" + "|".join(re.escape(kw) for kw in limpias) + r")\b",
        flags=re.IGNORECASE,
    )


def _fallback_score(
    titulo: object,
    descripcion: object,
    cpv: object,
    portfolio: AffinityPortfolio,
    pattern: re.Pattern[str] | None,
) -> float:
    """Fallback histórico: ``min(hits/3, 1)``; CPV explícito añade match exacto.

    Se busca en título **y descripción**: el título de un pliego español dice
    "servicios de mantenimiento del sistema de gestión económica" mucho más a
    menudo de lo que nombra la tecnología.
    """
    hits = 0
    if pattern is not None:
        texto = " ".join(part for part in (str(titulo or ""), str(descripcion or "")) if part)
        hits = len({match.group(0).casefold() for match in pattern.finditer(texto)})
    keyword_score = min(hits / 3.0, 1.0)
    return max(keyword_score, _cpv_similarity(cpv, portfolio.cpvs))


def _columnas_como_iterrows(df: pd.DataFrame, nombres: tuple[str, ...]) -> list[list[object]]:
    """Los valores de cada columna tal como los daba ``row.get`` de ``iterrows``.

    ``iterrows`` construye cada fila como una ``Series`` a partir de la matriz
    intercalada (``df.values``), y desde pandas 3 (el mínimo de
    ``requirements.in``) esa ``Series`` infiere el dtype de texto cuando todos los valores de la fila son
    texto o ausentes: entonces un ``None`` sale como ``nan``. En el resto de
    filas se queda ``None``. Aquí importa porque ``str(nan or "")`` es «nan» y
    ``str(None or "")`` es «»: el texto que se codifica, y con él el embedding
    y la afinidad, cambiaban (lo destapó el test de paridad con pandas 3 en CI).
    Se reproduce la regla solo en las filas donde hay un ``None`` que mirar, así
    que no se construye una ``Series`` por fila. ``None`` en toda la columna si
    no existe, como ``row.get``.
    """
    matriz = df.values
    es_fila_de_texto: dict[int, bool] = {}
    columnas: list[list[object]] = []
    for nombre in nombres:
        if nombre not in df.columns:
            columnas.append([None] * len(df))
            continue
        valores: list[object] = list(matriz[:, df.columns.get_loc(nombre)])
        for i, valor in enumerate(valores):
            if valor is not None:
                continue
            if i not in es_fila_de_texto:
                es_fila_de_texto[i] = infer_dtype(matriz[i], skipna=True) == "string"
            if es_fila_de_texto[i]:
                valores[i] = math.nan
        columnas.append(valores)
    return columnas


def score_affinity_batch(df: pd.DataFrame, portfolio: AffinityPortfolio) -> AffinityBatch:
    """Puntúa afinidad 0..1 en lote, con embeddings normalizados y fallback estable.

    Lee título, descripción y CPV como columnas, no con ``iterrows``: construir
    una ``Series`` por fila para leer tres campos era casi todo su coste (~200
    → ~25 ms medidos en local con 2 k filas y el fallback por keywords).
    """
    if df.empty or not portfolio.available:
        return AffinityBatch()

    ids = [str(value) for value in df.get("id_externo", pd.Series(dtype=str)).tolist()]
    titulos, descripciones, cpvs = _columnas_como_iterrows(df, ("titulo", "descripcion", "cpv"))
    pattern = _keyword_pattern(portfolio.keywords)
    fallback = {
        row_id: round(_fallback_score(titulo, descripcion, cpv, portfolio, pattern), 6)
        for row_id, titulo, descripcion, cpv in zip(ids, titulos, descripciones, cpvs, strict=True)
    }

    try:
        from services.embeddings import embeddings_masivos_disponibles, encode_texts

        # «Masivos» y no solo «disponibles»: esto codifica el lote entero
        # (~1.600 candidatas por carga del Radar) dentro de la petición, y el
        # motor ONNX de la API es para la consulta, no para eso.
        if not embeddings_masivos_disponibles():
            return AffinityBatch(scores=fallback, method="keyword_cpv_fallback")

        portfolio_items = [
            *portfolio.keywords,
            *(f"CPV {cpv}" for cpv in portfolio.cpvs),
            *portfolio.contracts,
        ]
        candidates = [
            _candidate_text(titulo, descripcion, cpv)
            for titulo, descripcion, cpv in zip(titulos, descripciones, cpvs, strict=True)
        ]
        vectors = encode_texts([*portfolio_items, *candidates])
        split = len(portfolio_items)
        portfolio_vectors = np.asarray(vectors[:split], dtype=float)
        candidate_vectors = np.asarray(vectors[split:], dtype=float)
        if (
            portfolio_vectors.ndim != 2
            or candidate_vectors.ndim != 2
            or len(candidate_vectors) != len(candidates)
        ):
            raise ValueError("shape de embeddings inesperada")

        similarities = candidate_vectors @ portfolio_vectors.T
        semantic_scores = similarities.max(axis=1)
        scores = {
            row_id: round(
                max(
                    0.0,
                    min(1.0, float(semantic)),
                    _cpv_similarity(cpv, portfolio.cpvs),
                ),
                6,
            )
            for row_id, cpv, semantic in zip(ids, cpvs, semantic_scores, strict=True)
        }
        return AffinityBatch(scores=scores, method="semantic_embeddings")
    except Exception as exc:
        log.warning("scoring_affinity_fallback", error=str(exc))
        return AffinityBatch(scores=fallback, method="keyword_cpv_fallback")
