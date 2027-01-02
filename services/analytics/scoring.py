"""Opportunity scoring — puntuación 0-100 genérica para cualquier pliego.

Dimensiones (pesos configurables en ``settings.SCORING_WEIGHTS``, suman 100):

- **importe** (25): ratio P10-P90 del universo puntuable — el mercado abierto
  de hoy, no la tabla entera (ver ``load_importe_percentiles``). Sin importe, o
  con un 0, que es «no informado» → 50% neutral + flag.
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

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import TypeAdapter

from config import settings
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from observability.logging import get_logger
from services.ambito_mercado import AmbitoMercado, resolver_ambito
from services.analytics._scoring_core import (
    FLAG_ANULACION,
    ScoringProfile,
    _effective_weights,
    _Puntuaciones,
    _puntuar,
    _ScoringContext,
)
from services.analytics._scoring_models import (
    ElegibilidadEstado,
    ScoredOpportunity,
    ScoringFilters,
    ScoringResult,
    _build_signals_health,
    _oportunidades,
    banda_concurrible,
)
from services.analytics.affinity import resolve_portfolio, score_affinity_batch
from services.analytics.para_ti import clasificar, sin_excluidas
from services.analytics.scoring_signals import (
    ImportePercentiles,
    MargenStats,
    con_p50_del_lote,
    load_competencia_stats,
    load_importe_percentiles,
    load_margen_stats,
)
from services.precalculo import Precalculo
from shared.dto import OrganizationSettings

# Los tipos que `api/` y `scheduler/` importan de aquí junto a las funciones.
__all__ = ["ScoringFilters", "ScoringProfile", "ScoringResult"]

log = get_logger(__name__)

_repo = AggregateRepository()


# ---------------------------------------------------------------------------
# Construcción del contexto (separa la lectura de settings del cómputo puro)
# ---------------------------------------------------------------------------


def _senal_de_las_abiertas() -> dict[str, float | None]:
    hoy_iso = pd.Timestamp.now("UTC").strftime("%Y-%m-%d")
    ids = [str(fila["id_externo"]) for fila in _repo.scoring_candidates(hoy_iso=hoy_iso)]
    senal = _repo.tech_signal_by_ids(ids)
    # ``None`` si no tiene ninguna: así se distingue de la que aún no estaba.
    return {i: senal.get(i) for i in ids}


#: La señal sin filtro de tecnología de todo lo puntuable. En frío son 2.500 bloques de
#: disco: 1,6 s en producción (2027-01-02), en el Radar y en la lista.
SENAL_TECNICA = Precalculo(
    "sc_senal_tecnica", TypeAdapter(dict[str, float | None]), _senal_de_las_abiertas
)


def _load_tech_signal(df: pd.DataFrame, tecnologia: str | None) -> dict[str, float] | None:
    """Fuerza de la señal técnica por id, o None si la consulta falla."""
    if "id_externo" not in df.columns or df.empty:
        return {}
    ids = [str(value) for value in df["id_externo"].tolist()]
    leido = None if tecnologia else SENAL_TECNICA.leer()
    hecha = leido[1] if leido else {}
    try:
        senal = _repo.tech_signal_by_ids([i for i in ids if i not in hecha], tecnologia=tecnologia)
        return senal | {i: f for i in ids if (f := hecha.get(i)) is not None}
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


class _NoPrecargado:
    """Centinela tipado para distinguir señal no precargada de error (``None``)."""


_NO_PRECARGADO = _NoPrecargado()


def _build_context(
    df: pd.DataFrame,
    profile: ScoringProfile | None = None,
    *,
    importe_percentiles: ImportePercentiles | None = None,
    tecnologia: str | None = None,
    organization_id: int | None = None,
    tech_signal_precargada: dict[str, float] | _NoPrecargado | None = _NO_PRECARGADO,
    margen_stats: MargenStats | None = None,
    tasas_anulacion_precargadas: (
        dict[tuple[str, str], tuple[int, int]] | _NoPrecargado | None
    ) = _NO_PRECARGADO,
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
        valid_imp = valid_imp[valid_imp > 0]
        imp_p10 = float(valid_imp.quantile(0.10)) if len(valid_imp) > 0 else 0.0
        imp_p90 = float(valid_imp.quantile(0.90)) if len(valid_imp) > 0 else 0.0
        percentiles_fuente = "lote_local" if len(valid_imp) > 0 else "sin_datos"

    # Solo se consulta si la dimensión pesa: un perfil legado sin la clave no
    # paga la query. Si el llamador ya la cargó para el mismo ``df`` (p. ej.
    # ``comparar_perfiles``), se reutiliza sin repetir el viaje a BD.
    if eff_weights.get("senal_tecnica", 0) > 0:
        tech_signal = (
            _load_tech_signal(df, tecnologia)
            if isinstance(tech_signal_precargada, _NoPrecargado)
            else tech_signal_precargada
        )
    else:
        tech_signal = {}

    # F1.4: el perfil manda si trae la clave (ponerla a 0 la apaga); si no, la
    # configuración global. Un perfil anterior a la penalización no la apaga
    # por omisión.
    penalizacion = int(
        weights_raw.get(FLAG_ANULACION, settings.SCORING_WEIGHTS.get(FLAG_ANULACION, 0))
    )
    if penalizacion > 0:
        tasas = (
            _load_tasas_anulacion(df)
            if isinstance(tasas_anulacion_precargadas, _NoPrecargado)
            else tasas_anulacion_precargadas
        )
    else:
        tasas = {}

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


def score_dataframe(
    base_df: pd.DataFrame,
    target_df: pd.DataFrame,
    *,
    importe_percentiles: ImportePercentiles | None = None,
) -> pd.DataFrame:
    """Puntúa ``target_df`` con contexto (percentiles, señales) calculado sobre
    ``base_df``. Con ``importe_percentiles`` (los del universo puntuable,
    calculados en SQL — ADR-023), ``base_df`` puede ser una proyección acotada:
    la afinidad es por-fila, así que calcularla sobre el subconjunto equivale a
    calcularla sobre la tabla completa y consultar esos ids.

    Sin perfil de usuario: pensado para endpoints compartidos/cacheados donde
    el score no puede personalizarse por usuario (ver ``get_scoring`` para la
    variante personalizada). Requiere que ``target_df`` tenga las columnas que
    ``_puntuar`` lee (``importe``, ``titulo``, ``cpv``, ``procedimiento``,
    ``fecha_limite_dt``, ``id_externo``).

    Devuelve un DataFrame con columnas ``id_externo``, ``score``, ``band``.
    Aquí no se compone ninguna explicación: solo se devuelve score y banda.
    """
    if target_df.empty:
        return pd.DataFrame(columns=["id_externo", "score", "band"])

    puntuaciones = _puntuar(
        target_df, _build_context(base_df, importe_percentiles=importe_percentiles)
    )
    return pd.DataFrame(
        {
            "id_externo": puntuaciones.ids,
            "score": puntuaciones.score.tolist(),
            "band": puntuaciones.bandas,
        }
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def ambito_del_radar(organization_id: int | None) -> AmbitoMercado:
    """Ámbito de mercado efectivo del Radar (F6.1), con su procedencia.

    El de la organización, o ninguno. Una lectura que falle degrada al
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
    return resolver_ambito(None, ajustes)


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


