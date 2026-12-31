"""Pesos propuestos del Radar a partir de los cierres o del triaje (S3.3)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from config.scoring_weights import (
    KNOWN_WEIGHT_KEYS,
    WEIGHTS_TOTAL,
    dimension_weights,
    penalty_weights,
    validate_scoring_weights,
)
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.organizations import alcance_resuelto
from services.pursuits_reglas import PursuitValidationError
from shared.audit_events import PURSUIT_WEIGHTS_PROPOSAL_APPLIED
from shared.dto.pursuits import PursuitWithdrawalReasonCode

_repo = PursuitRepository()
log = get_logger(__name__)

# ── Propuesta de pesos (S3.3) ───────────────────────────────────────────────
#: Cierres con desglose sellado que hacen falta para proponer nada. Veinte no
#: es un número redondo por gusto: con seis dimensiones y menos de veinte
#: cierres, la diferencia de medias entre ganadas y perdidas es ruido.
PESOS_MINIMO_CIERRES = 20

#: Mínimo por lado (ganadas y perdidas) para calcular diferencias de medias en
#: cierres: veinte perdidas y cero ganadas compararían contra una media de cero.
PESOS_MINIMO_CIERRES_POR_LADO = 5

#: Con menos cierres, la propuesta se apoya en el triaje: oportunidades
#: abiertas frente a señales descartadas, cada una con su desglose sellado
#: (``v110`` y ``v169``). Hacen falta tantas de cada lado: una media de cinco
#: descartes es una anécdota. Diez por lado son veinte decisiones, el mismo
#: total que los cierres, y el triaje las acumula en semanas, no en trimestres.
PESOS_MINIMO_TRIAJE_POR_LADO = 10

#: Causas de retirada que dicen que el Radar puntuó de más: son lo que intentan
#: medir ``afinidad``, ``margen`` y ``competencia``. Las demás hablan del equipo
#: o del órgano, y esa retirada sigue contando como una oportunidad abierta.
CAUSAS_FALLO_RADAR: tuple[PursuitWithdrawalReasonCode, ...] = (
    "no_encaja",
    "sin_rentabilidad",
    "rival_instalado",
)

#: Cuánto puede moverse una dimensión de una sola vez, en puntos de peso. El
#: ajuste es una sugerencia sobre evidencia parcial, no un reentrenamiento:
#: cinco puntos reordenan la bandeja sin volverla irreconocible.
PESOS_PASO_MAX = 5

# ── Pesos propuestos, nunca aplicados solos (S3.3) ──────────────────────────
#
# El Radar puntúa con seis dimensiones ponderadas, y hasta ahora esos pesos
# sólo podían moverse a ojo: nadie tenía delante la evidencia de qué dimensión
# separa de verdad lo que la organización gana de lo que pierde.
#
# Lo que sigue construye esa evidencia a partir de los cierres con desglose
# sellado (``v110``) —o, mientras no haya bastantes, del triaje: lo que el
# equipo abre frente a lo que descarta (``v169``)— y la deja como **propuesta**. No hay camino automático que
# la aplique: cambiar los pesos reordena la bandeja diaria del equipo, y esa es
# una decisión de quien la firma, no un efecto secundario de haber perdido tres
# licitaciones. Aplicarla es una llamada aparte que además queda en ``audit_log``.


class PesoPropuestoDimension(BaseModel):
    """Una dimensión del score, con la evidencia que sostiene su ajuste.

    ``media_ganadas``/``media_perdidas`` son la media de esa dimensión en el
    desglose sellado de las oportunidades ganadas y de las perdidas. ``delta``
    es su diferencia: positivo significa que la dimensión valía más en lo que se
    ganó, y por eso su peso sube.

    Con ``PesosPropuestos.fuente == "triaje"`` los dos lados son otros:
    ``media_ganadas`` es la de las oportunidades **abiertas** y
    ``media_perdidas`` la de las señales **descartadas**, con lo retirado por
    una de :data:`CAUSAS_FALLO_RADAR`. Los nombres se conservan para no romper el contrato; la pantalla rotula por ``fuente``.
    """

    model_config = ConfigDict(extra="forbid")

    dimension: str
    peso_actual: int = Field(ge=0, le=WEIGHTS_TOTAL)
    peso_propuesto: int = Field(ge=0, le=WEIGHTS_TOTAL)
    media_ganadas: float
    media_perdidas: float
    delta: float


class PesosPropuestos(BaseModel):
    """Propuesta de ajuste de pesos con su base declarada (ADR-014).

    ``estado`` es ``insuficiente`` mientras la organización no acumule
    ``minimo_cierres`` oportunidades cerradas **con desglose sellado**. En ese
    estado ``pesos_propuestos`` viaja en ``None`` y ``dimensiones`` vacío: una
    propuesta que no se sostiene no se enseña con una advertencia al lado, no se
    enseña.
    """

    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    estado: Literal["propuesta", "insuficiente"]
    #: Cierres con desglose que hacen falta para proponer. Viaja con el dato
    #: para que la pantalla no reinvente el umbral.
    minimo_cierres: int = Field(ge=1)
    n_ganadas: int = Field(ge=0)
    n_perdidas: int = Field(ge=0)
    #: ``n_ganadas + n_perdidas``: la base real de la propuesta.
    n_cierres: int = Field(ge=0)
    #: De dónde salen los pesos vigentes: del perfil de scoring visible en la
    #: organización, o de la configuración global cuando no hay perfil.
    origen_pesos_actuales: Literal["perfil", "global"]
    pesos_actuales: dict[str, int] = Field(default_factory=dict)
    pesos_propuestos: dict[str, int] | None = None
    dimensiones: list[PesoPropuestoDimension] = Field(default_factory=list)
    #: Sobre qué se calcula la propuesta: los cierres (ganadas frente a
    #: perdidas) cuando llegan a ``minimo_cierres``; si no, el triaje (abiertas
    #: frente a descartadas) cuando cada lado llega a
    #: ``minimo_triaje_por_lado``. En ``insuficiente`` vale ``cierres``.
    fuente: Literal["cierres", "triaje"] = "cierres"
    minimo_triaje_por_lado: int = Field(default=PESOS_MINIMO_TRIAJE_POR_LADO, ge=1)
    #: Los dos lados del triaje, con desglose sellado: lo abierto, y lo descartado
    #: en el Radar más lo retirado por una de ``CAUSAS_FALLO_RADAR``.
    n_abiertas: int = Field(default=0, ge=0)
    n_descartadas: int = Field(default=0, ge=0)
    #: Cuántas de ``n_descartadas`` son oportunidades retiradas.
    n_retiradas: int = Field(default=0, ge=0)


class PesosPropuestosAplicados(BaseModel):
    """Resultado de aplicar la propuesta: qué quedó escrito y sobre qué base."""

    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    pesos: dict[str, int]
    #: Visibilidad con la que quedó el perfil de scoring. Se conserva la que
    #: tuviera; sólo cuando no había perfil se crea ``organization``, porque la
    #: propuesta se calcula con los cierres de todo el equipo.
    visibility: Literal["private", "organization"]
    n_cierres: int = Field(ge=0)
    #: La base de la propuesta aplicada (``PesosPropuestos.fuente``).
    fuente: Literal["cierres", "triaje"] = "cierres"


def _media(desgloses: Sequence[Mapping[str, float]], dimension: str) -> float:
    """Media de una dimensión tratando su ausencia como 0.

    Ausente no es «desconocido»: el desglose omite la dimensión cuando no
    aportó nada al score (``afinidad`` sin portfolio, ``senal_tecnica`` sin
    señal técnica), y ese cero es justamente su contribución.
    """
    if not desgloses:
        return 0.0
    return sum(float(d.get(dimension, 0.0)) for d in desgloses) / len(desgloses)


def proponer_pesos(
    pesos_actuales: Mapping[str, int],
    ganadas: Sequence[Mapping[str, float]],
    perdidas: Sequence[Mapping[str, float]],
    *,
    paso_max: int = PESOS_PASO_MAX,
) -> tuple[dict[str, int], list[PesoPropuestoDimension]]:
    """Pesos propuestos y su evidencia. Pura: sin BD, sin perfil, sin reloj.

    El ajuste es una redistribución, no una subida: los deltas se centran en su
    media antes de escalarse, así que lo que una dimensión gana lo pierde otra y
    la suma sigue siendo ``WEIGHTS_TOTAL``. Sin centrar, un periodo en que todas
    las dimensiones puntuaron más alto en las ganadas subiría todos los pesos a
    la vez, que en una suma constante no significa nada.

    ``paso_max`` acota el movimiento de la dimensión más separada; el resto se
    mueve en proporción. Los pesos se recortan a ``[0, WEIGHTS_TOTAL - 1]``: el
    tope de arriba es lo que impide que ``afinidad`` llegue a 100, que
    ``validate_scoring_weights`` prohíbe porque deja el resto del score en cero.
    """
    dimensiones = sorted(k for k in pesos_actuales if k in KNOWN_WEIGHT_KEYS)
    deltas = {dim: _media(ganadas, dim) - _media(perdidas, dim) for dim in dimensiones}
    escala = max((abs(valor) for valor in deltas.values()), default=0.0)
    ajustes: dict[str, float] = dict.fromkeys(dimensiones, 0.0)
    if escala == 0.0:
        # Ninguna dimensión separa ganadas de perdidas: la propuesta honesta es
        # no mover nada.
        propuestos = {dim: int(pesos_actuales[dim]) for dim in dimensiones}
    else:
        centro = sum(deltas.values()) / len(dimensiones)
        ajustes = {dim: paso_max * (valor - centro) / escala for dim, valor in deltas.items()}
        propuestos = _reequilibrar(
            {
                dim: max(0, min(WEIGHTS_TOTAL - 1, round(int(pesos_actuales[dim]) + ajustes[dim])))
                for dim in dimensiones
            },
            ajustes,
        )

    evidencia = [
        PesoPropuestoDimension(
            dimension=dim,
            peso_actual=int(pesos_actuales[dim]),
            peso_propuesto=propuestos[dim],
            media_ganadas=round(_media(ganadas, dim), 4),
            media_perdidas=round(_media(perdidas, dim), 4),
            delta=round(deltas[dim], 4),
        )
        for dim in dimensiones
    ]
    return propuestos, evidencia


def _reequilibrar(pesos: dict[str, int], ajustes: Mapping[str, float]) -> dict[str, int]:
    """Corrige el desvío de redondeo para que la suma vuelva a ``WEIGHTS_TOTAL``.

    Reparte la diferencia de uno en uno empezando por la dimensión cuyo ajuste
    apuntaba más fuerte en esa dirección: así el punto suelto cae donde la
    evidencia lo pedía y no en la primera clave alfabética. El desempate es el
    nombre, para que la propuesta sea reproducible.
    """
    resultado = dict(pesos)
    diferencia = WEIGHTS_TOTAL - sum(resultado.values())
    if diferencia == 0 or not resultado:
        return resultado
    paso = 1 if diferencia > 0 else -1
    candidatos = sorted(resultado, key=lambda dim: (-paso * ajustes.get(dim, 0.0), dim))
    # Tope de vueltas: con todas las dimensiones en su límite la diferencia no
    # se puede repartir, y el bucle tiene que terminar igual.
    intentos = 0
    tope = (abs(diferencia) + 1) * len(candidatos)
    while diferencia != 0 and intentos < tope:
        dim = candidatos[intentos % len(candidatos)]
        siguiente = resultado[dim] + paso
        if 0 <= siguiente <= WEIGHTS_TOTAL - 1:
            resultado[dim] = siguiente
            diferencia -= paso
        intentos += 1
    return resultado


def _pesos_vigentes(
    organization_id: int, *, user_id: int
) -> tuple[dict[str, int], Literal["perfil", "global"]]:
    """Pesos con los que el Radar puntúa hoy, y de dónde salen.

    Mismo orden de precedencia que ``services/analytics/scoring.py``: el perfil
    visible en la organización manda sobre la configuración global. Si no
    coincidieran, la propuesta partiría de unos pesos que nadie está usando.
    """
    from config import settings
    from db.repositories.user_profiles import get_user_profile

    perfil = get_user_profile(organization_id, user_id=user_id)
    weights = (perfil or {}).get("weights")
    if isinstance(weights, dict) and weights:
        # Solo dimensiones: las penalizaciones (F1.4) no se reparten ni se
        # enseñan como parte del 100.
        return dimension_weights({str(k): int(v) for k, v in weights.items()}), "perfil"
    return dimension_weights(settings.SCORING_WEIGHTS), "global"


def _leer_desglose(texto: object) -> dict[str, float] | None:
    """Un desglose sellado (JSON), o ``None`` si no se puede leer.

    Un desglose ilegible no puede sostener nada: quien llama lo descarta del
    numerador Y del denominador, que es lo que evita que la base declarada
    mienta.
    """
    try:
        crudo = json.loads(str(texto))
    except (TypeError, ValueError):
        return None
    if not isinstance(crudo, dict):
        return None
    return {str(k): float(v) for k, v in crudo.items() if isinstance(v, int | float)}


def _desgloses_cerrados(
    organization_id: int,
) -> tuple[list[dict[str, float]], list[dict[str, float]]]:
    """Desgloses sellados de las oportunidades ganadas y de las perdidas."""
    ganadas: list[dict[str, float]] = []
    perdidas: list[dict[str, float]] = []
    for row in _repo.closed_scored_rows(organization_id):
        desglose = _leer_desglose(row["desglose_al_abrir"])
        if desglose is None:
            log.warning("pursuit_desglose_ilegible", pursuit_id=row.get("id"))
            continue
        (ganadas if row.get("outcome") == "won" else perdidas).append(desglose)
    return ganadas, perdidas


def _desgloses_triaje(
    organization_id: int,
) -> tuple[list[dict[str, float]], list[dict[str, float]], list[dict[str, float]]]:
    """Desgloses de lo abierto, lo descartado (``v169``) y lo retirado por fallo del Radar."""
    from db import radar_dismissals

    abiertas: list[dict[str, float]] = []
    retiradas: list[dict[str, float]] = []
    for crudo, fallo in _repo.opened_scored_breakdowns(
        organization_id, causas_retirada=CAUSAS_FALLO_RADAR
    ):
        if (d := _leer_desglose(crudo)) is not None:
            (retiradas if fallo else abiertas).append(d)
    descartadas = [
        d
        for crudo in radar_dismissals.descartes_con_desglose(
            organization_id, causas_retirada=CAUSAS_FALLO_RADAR
        )
        if (d := _leer_desglose(crudo)) is not None
    ]
    return abiertas, descartadas, retiradas


def get_weights_proposal(
    user_id: int,
    *,
    organization_id: int | None = None,
) -> PesosPropuestos:
    """Propuesta de ajuste de pesos: por los cierres o, si no bastan, por el triaje.

    Los cierres mandan cuando llegan a :data:`PESOS_MINIMO_CIERRES`: dicen qué
    se gana, que es la pregunta más dura. Mientras no llegan —en el piloto, la
    mayor parte del tiempo—, el triaje dice qué decide trabajar el equipo, que
    es lo que el orden del Radar intenta adelantar. La respuesta declara cuál
    de las dos usó (``fuente``) y los recuentos de ambas.
    """
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _):
        pesos_actuales, origen = _pesos_vigentes(resolved_id, user_id=user_id)
        ganadas, perdidas = _desgloses_cerrados(resolved_id)
        abiertas, descartes, retiradas = _desgloses_triaje(resolved_id)
        descartadas = descartes + retiradas
        n_cierres = len(ganadas) + len(perdidas)

        def _respuesta(
            estado: Literal["propuesta", "insuficiente"],
            fuente: Literal["cierres", "triaje"] = "cierres",
            propuestos: dict[str, int] | None = None,
            evidencia: list[PesoPropuestoDimension] | None = None,
        ) -> PesosPropuestos:
            return PesosPropuestos(
                organization_id=resolved_id,
                estado=estado,
                fuente=fuente,
                minimo_cierres=PESOS_MINIMO_CIERRES,
                n_ganadas=len(ganadas),
                n_perdidas=len(perdidas),
                n_cierres=n_cierres,
                minimo_triaje_por_lado=PESOS_MINIMO_TRIAJE_POR_LADO,
                n_abiertas=len(abiertas),
                n_descartadas=len(descartadas),
                n_retiradas=len(retiradas),
                origen_pesos_actuales=origen,
                pesos_actuales=pesos_actuales,
                pesos_propuestos=propuestos,
                dimensiones=evidencia or [],
            )

        if (
            n_cierres >= PESOS_MINIMO_CIERRES
            and min(len(ganadas), len(perdidas)) >= PESOS_MINIMO_CIERRES_POR_LADO
        ):
            return _respuesta(
                "propuesta", "cierres", *proponer_pesos(pesos_actuales, ganadas, perdidas)
            )
        if min(len(abiertas), len(descartadas)) >= PESOS_MINIMO_TRIAJE_POR_LADO:
            return _respuesta(
                "propuesta", "triaje", *proponer_pesos(pesos_actuales, abiertas, descartadas)
            )
        return _respuesta("insuficiente")


def apply_weights_proposal(
    user_id: int,
    *,
    organization_id: int | None = None,
) -> PesosPropuestosAplicados:
    """Escribe la propuesta vigente en el perfil de scoring. Un clic explícito.

    No acepta pesos por parámetro a propósito: si el cliente pudiera mandar los
    suyos, esto sería un ``PUT /me/profile`` con otro nombre y el registro de
    auditoría diría «aplicó la propuesta» sobre unos números que la propuesta
    nunca hizo. Recalcula, aplica lo que acaba de calcular y lo deja escrito.
    """
    from db.audit import log_event
    from db.repositories.user_profiles import get_user_profile, upsert_user_profile
    from shared.cache import invalidate_organization_scoped, invalidate_user_scoped

    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        propuesta = get_weights_proposal(user_id, organization_id=resolved_id)
        if propuesta.estado != "propuesta" or propuesta.pesos_propuestos is None:
            raise PursuitValidationError(
                "Todavía no hay propuesta que aplicar: hacen falta "
                f"{PESOS_MINIMO_CIERRES} oportunidades cerradas con desglose (hay "
                f"{propuesta.n_cierres}) o {PESOS_MINIMO_TRIAJE_POR_LADO} abiertas y "
                f"{PESOS_MINIMO_TRIAJE_POR_LADO} descartadas (hay {propuesta.n_abiertas} y "
                f"{propuesta.n_descartadas})."
            )
        pesos = propuesta.pesos_propuestos
        # La propuesta se construye para cumplir la invariante, pero quien escribe
        # el perfil es este llamador: si un cambio futuro la rompiera, el perfil
        # quedaría con pesos que el Radar no sabe usar y nadie se enteraría hasta
        # ver el corpus entero en banda Descarte.
        validate_scoring_weights(pesos)

    # Sin perfil propio la lectura devuelve el compartido de otra persona, y sus
    # keywords no se copian al que se crea aquí.
    vigente = get_user_profile(resolved_id, user_id=user_id)
    previo = vigente if vigente is not None and vigente["user_id"] == user_id else {}
    # La propuesta reparte dimensiones; las penalizaciones (F1.4) no son
    # dimensiones y no las toca. Si el perfil tenía una en esta organización
    # —p. ej. la de anulación a cero—, sigue igual tras aplicar.
    previos_pesos = previo.get("weights")
    if isinstance(previos_pesos, dict):
        pesos = {**pesos, **penalty_weights(previos_pesos)}
    visibility: Literal["private", "organization"] = (
        "private" if previo.get("visibility") == "private" else "organization"
    )
    # El upsert reemplaza el perfil entero, así que el resto de los campos se
    # reenvían tal cual: aplicar los pesos no puede borrar las keywords de
    # afinidad ni los CPV de quien lo aplica.
    upsert_user_profile(
        {
            "weights": pesos,
            "afinidad_keywords": previo.get("afinidad_keywords"),
            "cpvs": previo.get("cpvs"),
            "importe_min": previo.get("importe_min"),
            "importe_max": previo.get("importe_max"),
        },
        resolved_id,
        visibility,
        user_id=user_id,
    )
    # El ranking y la lista en plazo cacheados se calcularon con los pesos viejos.
    for funcion in ("scoring", "list_en_plazo"):
        invalidate_user_scoped("analytics", funcion, user_id)
        invalidate_organization_scoped("analytics", funcion, resolved_id)
    log_event(
        event_type=PURSUIT_WEIGHTS_PROPOSAL_APPLIED,
        # El autor va por id (ADR-030 §D): `log_event` lo escribe en texto.
        user_id=user_id,
        resource=f"organization:{resolved_id}",
        detail={
            "pesos_anteriores": propuesta.pesos_actuales,
            "pesos_aplicados": pesos,
            "n_ganadas": propuesta.n_ganadas,
            "n_perdidas": propuesta.n_perdidas,
            "fuente": propuesta.fuente,
            "n_abiertas": propuesta.n_abiertas,
            "n_descartadas": propuesta.n_descartadas,
            "n_retiradas": propuesta.n_retiradas,
        },
    )
    return PesosPropuestosAplicados(
        organization_id=resolved_id,
        pesos=pesos,
        visibility=visibility,
        n_cierres=propuesta.n_cierres,
        fuente=propuesta.fuente,
    )