def universo_de_la_organizacion(
    organization_id: int, *, hoy_iso: str, nifs: set[str]
) -> tuple[Sequence[Mapping[str, object]], dict[str, str]]:
    """El universo del Radar en su ámbito, sin puntuar, y a qué marcos no la admitieron.

    Lo segundo es ``{id_externo: motivo}``, con la misma evidencia que la señal de
    elegibilidad de la bandeja.
    """
    filas = _repo.scoring_candidates(
        hoy_iso=hoy_iso, filters=_ambito_como_filtros(organization_id, None)
    )
    marcos = sorted({str(fila["marco_ref"]) for fila in filas if fila.get("marco_ref")})
    elegibilidad = evaluar_elegibilidad_lote(
        pd.DataFrame(filas),
        nifs_org=nifs,
        # La solvencia no entra: aquí solo se pregunta por la admisión en el marco.
        mejor_facturacion=None,
        umbrales_economicos={},
        admitidos_marcos=_repo.admitidos_de_marcos(marcos),
    )
    return filas, {
        lic: motivos[0]
        for lic, (estado, motivos) in elegibilidad.items()
        if estado == "no_elegible"
    }


def _marco_puntuable(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Las filas del repositorio como DataFrame, con importe y plazo ya tipados."""
    df = pd.DataFrame(rows)
    return df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        # Sin `mixed`, pandas toma el formato de la primera fila y da por «sin
        # fecha límite» las que la traen en otro (con hora o solo el día).
        fecha_limite_dt=pd.to_datetime(
            df["fecha_limite"], format="mixed", errors="coerce", utc=True
        ),
    )


def _sin_descartadas(
    df: pd.DataFrame, user_id: int, organization_id: int | None
) -> tuple[pd.DataFrame, int]:
    """``df`` sin lo que el usuario descartó en el Radar, y cuántas eran.

    Si la lectura falla se puntúa el universo entero: un ranking con filas de
    más es mejor que ninguno.
    """
    try:
        from db import radar_dismissals

        descartadas = set(
            radar_dismissals.list_ids(user_id=user_id, organization_id=organization_id)
        )
    except Exception as exc:
        log.warning("scoring_dismissals_load_error", error=str(exc))
        descartadas = set()
    if descartadas:
        df = df[~df["id_externo"].astype(str).isin(descartadas)]
    return df, len(descartadas)


def _sin_oportunidad(df: pd.DataFrame, organization_id: int) -> pd.DataFrame:
    """``df`` sin lo que ya tiene oportunidad en la organización, en cualquier estado.

    Si la lectura falla se puntúa el universo entero, como con los descartes.
    """
    try:
        from db.repositories.pursuits import PursuitRepository

        con_oportunidad = PursuitRepository().licitacion_ids(organization_id)
    except Exception as exc:
        log.warning("scoring_pursuits_load_error", error=str(exc))
        return df
    return df[~df["id_externo"].astype(str).isin(con_oportunidad)]


def _anotar_oportunidades(oportunidades: list[ScoredOpportunity], organization_id: int) -> None:
    """Pone en cada fila devuelta la oportunidad que la organización ya tiene, si la tiene."""
    try:
        existentes = _repo.oportunidad_por_ids(
            organization_id, [o.id_externo for o in oportunidades]
        )
    except Exception as exc:
        log.warning("scoring_pursuits_load_error", error=str(exc))
        return
    for oportunidad in oportunidades:
        if (existente := existentes.get(oportunidad.id_externo)) is not None:
            oportunidad.pursuit_id = existente["id"]
            oportunidad.pursuit_status = existente["status"]


def _ids_de_mis_alertas(user_id: int, organization_id: int, hoy_iso: str) -> tuple[list[str], int]:
    """Lo que casa con las reglas activas y no tiene oportunidad, y cuántas reglas son.

    Las reglas son las de la Agenda (``get_agenda``): las propias y las
    compartidas con la organización. Un fallo al leerlas o al evaluar una se
    propaga: el ranking entero no es «de tus alertas», y una lista a medias
    diría que no queda nada por revisar.
    """
    # Perezosos: `watchlist_rules` importa este módulo para resolver la banda.
    from db.repositories.pursuits import PursuitRepository
    from services.watchlist_rules import ids_abiertas_que_casan, list_rules

    reglas = [regla for regla in list_rules(user_id, organization_id) if regla.active]
    if not reglas:
        return [], 0
    con_oportunidad = PursuitRepository().licitacion_ids(organization_id)
    ids = ids_abiertas_que_casan(reglas, hoy_iso=hoy_iso, estricta=True)
    return [i for i in ids if i not in con_oportunidad], len(reglas)


def _perfil_guardado(
    organization_id: int | None, user_id: int
) -> tuple[ScoringProfile | None, str]:
    """Perfil que aplica al usuario y el estado de su lectura (``ok`` | ``error``).

    Un perfil es siempre de una organización (v203): sin ella no hay ninguno.
    """
    if organization_id is None:
        return None, "ok"
    try:
        from db.repositories.user_profiles import get_user_profile

        raw_profile = get_user_profile(organization_id, user_id=user_id)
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
            ccaa=raw_profile.get("ccaa"),
            excluidas=raw_profile.get("excluidas"),
        ),
        "ok",
    )


def evaluar_elegibilidad_lote(
    df: pd.DataFrame,
    *,
    nifs_org: set[str],
    mejor_facturacion: float | None,
    umbrales_economicos: dict[str, float],
    admitidos_marcos: dict[str, tuple[set[str], bool]],
) -> dict[str, tuple[ElegibilidadEstado, list[str]]]:
    """Señal de elegibilidad por licitación. Pura: sin BD.

    Nunca afirma ``no_elegible`` sin evidencia comprobable (ADR-014):
    - En un contrato basado en acuerdo marco o SDA, solo marca ``no_elegible``
      si la organización declaró NIF, el marco existe con admitidos, todos
      tienen NIF publicado y ninguno coincide. En otro caso marca ``revisar``.
    - En solvencia económica oficial (volumen anual de negocios), marca
      ``no_elegible`` si la organización declaró facturación y su mejor
      ejercicio queda por debajo del umbral oficial.
    """
    from shared.numeric import formatear_euros

    salida: dict[str, tuple[ElegibilidadEstado, list[str]]] = {}
    if df.empty or "id_externo" not in df.columns:
        return salida
    ids = df["id_externo"].astype(str).tolist()
    sistemas = (
        df["sistema_contratacion"].tolist()
        if "sistema_contratacion" in df.columns
        else [None] * len(ids)
    )
    marcos = df["marco_ref"].tolist() if "marco_ref" in df.columns else [None] * len(ids)
    for id_ext, sistema_raw, marco_raw in zip(ids, sistemas, marcos, strict=True):
        sistema = str(sistema_raw) if pd.notna(sistema_raw) and sistema_raw else None
        marco_ref = str(marco_raw) if pd.notna(marco_raw) and marco_raw else None
        motivos: list[str] = []
        impedimento = False
        revisar = False
        comprobado = False

        if sistema in ("basado_marco", "basado_sda"):
            admitidos = admitidos_marcos.get(marco_ref) if marco_ref else None
            if admitidos is not None and admitidos[0]:
                nifs_admitidos, hay_sin_nif = admitidos
                if nifs_org:
                    if nifs_org & nifs_admitidos:
                        comprobado = True
                    elif not hay_sin_nif:
                        impedimento = True
                        motivos.append(
                            "Contrato basado en acuerdo marco: tu organización no figura entre los admitidos."
                        )
                    else:
                        revisar = True
                        motivos.append(
                            "Contrato basado en acuerdo marco: hay admitidos sin NIF publicado; comprueba tu admisión."
                        )
                else:
                    revisar = True
                    motivos.append(
                        "Contrato basado en acuerdo marco: declara tu NIF en Equipo para comprobar si estás admitido."
                    )
            else:
                revisar = True
                motivos.append(
                    "Contrato basado en acuerdo marco o SDA: solo pueden ofertar las empresas admitidas."
                )

        umbral = umbrales_economicos.get(id_ext)
        if umbral is not None and mejor_facturacion is not None:
            comprobado = True
            if mejor_facturacion < umbral:
                impedimento = True
                motivos.append(
                    f"Solvencia económica oficial ({formatear_euros(umbral)}) superior a tu "
                    f"mejor facturación declarada ({formatear_euros(mejor_facturacion)})."
                )

        if impedimento:
            salida[id_ext] = ("no_elegible", motivos)
        elif revisar:
            salida[id_ext] = ("revisar", motivos)
        elif comprobado:
            salida[id_ext] = ("sin_impedimentos", [])
        else:
            salida[id_ext] = ("desconocido", [])
    return salida


def _cargar_elegibilidad(
    df: pd.DataFrame, organization_id: int | None
) -> dict[str, tuple[ElegibilidadEstado, list[str]]]:
    """Lee NIFs, facturación, umbrales oficiales y admitidos del marco en lote. Fail-open."""
    if df.empty or "id_externo" not in df.columns:
        return {}
    ids = [str(v) for v in df["id_externo"].tolist()]
    nifs_org: set[str] = set()
    mejor_facturacion: float | None = None
    if organization_id is not None:
        try:
            from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
            from db.repositories.organization_nifs import OrganizationNifRepository

            nifs_org = {
                n.strip().upper()
                for n in OrganizationNifRepository().nifs(organization_id)
                if n and n.strip()
            }
            cap = OrganizationCapabilitiesRepository().get(organization_id)
            importes_fac = [
                float(imp)
                for f in cap.get("facturacion", [])
                if (imp := f.get("importe_eur")) is not None
            ]
            mejor_facturacion = max(importes_fac) if importes_fac else None
        except Exception as exc:
            log.warning("scoring_elegibilidad_org_error", error=str(exc)[:200])

    umbrales: dict[str, float] = {}
    if mejor_facturacion is not None:
        try:
            umbrales = _repo.solvencia_economica_umbrales_por_ids(ids)
        except Exception as exc:
            log.warning("scoring_elegibilidad_solvencia_error", error=str(exc)[:200])

    admitidos: dict[str, tuple[set[str], bool]] = {}
    if "marco_ref" in df.columns:
        marco_ids = sorted({str(v) for v in df["marco_ref"].dropna().tolist() if str(v).strip()})
        if marco_ids:
            try:
                admitidos = _repo.admitidos_de_marcos(marco_ids)
            except Exception as exc:
                log.warning("scoring_elegibilidad_marcos_error", error=str(exc)[:200])

    return evaluar_elegibilidad_lote(
        df,
        nifs_org=nifs_org,
        mejor_facturacion=mejor_facturacion,
        umbrales_economicos=umbrales,
        admitidos_marcos=admitidos,
    )


def get_scoring(
    filters: ScoringFilters,
    organization_id: int | None = None,
    *,
    user_id: int | None = None,
    con_tablero: bool = True,
) -> ScoringResult:
    """Puntúa licitaciones y devuelve resultados filtrados/ordenados.

    Si ``user_id`` se pasa, carga el perfil del usuario y aplica sus pesos/keywords,
    y descarta lo que descartó en el Radar. Sin perfil, usa los settings globales.

    Con ``con_tablero=False`` (una clave de API que no lee oportunidades), las filas
    no dicen cuáles tiene la organización ni si puede concurrir, que cita su facturación.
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
    hoy_iso = pd.Timestamp.now("UTC").strftime("%Y-%m-%d")
    profile: ScoringProfile | None = None
    profile_status = "ok"
    if user_id is not None:
        profile, profile_status = _perfil_guardado(organization_id, user_id)
    para_ti = (profile or ScoringProfile()) if filters.para_ti and not filters.ids else None
    terminos_perfil: int | None = None
    # Con el perfil ilegible se queda en `null`: un 0 diría que no lo ha rellenado.
    if para_ti and profile_status == "ok":
        terminos_perfil = len(para_ti.afinidad_keywords or ()) + len(para_ti.cpvs or ())

    reglas_activas: int | None = None
    if filters.ids:
        rows = _repo.licitaciones_by_ids([str(i) for i in filters.ids])
    elif filters.de_mis_alertas and user_id is not None and organization_id is not None:
        # Sin el ámbito de la organización: una regla puede avisar de algo de
        # fuera de él, y recortarlo aquí escondería lo que ya se avisó.
        ids_alertas, reglas_activas = _ids_de_mis_alertas(user_id, organization_id, hoy_iso)
        rows = _repo.scoring_candidates(
            hoy_iso=hoy_iso,
            filters=LicitacionesFilters(tecnologia=filters.tecnologia),
            solo_ids=ids_alertas,
        )
    else:
        rows = _repo.scoring_candidates(
            hoy_iso=hoy_iso,
            filters=_ambito_como_filtros(organization_id, filters.tecnologia),
            solo_ids=filters.entre,
        )

    vacio = ScoringResult(reglas_activas=reglas_activas, terminos_perfil=terminos_perfil)
    if not rows:
        log.info("analytics_scoring_done", total=0)
        return vacio

    df = _marco_puntuable(rows)

    # Descartes: fuera del universo antes de ordenar, para que el top-N se
    # rellene con las siguientes. En modo page-aligned no aplica: ahí manda el
    # listado, y una fila que el usuario descartó sigue mereciendo su score.
    if filters.exclude_dismissed and user_id is not None and not filters.ids:
        df, descartadas = _sin_descartadas(df, user_id, organization_id)
        if df.empty:
            log.info("analytics_scoring_done", total=0, descartadas=descartadas)
            return vacio

    if filters.exclude_con_oportunidad and organization_id is not None and not filters.ids:
        df = _sin_oportunidad(df, organization_id)
        if df.empty:
            log.info("analytics_scoring_done", total=0)
            return vacio

    # Lo que la persona no quiere ver sale antes de ordenar, como los descartes.
    # Ni en modo ids (manda el listado) ni en «de mis alertas»: ahí ya se avisó.
    if not filters.ids and not filters.de_mis_alertas:
        df = sin_excluidas(df, profile)
    if para_ti:
        df = df[clasificar(df, para_ti).para_ti]
    if df.empty:
        log.info("analytics_scoring_done", total=0)
        return vacio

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
    elegibilidad_por_id = _cargar_elegibilidad(df, organization_id) if con_tablero else {}

    if filters.ids:
        # Page-aligned mode: la restricción por ids ya viene aplicada desde
        # SQL. min_score/band/limit no aplican en este modo.
        seleccion = np.arange(len(df))
        total = len(df)
    else:
        pasa = puntuaciones.score >= filters.min_score
        if filters.band:
            pasa &= np.array([banda == filters.band for banda in puntuaciones.bandas], dtype=bool)
        if filters.solo_elegibles:
            pasa &= np.array(
                [
                    elegibilidad_por_id.get(id_ext, ("desconocido", []))[0] != "no_elegible"
                    for id_ext in puntuaciones.ids
                ],
                dtype=bool,
            )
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
    scored = _oportunidades(df, puntuaciones, seleccion, elegibilidad_por_id=elegibilidad_por_id)
    if organization_id is not None and con_tablero:
        _anotar_oportunidades(scored, organization_id)

    result = ScoringResult(
        opportunities=scored,
        total_scored=total,
        signals=_build_signals_health(ctx, profile_status),
        reglas_activas=reglas_activas,
        terminos_perfil=terminos_perfil,
    )
    log.info("analytics_scoring_done", total=total, devueltas=len(scored))
    return result


@dataclass(frozen=True)
class DosPerfiles:
    """El mismo universo puntuado con el perfil guardado y con uno de prueba."""

    df: pd.DataFrame
    guardado: ScoringProfile
    actual: _Puntuaciones
    prueba: _Puntuaciones
    #: Con qué se comparó la afinidad de la prueba.
    afinidad_origen: str


def comparar_perfiles(
    perfil: ScoringProfile, *, user_id: int, organization_id: int | None = None
) -> DosPerfiles | None:
    """Puntúa dos veces el universo de la Bandeja; ``None`` si no hay nada que puntuar.

    El universo es el vivo, en el ámbito de la organización, sin lo descartado y sin lo
    que ya tiene oportunidad. Las dos pasadas comparten filas y percentiles: lo único
    que cambia entre ellas es el perfil, que es lo que se quiere medir.

    No lee ni escribe la caché del ranking ni toca ``user_profiles``.
    """
    rows = _repo.scoring_candidates(
        hoy_iso=pd.Timestamp.now("UTC").strftime("%Y-%m-%d"),
        filters=_ambito_como_filtros(organization_id, None),
    )
    if not rows:
        return None

    df, _descartadas = _sin_descartadas(_marco_puntuable(rows), user_id, organization_id)
    if organization_id is not None:
        df = _sin_oportunidad(df, organization_id)
    if df.empty:
        return None

    guardado, _estado = _perfil_guardado(organization_id, user_id)
    percentiles = load_importe_percentiles()
    ctx_actual = _build_context(
        df, profile=guardado, importe_percentiles=percentiles, organization_id=organization_id
    )
    # Compartimos señales técnicas y tasas de anulación ya leídas para ``df``
    # cuando el perfil actual las cargó; pesos y afinidad siguen separados.
    tech_compartida: dict[str, float] | _NoPrecargado | None = (
        ctx_actual.tech_signal if ctx_actual.weights.get("senal_tecnica", 0) > 0 else _NO_PRECARGADO
    )
    tasas_compartidas: dict[tuple[str, str], tuple[int, int]] | _NoPrecargado | None = (
        ctx_actual.tasas_anulacion if ctx_actual.penalizacion_anulacion > 0 else _NO_PRECARGADO
    )
    ctx_prueba = _build_context(
        df,
        profile=perfil,
        importe_percentiles=percentiles,
        organization_id=organization_id,
        margen_stats=ctx_actual.margen_stats,
        tech_signal_precargada=tech_compartida,
        tasas_anulacion_precargadas=tasas_compartidas,
    )
    return DosPerfiles(
        df=df,
        guardado=guardado or ScoringProfile(),
        actual=_puntuar(df, ctx_actual),
        prueba=_puntuar(df, ctx_prueba),
        afinidad_origen=ctx_prueba.affinity_origen,
    )


def puntuar_una(
    licitacion_id: str, perfil: ScoringProfile, *, organization_id: int | None = None
) -> tuple[pd.DataFrame, ScoredOpportunity] | None:
    """La fila de una licitación y su score con ``perfil``, esté o no en la Bandeja."""
    rows = _repo.licitaciones_by_ids([licitacion_id])
    if not rows:
        return None
    df = _marco_puntuable(rows)
    ctx = _build_context(
        df,
        profile=perfil,
        importe_percentiles=load_importe_percentiles(),
        organization_id=organization_id,
    )
    return df, _oportunidades(df, _puntuar(df, ctx), np.arange(1))[0]


def puntuar_lista(
    ids: Sequence[str], *, user_id: int, organization_id: int
) -> dict[str, tuple[int, str]]:
    """``{id_externo: (score, banda)}`` de esas licitaciones, con el perfil de quien pregunta.

    El mismo número y la misma banda que da :func:`get_scoring` en modo ``ids``, sin
    desglose ni explicación: es lo que necesita una lista entera para ordenar y repartir
    por Score. Lanza si no se pudo leer el perfil: sin sitio donde avisar por fila, un
    Score con los pesos de fábrica pasaría por el de quien pregunta.
    """
    rows = _repo.licitaciones_by_ids(list(ids))
    if not rows:
        return {}
    df = _marco_puntuable(rows)
    perfil, estado = _perfil_guardado(organization_id, user_id)
    if estado != "ok":
        raise RuntimeError("no se pudo leer el perfil de scoring")
    ctx = _build_context(
        df,
        profile=perfil,
        importe_percentiles=load_importe_percentiles(),
        organization_id=organization_id,
    )
    puntos = _puntuar(df, ctx)
    elegibilidad = _cargar_elegibilidad(df, organization_id)
    return {
        i: (int(score), banda_concurrible(banda, score, elegibilidad[i][0]))
        for i, score, banda in zip(puntos.ids, puntos.score, puntos.bandas, strict=True)
    }


MotivoFuera = Literal["cerrada", "ambito", "descartada", "con_oportunidad"]


def fuera_de_la_bandeja(
    licitacion_id: str, *, user_id: int, organization_id: int
) -> MotivoFuera | None:
    """Por qué una licitación no puede salir en la Bandeja, sea cual sea el perfil."""
    hoy_iso = pd.Timestamp.now("UTC").strftime("%Y-%m-%d")
    if not _repo.scoring_candidates(hoy_iso=hoy_iso, solo_ids=[licitacion_id]):
        return "cerrada"
    rows = _repo.scoring_candidates(
        hoy_iso=hoy_iso,
        filters=_ambito_como_filtros(organization_id, None),
        solo_ids=[licitacion_id],
    )
    if not rows:
        return "ambito"
    df = pd.DataFrame(rows)
    if _sin_oportunidad(df, organization_id).empty:
        return "con_oportunidad"
    return "descartada" if _sin_descartadas(df, user_id, organization_id)[0].empty else None
