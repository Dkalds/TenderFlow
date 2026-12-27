"""Dominio de oportunidades: permisos, transiciones, métricas y agenda.

``get_agenda`` monta la agenda aquí; sus piezas (filas, bandas, orden y
contadores) viven en :mod:`services.pursuits_agenda`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Any, Literal, NamedTuple, SupportsInt, get_args

from pydantic import BaseModel, ConfigDict, Field

from config.scoring_weights import (
    KNOWN_WEIGHT_KEYS,
    WEIGHTS_TOTAL,
    dimension_weights,
    penalty_weights,
    validate_scoring_weights,
)
from db.connection import lecturas_agrupadas
from db.database import now_utc_iso
from db.repositories.adjudicaciones import (
    AdjudicacionRepository,
    LeadTimeOrgano,
    lead_time_desde_iso,
    lead_time_por_organo,
)
from db.repositories.agenda import signal_rows
from db.repositories.base import csv_values
from db.repositories.kpi_snapshots import read_lead_time_snapshot
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository, TareaRow
from db.repositories.pursuits import (
    PursuitConcurrencyError,
    PursuitRepository,
    PursuitRow,
)
from observability.logging import get_logger
from services.analytics.lead_time import estimar_adjudicacion
from services.cartera import listar_cartera
from services.ficha_pdf import BloqueFicha, FichaOportunidad, construir_pdf
from services.jobs import solicitar_despacho_de_eventos
from services.kit_presentacion import EstadoFicha, KitPresentacion, construir_kit, marcar_item
from services.novedades import NOMBRE_FASE
from services.organizations import ajustes_guardados, alcance_resuelto, require_active_member
from services.plazos_pursuits import agenda_hitos, hitos_pendientes
from services.puntuaciones_acta import puntuaciones_de_pursuit, validar_fila_acta
from services.pursuit_awards import (
    IdentidadFiscal,
    identidad_fiscal,
    sugerir_importe,
    sugerir_resultado,
    total_adjudicado,
)
from services.pursuits_agenda import (
    AGENDA_PURSUITS_MAX,
    AGENDA_REGLAS_MAX,
    AGENDA_RENOVACIONES_MESES,
    AGENDA_SENALES_MAX,
    AGENDA_SENALES_POR_REGLA,
    AGENDA_TAREAS_MAX,
    _agenda_contadores,
    _agenda_contratos,
    _agenda_kpis,
    _agenda_orden,
    _agenda_renovaciones,
    _agenda_tareas,
    _marcar,
    _ordenar_agenda,
    _parse_iso_date,
    _pursuit_item,
    _urgencia,
)
from services.watchlist_rules import (
    WatchlistRule,
    clave_predicado_regla,
    list_rules,
    predicado_de_regla,
)
from shared.audit_events import PURSUIT_WEIGHTS_PROPOSAL_APPLIED
from shared.dates import a_fecha, hora_local_de_plazo, hoy_peninsular
from shared.dates import instante_utc as _parse_iso_datetime
from shared.dto import (
    PROBABILIDADES_ETAPA_DEFAULT,
    EstadoDelPipeline,
    FilaActaRef,
    OrganizationSettings,
    PerdidaPorMotivo,
    PipelineAgendaItem,
    PipelineAgendaResponse,
    PuntuacionesActa,
    PursuitAdjudicacionDetectada,
    PursuitAdjudicatario,
    PursuitCreate,
    PursuitDetail,
    PursuitFiltroAccion,
    PursuitListResponse,
    PursuitMetrics,
    PursuitOutcome,
    PursuitOutcomeReasonCode,
    PursuitPlazo,
    PursuitStatus,
    PursuitSummary,
    PursuitUpdate,
    RadarBanda,
    RadarBandaCalidad,
    RadarQuality,
)
from shared.events import tipos_de_cambio_pursuit
from shared.tender_facts import RequiredDocumentFact

_repo = PursuitRepository()
_tareas_repo = PursuitTasksRepository()
_adj_repo = AdjudicacionRepository()
_lic_repo = LicitacionRepository()
log = get_logger(__name__)

_ESTADOS_TERMINALES = frozenset({"won", "lost", "withdrawn"})

# ── Calidad del Radar (S3.2) ────────────────────────────────────────────────
#: Denominador mínimo para publicar un porcentaje por banda. Diez es el suelo
#: por debajo del cual un win rate es anécdota: con cinco cierres, una sola
#: oportunidad mueve el número veinte puntos. El cliente no lo reinventa — la
#: respuesta lo lleva dentro (``RadarQuality.minimo_por_banda``).
RADAR_QUALITY_MINIMO = 10

#: Orden de presentación de las bandas: de más prioritaria a menos, que es
#: como el Radar las pinta.
_ORDEN_BANDAS: tuple[RadarBanda, ...] = ("Caliente", "Atractiva", "Tibia", "Descarte")

# ── Propuesta de pesos (S3.3) ───────────────────────────────────────────────
#: Cierres con desglose sellado que hacen falta para proponer nada. Veinte no
#: es un número redondo por gusto: con seis dimensiones y menos de veinte
#: cierres, la diferencia de medias entre ganadas y perdidas es ruido.
PESOS_MINIMO_CIERRES = 20

#: Con menos cierres, la propuesta se apoya en el triaje: oportunidades
#: abiertas frente a señales descartadas, cada una con su desglose sellado
#: (``v110`` y ``v169``). Hacen falta tantas de cada lado: una media de cinco
#: descartes es una anécdota. Diez por lado son veinte decisiones, el mismo
#: total que los cierres, y el triaje las acumula en semanas, no en trimestres.
PESOS_MINIMO_TRIAJE_POR_LADO = 10

#: Cuánto puede moverse una dimensión de una sola vez, en puntos de peso. El
#: ajuste es una sugerencia sobre evidencia parcial, no un reentrenamiento:
#: cinco puntos reordenan la bandeja sin volverla irreconocible.
PESOS_PASO_MAX = 5

_TRANSITIONS: dict[str, frozenset[str]] = {
    "identified": frozenset({"qualifying", "withdrawn"}),
    "qualifying": frozenset({"go_no_go", "withdrawn"}),
    "go_no_go": frozenset({"preparing", "withdrawn"}),
    "preparing": frozenset({"submitted", "withdrawn"}),
    "submitted": frozenset({"won", "lost", "withdrawn"}),
    "won": frozenset(),
    "lost": frozenset(),
    "withdrawn": frozenset(),
}
_TERMINAL_OUTCOME = {"won": "won", "lost": "lost", "withdrawn": "cancelled"}

#: Fases que preceden a la decisión. Con el GO tomado se pueden saltar: existen
#: para llegar a él, y una vez tomado no les queda nada que frenar.
_FASES_PREVIAS_AL_GO = frozenset({"identified", "qualifying"})


def _transicion_permitida(previous: str, siguiente: str, decision: str) -> bool:
    """La tabla lineal, más el atajo del GO hacia ``preparing``.

    El embudo era lineal sin excepción: de «Identificada» a «Preparando oferta»
    hacían falta tres movimientos, y un equipo pequeño no los daba —las
    oportunidades se quedaban en la primera fase hasta que el plazo pasaba—.
    El atajo no relaja ninguna otra regla: ``preparing`` sigue exigiendo GO y
    el GO sigue exigiendo motivo; solo deja de exigirse haber pulsado antes
    «cualificar» y «llevar a decisión». Lo que sigue a la decisión
    (presentar, ganar, perder) no se salta.
    """
    if siguiente in _TRANSITIONS[previous]:
        return True
    return siguiente == "preparing" and decision == "go" and previous in _FASES_PREVIAS_AL_GO


class PursuitNotFoundError(LookupError):
    """La opportunity no existe dentro del scope autorizado."""


class PursuitValidationError(ValueError):
    """Los datos contradicen una regla de negocio."""


class PursuitTransitionError(PursuitValidationError):
    """La transición solicitada no pertenece al workflow canónico."""


class PursuitConflictError(RuntimeError):
    """Conflicto de edición concurrente."""


def create_pursuit(
    user_id: int,
    body: PursuitCreate,
    *,
    idempotency_key: str | None = None,
) -> tuple[PursuitSummary, bool]:
    with alcance_resuelto(user_id, body.organization_id, write=True) as (organization_id, _):
        if not _repo.licitacion_exists(body.licitacion_id):
            raise PursuitValidationError("La licitación indicada no existe.")
        responsible_user_id = body.responsible_user_id or user_id
        require_active_member(organization_id, responsible_user_id)
        lote_numero = _resolver_lote(body.licitacion_id, body.lote_id)
        row, created = _repo.create(
            organization_id=organization_id,
            licitacion_id=body.licitacion_id,
            responsible_user_id=responsible_user_id,
            actor_user_id=user_id,
            idempotency_key=idempotency_key,
            score_al_abrir=body.score_al_abrir,
            banda_al_abrir=body.banda_al_abrir,
            lote_numero=lote_numero,
            desglose_al_abrir=_serializar_desglose(body.desglose_al_abrir),
        )
        if created:
            # `pursuit.created` (y el `pursuit.assigned` si lo hay) ya están en
            # el outbox: una pasada a demanda reparte los dos.
            solicitar_despacho_de_eventos("pursuit.created")
        return PursuitSummary.model_validate(row), created


def _resolver_lote(licitacion_id: str, lote_id: int | None) -> str | None:
    """``lote_id`` de la API → ``lote_numero`` persistible, o ``None``.

    ``None`` significa «el expediente completo», que es el caso por defecto y
    el único que existía antes de la revisión ``v110``. Se traduce a número
    porque el número es la clave de negocio del lote: el id cambia si el lote
    deja de publicarse y vuelve (``db/upsert.py::replace_lotes``), y hasta
    2026-10 cambiaba en cada re-ingesta; la comprobación de pertenencia impide
    abrir un expediente apuntando al lote de otro.
    """
    if lote_id is None:
        return None
    lote = _repo.lote_by_id(licitacion_id, lote_id)
    if lote is None:
        raise PursuitValidationError("El lote indicado no pertenece a esa licitación.")
    return str(lote["numero"])


def _serializar_desglose(desglose: dict[str, float] | None) -> str | None:
    """El desglose del score, listo para la columna TEXT de ``v110``."""
    if not desglose:
        return None
    return json.dumps(desglose, ensure_ascii=False, sort_keys=True)


def _adelantar_aviso_de_asignacion(row: PursuitRow, *, actor_user_id: int) -> None:
    """Pide al worker que reparta ya el ``pursuit.assigned`` recién escrito.

    El aviso ya no se escribe aquí: lo deja el repositorio en el outbox, en la
    misma transacción que la asignación (ADR-027), y lo reparte el despachador.
    Esto solo adelanta la entrega para que la persona asignada no espere al
    cierre de la siguiente ingesta. Asignarse a uno mismo no escribe evento,
    así que tampoco hay nada que adelantar. Nunca lanza.
    """
    responsable = row.get("responsible_user_id")
    if responsable is None or int(responsable) == actor_user_id:
        return
    solicitar_despacho_de_eventos("pursuit.assigned")


def _identidad_propia(organization_id: int | None) -> IdentidadFiscal:
    """La identidad fiscal con la que se propone el cierre (S2.1), vacía si no se sabe.

    ``organization_id`` llega opcional porque el ámbito lo resuelve quien llama
    (:func:`_detalle`, con la organización ya validada) y no la fila: sin
    organización resuelta no hay identidad contra la que cruzar, y con la vacía
    no se propone resultado.

    Nunca lanza: la propuesta es información añadida sobre una adjudicación que
    la ficha ya muestra, y quedarse sin ficha porque falló la lectura de
    ``organization_nifs`` sería un mal negocio —el mismo criterio que
    :func:`_lead_time_por_organo`—.
    """
    if organization_id is None:
        return IdentidadFiscal()
    try:
        return identidad_fiscal(organization_id)
    except Exception as exc:
        log.warning("pursuit_resultado_sugerido_error", error=str(exc)[:200])
        return IdentidadFiscal()


def _puntuaciones(row: PursuitRow, organization_id: int | None) -> PuntuacionesActa | None:
    """Las puntuaciones del acta de la mesa para la ficha, o ``None`` si no se pueden dar.

    Nunca lanza, por lo mismo que :func:`_identidad_propia`: es información
    añadida sobre una adjudicación que la ficha ya muestra, y quedarse sin ficha
    porque falló la lectura del acta sería un mal negocio. Sin organización
    resuelta no hay fila propia que proponer ni confirmación que leer.
    """
    if organization_id is None:
        return None
    try:
        return puntuaciones_de_pursuit(
            licitacion_id=str(row["licitacion_id"]),
            organization_id=organization_id,
            pursuit_id=int(row["id"]),
            lote_pursuit=row.get("lote_numero"),
        )
    except Exception as exc:
        log.warning("pursuit_puntuaciones_acta_error", error=str(exc)[:200])
        return None


def _adjudicacion_detectada(
    row: PursuitRow, *, organization_id: int | None = None
) -> PursuitAdjudicacionDetectada | None:
    """Lo que la ingesta ya sabe del resultado de la oportunidad, o ``None``.

    Con lote, solo cuentan las adjudicaciones de ese lote, con la misma regla
    que la agenda y el aviso (``_ADJUDICACION_DEL_PURSUIT_SQL``): la de otro
    lote, o la que no dice de cuál es, no propone el cierre de este.

    Se calcula en lectura y no se persiste: la adjudicación vive en su tabla y
    puede corregirse con la siguiente pasada; copiarla al pursuit congelaría un
    dato que no es suyo. Las filas se agregan lo justo para la ficha —importe
    total y máximo de ofertas— sin resolver a empresa canónica.

    Desde S2.1 la ficha además llega con el resultado **propuesto**
    (``resultado_sugerido``) y el importe que registrar si se ganó
    (``importe_sugerido``), cruzando los NIFs declarados por la organización
    con los de los adjudicatarios publicados. Propone y no cierra: lo que se
    persiste sigue siendo lo que confirma una persona.
    """
    licitacion_id = str(row["licitacion_id"])
    lote = row.get("lote_numero")
    filas = [
        f
        for f in _adj_repo.list_for_licitacion(licitacion_id)
        if lote is None or f.get("lote_numero") == lote
    ]
    if not filas:
        return None
    licitacion = _lic_repo.get_by_id(licitacion_id) or {}
    ofertas = [int(v) for f in filas if (v := f.get("n_ofertas_recibidas"))]
    adjudicatarios = [
        PursuitAdjudicatario(
            nombre=str(f.get("nombre") or "Adjudicatario sin nombre publicado"),
            nif=f.get("nif"),
            importe_adjudicado=f.get("importe_adjudicado"),
            fecha_adjudicacion=(
                str(f["fecha_adjudicacion"])[:10] if f.get("fecha_adjudicacion") else None
            ),
            n_ofertas_recibidas=f.get("n_ofertas_recibidas"),
            lote_id=f.get("lote_id"),
        )
        for f in filas
    ]
    hoy = hoy_peninsular()
    fechas = [
        fecha
        for f in filas
        if (fecha := a_fecha(f.get("fecha_adjudicacion"))) is not None and fecha <= hoy
    ]
    identidad = _identidad_propia(organization_id)
    return PursuitAdjudicacionDetectada(
        estado_licitacion=licitacion.get("estado"),
        fecha_adjudicacion=max(fechas, default=None),
        adjudicatarios=adjudicatarios,
        importe_total=total_adjudicado(adjudicatarios),
        importe_sugerido=sugerir_importe(adjudicatarios, identidad),
        n_ofertas=max(ofertas) if ofertas else None,
        resultado_sugerido=sugerir_resultado(adjudicatarios, identidad),
        cierre_pendiente=str(row.get("status")) not in _ESTADOS_TERMINALES,
        puntuaciones=_puntuaciones(row, organization_id),
    )


def _detalle(row: PursuitRow, organization_id: int, pursuit_id: int) -> PursuitDetail:
    detalle = PursuitDetail.model_validate(
        {
            **row,
            "events": _repo.list_events(organization_id, pursuit_id),
            "adjudicacion": _adjudicacion_detectada(row, organization_id=organization_id),
        }
    )
    # La fecha prevista (F4.4) también en el detalle: la fila del repositorio no
    # trae la columna, así que sin esto `expected_award` era siempre `None` y la
    # ficha PDF afirmaba «el órgano no tiene adjudicaciones suficientes» junto a
    # una tarjeta del listado que sí enseñaba la fecha, sobre el mismo
    # expediente. Una consulta para un órgano: es una vista de detalle.
    organo = row.get("tender_organo")
    if organo:
        stats = _lead_time_por_organo([str(organo)])
        detalle.expected_award = estimar_adjudicacion(
            row.get("tender_deadline"), stats.get(str(organo))
        )
    return detalle


def _lead_time_por_organo(organos: list[str]) -> dict[str, LeadTimeOrgano]:
    """Percentiles de lead-time de esos órganos, o ``{}`` si la consulta falla.

    Salen del precálculo de la última ingesta; en vivo solo si no lo hay.

    Un fallo aquí **no** tumba a quien llama: la fecha prevista es información
    añadida, y quedarse sin tablero de pipeline —o sin ficha— porque una
    consulta de percentiles falló sería un mal negocio. Sin ella se enseña «sin
    estimación», que es exactamente lo que enseña también un órgano sin
    histórico suficiente.
    """
    if not organos:
        return {}
    try:
        precalculados = read_lead_time_snapshot(organos)
        if precalculados is not None:
            return precalculados
        return lead_time_por_organo(organos, desde_iso=lead_time_desde_iso())
    except Exception as exc:
        log.warning("pursuit_lead_time_error", error=str(exc)[:200])
        return {}


def _con_fecha_prevista(rows: Sequence[PursuitRow]) -> list[PursuitSummary]:
    """Añade `expected_award` (F4.4) a las filas ya leídas.

    Una sola consulta para toda la página, no una por oportunidad: el tablero
    pinta cincuenta tarjetas y el lead-time es por órgano, no por expediente,
    así que los órganos repetidos —lo normal en una cartera— se resuelven una
    vez.

    El fallback ante un fallo de la consulta lo pone
    :func:`_lead_time_por_organo`, que comparte con el detalle.
    """
    stats = _lead_time_por_organo(
        sorted({str(r["tender_organo"]) for r in rows if r.get("tender_organo")})
    )

    items: list[PursuitSummary] = []
    for row in rows:
        resumen = PursuitSummary.model_validate(row)
        organo = row.get("tender_organo")
        if organo:
            resumen.expected_award = estimar_adjudicacion(
                row.get("tender_deadline"), stats.get(str(organo))
            )
        items.append(resumen)
    return items


#: Estados en los que el plazo de presentación ya no pide nada: la oferta está
#: entregada o la oportunidad cerrada. Es la exclusión de la carga del equipo en
#: Dirección (`services/carga_equipo.py`), para que «plazo vencido» cuente lo
#: mismo en el tablero y en el cuadro de quien dirige.
ESTADOS_SIN_PLAZO_PENDIENTE: tuple[PursuitStatus, ...] = ("submitted", "won", "lost", "withdrawn")


def ventana_de_plazo(plazo: PursuitPlazo | None, *, hoy: date) -> tuple[str | None, str | None]:
    """``(desde, hasta)`` del filtro de plazo: desde inclusive, hasta exclusivo.

    ``vencido`` es «el día ya pasó» (``fecha_limite < hoy``): el plazo que cierra
    hoy a las 14:00 sigue siendo de hoy toda la jornada, igual que lo cuenta
    Dirección. ``7d``, ``14d`` y ``30d`` van de hoy al día N inclusive, y por eso el techo
    exclusivo es N+1. El día es el peninsular, que es en el que se publica un
    plazo (`shared.dates.hoy_peninsular`).
    """
    if plazo is None:
        return None, None
    if plazo == "vencido":
        return None, hoy.isoformat()
    dias = int(plazo.removesuffix("d"))
    return hoy.isoformat(), (hoy + timedelta(days=dias + 1)).isoformat()


def list_pursuits(
    user_id: int,
    *,
    organization_id: int | None = None,
    status: PursuitStatus | None = None,
    responsible_user_id: int | None = None,
    q: str | None = None,
    etiqueta_id: int | None = None,
    plazo: PursuitPlazo | None = None,
    accion: PursuitFiltroAccion | None = None,
    sin_responsable: bool = False,
    licitacion_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> PursuitListResponse:
    hoy = hoy_peninsular()
    desde, hasta = ventana_de_plazo(plazo, hoy=hoy)
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        rows, total = _repo.list_scoped(
            resolved_id,
            status=status,
            responsible_user_id=responsible_user_id,
            licitacion_id=licitacion_id,
            q=q,
            etiqueta_id=etiqueta_id,
            plazo_desde=desde,
            plazo_hasta=hasta,
            excluir_estados=ESTADOS_SIN_PLAZO_PENDIENTE if plazo or accion else (),
            sin_responsable=sin_responsable,
            sin_proxima_accion=accion == "sin_accion",
            accion_vencida_antes_de=hoy.isoformat() if accion == "vencida" else None,
            limit=limit,
            offset=offset,
        )
        return PursuitListResponse(
            organization_id=resolved_id,
            items=_con_fecha_prevista(rows),
            total=total,
            limit=limit,
            offset=offset,
        )


def get_pursuit(
    user_id: int,
    pursuit_id: int,
    *,
    organization_id: int | None = None,
) -> PursuitDetail:
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        row = _repo.get(resolved_id, pursuit_id)
        if row is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return _detalle(row, resolved_id, pursuit_id)


def update_pursuit(
    user_id: int,
    pursuit_id: int,
    body: PursuitUpdate,
    *,
    organization_id: int | None = None,
    idempotency_key: str | None = None,
) -> PursuitDetail:
    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        current = _repo.get(resolved_id, pursuit_id)
        if current is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")

        requested = body.model_dump(exclude_unset=True)
        expected_version = int(requested.pop("expected_version", current["version"]))
        # La fila del acta no es una columna de la oportunidad: va al ledger.
        requested.pop("fila_acta", None)
        fila_acta = body.fila_acta
        if fila_acta is not None and not validar_fila_acta(
            str(current["licitacion_id"]), fila_acta
        ):
            raise PursuitValidationError("Esa fila no está en el acta leída de este expediente.")
        # El sello automático no es un cambio de nadie y no se anota; una fecha
        # corregida a mano mueve un resultado de periodo, y sí.
        sellos = {"decision_at"} | {
            columna for campo, columna in _FECHAS_REALES.items() if requested.get(campo) is None
        }
        changes = _normalize_and_validate_update(current, requested, resolved_id)
        if fila_acta is not None and not changes:
            # Solo se confirmó la fila: nada que actualizar, así que la versión no sube.
            _anotar_fila_acta(resolved_id, pursuit_id, user_id, fila_acta, idempotency_key)
            return _detalle(current, resolved_id, pursuit_id)
        event_payload = {
            "changes": {
                field: {"from": current.get(field), "to": value}
                for field, value in changes.items()
                if field not in sellos
            },
            "from_version": expected_version,
            "to_version": expected_version + (1 if changes else 0),
        }
        try:
            updated = _repo.update(
                organization_id=resolved_id,
                pursuit_id=pursuit_id,
                actor_user_id=user_id,
                changes=changes,
                expected_version=expected_version,
                event_payload=event_payload,
                idempotency_key=idempotency_key,
            )
        except PursuitConcurrencyError as exc:
            raise PursuitConflictError(str(exc)) from exc
        if updated is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        if fila_acta is not None:
            _anotar_fila_acta(resolved_id, pursuit_id, user_id, fila_acta, idempotency_key)
        if tipos_de_cambio_pursuit(current, changes):
            # Una pasada reparte también el `pursuit.assigned` del mismo cambio.
            solicitar_despacho_de_eventos("pursuit.state_changed")
        elif changes.get("responsible_user_id") is not None:
            _adelantar_aviso_de_asignacion(updated, actor_user_id=user_id)
        if changes.get("status") == "preparing":
            _instanciar_plantilla_tareas(updated, resolved_id, pursuit_id, user_id)
        if updated.get("status") == "won" and (
            "status" in changes or "awarded_amount_eur" in changes
        ):
            _registrar_en_cartera(resolved_id, pursuit_id)
        return _detalle(updated, resolved_id, pursuit_id)


def _anotar_fila_acta(
    organization_id: int,
    pursuit_id: int,
    user_id: int,
    fila_acta: FilaActaRef,
    idempotency_key: str | None,
) -> None:
    """Deja en el ledger la fila del acta que la persona confirma como suya.

    Una confirmación posterior del mismo lote la sustituye al leer
    (:func:`services.puntuaciones_acta.puntuaciones_de_pursuit`). La clave de
    idempotencia lleva sufijo propio porque el mismo PATCH puede anotar también
    ``pursuit.updated`` con la clave tal cual, y el índice único es por
    ``(pursuit_id, idempotency_key)``: repetir la petición no anota otra fila.
    """
    _repo.append_fila_acta_event(
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        actor_user_id=user_id,
        payload=fila_acta.model_dump(),
        idempotency_key=f"{idempotency_key}:fila_acta" if idempotency_key else None,
    )


def _registrar_en_cartera(organization_id: int, pursuit_id: int) -> None:
    """F4.3 — la oportunidad ganada pasa a la cartera de contratos.

    También al corregir el importe de una ya ganada: la cartera lo enseña.
    Fail-open, por lo mismo que la plantilla de tareas: el cierre ya está
    guardado, y la resincronización diaria (`cartera_avisos`) recoge la fila
    si esta escritura falla.
    """
    from services.cartera import registrar_ganada

    try:
        registrar_ganada(organization_id, pursuit_id)
    except Exception as exc:
        log.warning(
            "cartera_registro_error",
            pursuit_id=pursuit_id,
            organization_id=organization_id,
            error=str(exc)[:200],
        )


def _instanciar_plantilla_tareas(
    pursuit: PursuitRow, organization_id: int, pursuit_id: int, actor_user_id: int
) -> None:
    """F4.6 — crea las tareas de la plantilla al entrar en ``preparing``.

    Fail-open: la transición ya está guardada, y devolver un 500 por no poder
    crear las tareas diría que la oportunidad no avanzó cuando sí lo hizo.
    """
    from services.plantilla_tareas import instanciar_en_pursuit

    try:
        instanciar_en_pursuit(
            organization_id=organization_id,
            pursuit_id=pursuit_id,
            actor_user_id=actor_user_id,
            fecha_limite=pursuit.get("tender_deadline"),
        )
    except Exception as exc:
        log.warning(
            "plantilla_tareas_error",
            pursuit_id=pursuit_id,
            organization_id=organization_id,
            error=str(exc)[:200],
        )


#: Los motivos de D37, como tupla, para el mensaje de error de la ruta.
#: Se derivan del `Literal` del contrato en vez de reescribirse: una lista
#: paralela sería lo primero en quedarse vieja el día que D37 se revise.
MOTIVOS_PERDIDA: tuple[str, ...] = get_args(PursuitOutcomeReasonCode)

#: Pérdidas mínimas para publicar el reparto por motivo.
#:
#: Cinco es el mismo umbral que el plan pide para el corte de la UI, y vive
#: aquí —no en la pantalla— porque el juicio es el mismo en el cuadro de mando,
#: en el informe semanal y en el PDF. Un «60 % por precio» sobre tres casos es
#: ruido con aspecto de conclusión.
MINIMO_PERDIDAS_POR_MOTIVO = 5

#: Etiqueta de los cierres anteriores a F3.1. No es un motivo de D37: es la
#: ausencia de uno, y se cuenta aparte para que no se reparta entre los demás
#: y los infle.
SIN_CODIFICAR = "sin_codificar"


def sin_adjudicatario(row: Mapping[str, object]) -> bool:
    """Cerrada en ``lost`` porque el órgano declaró desierto o anuló el contrato.

    No es una derrota: no la ganó nadie. Contarla como pérdida baja la tasa de
    éxito, el ciclo y la precisión del Radar por algo que decidió el órgano.
    """
    return row.get("outcome") == "lost" and row.get("outcome_reason_code") == "desierto_o_anulado"


def es_perdida(row: Mapping[str, object]) -> bool:
    """Perdida frente a otro licitador (sin las desiertas o anuladas)."""
    return row.get("outcome") == "lost" and not sin_adjudicatario(row)


def _perdidas_por_motivo(
    rows: Sequence[Mapping[str, object]], *, outcome: PursuitOutcome = "lost"
) -> list[PerdidaPorMotivo]:
    """Reparto por motivo de las pérdidas (o de las retiradas, ``cancelled``).

    Por debajo de `MINIMO_PERDIDAS_POR_MOTIVO` devuelve **vacío**, no los
    conteos crudos: si los devolviera, cada consumidor tendría que acordarse
    de aplicar el mínimo y el primero que se olvidara publicaría un porcentaje
    sobre dos casos. Las desiertas o anuladas no son pérdidas y no entran.
    """
    perdidas = [
        row
        for row in rows
        if (es_perdida(row) if outcome == "lost" else row.get("outcome") == outcome)
    ]
    if len(perdidas) < MINIMO_PERDIDAS_POR_MOTIVO:
        return []
    conteo: dict[str, int] = {}
    for row in perdidas:
        motivo = str(row.get("outcome_reason_code") or "").strip() or SIN_CODIFICAR
        conteo[motivo] = conteo.get(motivo, 0) + 1
    total = len(perdidas)
    return [
        PerdidaPorMotivo(motivo=motivo, n=n, pct=n / total)
        # Por frecuencia y, a igualdad, por nombre: dos consultas idénticas no
        # pueden devolver el reparto en distinto orden.
        for motivo, n in sorted(conteo.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


#: Estados en los que el plazo de presentación todavía cuenta (CU-28).
_ESTADOS_CON_PLAZO = frozenset({"identified", "qualifying", "go_no_go", "preparing"})


def _por_estado(rows: Sequence[Mapping[str, Any]], hoy: date) -> list[EstadoDelPipeline]:
    """Reparto por estado actual, con su importe y el plazo por delante más cercano.

    Va un elemento por cada valor de ``PursuitStatus``, también con cero: la
    pantalla pinta las fases que existen, no las que hoy tienen algo. Un estado
    que no está en el vocabulario no se cuenta en ninguno. El plazo solo se
    busca antes de presentar: una presentada o cerrada no tiene que cerrar nada.
    """
    conteo: dict[str, int] = {}
    cierre: dict[str, date] = {}
    importe: dict[str, float] = {}
    sin_importe: dict[str, int] = {}
    for row in rows:
        estado = str(row.get("status") or "")
        conteo[estado] = conteo.get(estado, 0) + 1
        valor = row.get("tender_importe")
        if valor is None:
            sin_importe[estado] = sin_importe.get(estado, 0) + 1
        else:
            importe[estado] = importe.get(estado, 0.0) + float(valor)
        plazo = a_fecha(row.get("tender_deadline"))
        if estado not in _ESTADOS_CON_PLAZO or plazo is None or plazo < hoy:
            continue
        if estado not in cierre or plazo < cierre[estado]:
            cierre[estado] = plazo
    return [
        EstadoDelPipeline(
            estado=estado,
            n=conteo.get(estado, 0),
            proximo_cierre=cierre.get(estado),
            importe_eur=round(importe.get(estado, 0.0), 2),
            sin_importe=sin_importe.get(estado, 0),
        )
        for estado in get_args(PursuitStatus)
    ]


def _trimestre(iso: object) -> str | None:
    """``2026-Q4`` a partir de una fecha ISO; ``None`` si no se entiende."""
    fecha = a_fecha(iso)
    return f"{fecha.year}-Q{(fecha.month - 1) // 3 + 1}" if fecha is not None else None


class PipelinePonderado(NamedTuple):
    """El pipeline abierto en euros, con lo que entró y lo que se quedó fuera."""

    valor: float
    #: Reparto por trimestre de adjudicación prevista.
    prevision: dict[str, float]
    #: Abiertas que cuentan, y de ellas cuántas con el precio ofertado propio.
    con_importe: int
    con_oferta: int
    #: Fuera de la cifra: sin importe publicado ni oferta, y sin presentar con
    #: el plazo ya pasado.
    sin_importe: int
    plazo_vencido: int
    #: Probabilidad aplicada a cada etapa presente.
    probabilidades: dict[str, int]


def _valor_ponderado(
    rows: Sequence[Mapping[str, Any]],
    ajustes: OrganizationSettings,
    hoy: date | None = None,
) -> PipelinePonderado:
    """El valor ponderado del pipeline abierto y su previsión por trimestre.

    El importe es el **precio ofertado** cuando la oportunidad lo tiene y, si
    no, el de licitación: es lo que se facturaría, y con una oferta un 20 % a
    la baja el presupuesto infla la previsión en ese 20 %.

    Una oportunidad **sin presentar con el plazo ya pasado** no puede ganarse:
    no suma, se cuenta aparte (``plazo_vencido``) para que alguien la retire o
    registre que se presentó.

    Sólo cuenta oportunidades **abiertas**: una ganada ya está contada en
    `awarded_amount_eur` y sumarla aquí la contaría dos veces; una perdida no
    es pipeline. Las probabilidades salen de la configuración de la
    organización, con los defaults de D34 detrás, y viajan con el resultado
    porque son supuestos: sin ellos, la cifra no es reproducible (ADR-014).

    Un expediente sin importe publicado **no** se cuenta como cero, se cuenta
    aparte. Tratarlo como cero baja el pipeline en silencio y hace que la
    cifra dependa de la cobertura del corpus sin que nadie lo vea.

    El trimestre lo fija la **fecha prevista de adjudicación** (F4.4) y sólo
    cae a la fecha límite cuando el órgano no tiene histórico suficiente, que
    es lo que el contrato dice desde el principio. Repartir por la fecha límite
    adelantaba la previsión entera uno o dos trimestres: entre presentar y
    adjudicar hay una mediana de dos o tres meses, así que una oferta que cierra
    el 20 de diciembre se cobraba en Q4 cuando el ingreso llega en Q1.
    """
    corte = hoy or hoy_peninsular()
    valor = 0.0
    prevision: dict[str, float] = {}
    con_importe = con_oferta = sin_importe = plazo_vencido = 0
    usadas: dict[str, int] = {}

    # Una consulta de percentiles para todos los órganos de la página, no una
    # por oportunidad: el lead-time es por órgano y una cartera repite órganos.
    stats = _lead_time_por_organo(
        sorted({str(r["tender_organo"]) for r in rows if r.get("tender_organo")})
    )

    for row in rows:
        etapa = str(row.get("status") or "")
        # Por la etapa y no por un 0 %: una probabilidad de cero es un supuesto
        # válido, y la oportunidad sigue abierta y se cuenta.
        if etapa not in PROBABILIDADES_ETAPA_DEFAULT:
            continue  # etapa terminal o desconocida: fuera del pipeline
        probabilidad = ajustes.probabilidad_de(etapa)
        plazo = a_fecha(row.get("tender_deadline"))
        if etapa in _ESTADOS_CON_PLAZO and plazo is not None and plazo < corte:
            plazo_vencido += 1
            continue
        usadas[etapa] = probabilidad
        ofertado = row.get("offer_price_eur")
        importe = ofertado if ofertado is not None else row.get("tender_importe")
        if importe is None:
            sin_importe += 1
            continue
        con_importe += 1
        con_oferta += ofertado is not None
        aporte = float(importe) * probabilidad / 100
        valor += aporte
        prevista = estimar_adjudicacion(
            row.get("tender_deadline"), stats.get(str(row.get("tender_organo") or ""))
        )
        trimestre = _trimestre(prevista.fecha if prevista else row.get("tender_deadline"))
        if trimestre is not None:
            prevision[trimestre] = round(prevision.get(trimestre, 0.0) + aporte, 2)

    return PipelinePonderado(
        valor=round(valor, 2),
        prevision=dict(sorted(prevision.items())),
        con_importe=con_importe,
        con_oferta=con_oferta,
        sin_importe=sin_importe,
        plazo_vencido=plazo_vencido,
        probabilidades=usadas,
    )


def get_metrics(
    user_id: int,
    *,
    organization_id: int | None = None,
    period_from: datetime | None = None,
    period_to: datetime | None = None,
) -> PursuitMetrics:
    if period_from and period_to and period_to <= period_from:
        raise PursuitValidationError("period_to debe ser posterior a period_from.")
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        rows = _repo.metric_rows(
            resolved_id,
            period_from=_as_utc_iso(period_from),
            period_to=_as_utc_iso(period_to),
        )
        won = sum(1 for row in rows if row["outcome"] == "won")
        lost = sum(1 for row in rows if row["outcome"] == "lost")
        desiertas = sum(1 for row in rows if sin_adjudicatario(row))
        resolved = won + lost - desiertas
        hoy = hoy_peninsular()
        decision_hours = [
            hours
            for row in rows
            if (hours := _elapsed_hours(row.get("identified_at"), row.get("decision_at")))
            is not None
        ]
        # Ajustes de la organización para el valor ponderado (F4.1). Una lectura
        # que falle deja los defaults de D34: la cifra sigue siendo correcta y
        # declarada, sólo que sin la personalización.
        try:
            # `ajustes_guardados` y no `model_validate` sobre el blob: la marca
            # `alerta_por_defecto` que se guarda ahí no es un campo del modelo
            # (`extra="forbid"`) y tiraba las probabilidades propias.
            ajustes = ajustes_guardados(
                OrganizationRepository().get_settings(resolved_id), resolved_id
            )
        except Exception as exc:
            log.warning("pursuit_metrics_settings_error", error=str(exc)[:200])
            ajustes = OrganizationSettings()
        pipeline = _valor_ponderado(rows, ajustes, hoy)

        return PursuitMetrics(
            organization_id=resolved_id,
            period_from=period_from,
            period_to=period_to,
            pursuits_identified=len(rows),
            pursuits_submitted=sum(1 for row in rows if row.get("submitted_at") is not None),
            pursuits_won=won,
            pursuits_lost=lost,
            pursuits_desiertas=desiertas,
            win_rate=(won / resolved) if resolved else None,
            awarded_amount_eur=sum(
                float(row["awarded_amount_eur"] or 0) for row in rows if row["outcome"] == "won"
            ),
            median_decision_time_hours=median(decision_hours) if decision_hours else None,
            radar_quality=calcular_radar_quality(
                rows,
                period_from=period_from,
                period_to=period_to,
            ),
            perdidas_por_motivo=_perdidas_por_motivo(rows),
            perdidas_n_minimo=MINIMO_PERDIDAS_POR_MOTIVO,
            retiradas_por_motivo=_perdidas_por_motivo(rows, outcome="cancelled"),
            pipeline_value_eur=pipeline.valor,
            probabilidades_etapa_usadas=pipeline.probabilidades,
            prevision_trimestral=pipeline.prevision,
            pipeline_sin_importe=pipeline.sin_importe,
            pipeline_plazo_vencido=pipeline.plazo_vencido,
            oportunidades_por_estado=_por_estado(rows, hoy),
        )


# ── Calidad del Radar: el bucle que v93 dejó abierto ────────────────────────


def calcular_radar_quality(
    rows: Sequence[Mapping[str, Any]],
    *,
    period_from: datetime | None = None,
    period_to: datetime | None = None,
    minimo: int = RADAR_QUALITY_MINIMO,
) -> RadarQuality | None:
    """Precisión y tasa de cierre por banda de entrada del Radar.

    Función pura sobre las filas que ya trae ``metric_rows``: no abre otra
    consulta a propósito, para que la calidad del Radar y el embudo de la misma
    respuesta no puedan hablar de universos distintos.

    Devuelve ``None`` cuando ninguna fila lleva banda sellada: es el estado
    normal para las oportunidades anteriores a la revisión ``v93``, y publicar
    un objeto con todo a cero diría «el Radar acierta el 0 %» cuando lo cierto
    es que no se midió.
    """
    con_banda = [row for row in rows if row.get("banda_al_abrir") in _ORDEN_BANDAS]
    if not con_banda:
        return None

    bandas: list[RadarBandaCalidad] = []
    for banda in _ORDEN_BANDAS:
        propias = [row for row in con_banda if row.get("banda_al_abrir") == banda]
        if not propias:
            # Una banda sin ninguna oportunidad no se inventa con ceros: no hay
            # nada que decir de ella (ADR-014).
            continue
        ganadas = sum(1 for row in propias if row.get("outcome") == "won")
        perdidas = sum(1 for row in propias if es_perdida(row))
        resueltas = ganadas + perdidas
        # "Cerrada" incluye la retirada: dejó de consumir trabajo del equipo.
        # No entra en la precisión —una retirada no dice quién habría ganado—
        # pero sí en la tasa de cierre, que mide cuánto de lo priorizado acabó.
        cerradas = sum(1 for row in propias if row.get("outcome") in ("won", "lost", "cancelled"))
        abiertas = len(propias)
        bandas.append(
            RadarBandaCalidad(
                banda=banda,
                abiertas=abiertas,
                cerradas=cerradas,
                ganadas=ganadas,
                perdidas=perdidas,
                resueltas=resueltas,
                precision=(ganadas / resueltas) if resueltas >= minimo else None,
                tasa_cierre=(cerradas / abiertas) if abiertas >= minimo else None,
                suficiente=resueltas >= minimo,
            )
        )

    observadas = [
        momento
        for row in con_banda
        if (momento := _parse_iso_datetime(row.get("identified_at"))) is not None
    ]
    pedido = period_from is not None or period_to is not None
    return RadarQuality(
        minimo_por_banda=minimo,
        ventana_desde=period_from or (min(observadas) if observadas else None),
        ventana_hasta=period_to or (max(observadas) if observadas else None),
        # Con periodo pedido a medias (solo ``from`` o solo ``to``) el otro
        # extremo se completa con lo observado, pero el origen sigue siendo el
        # periodo: es lo que acota la ventana de la que habla la métrica.
        ventana_origen="periodo_solicitado" if pedido else "historico_observado",
        bandas=bandas,
        pursuits_con_banda=len(con_banda),
        pursuits_total=len(rows),
        cobertura_pct=(100.0 * len(con_banda) / len(rows)) if rows else None,
    )


def get_agenda(
    user_id: int,
    *,
    organization_id: int | None = None,
    solo_mios: bool = False,
    tecnologia: str | None = None,
    ccaa: str | None = None,
    incluir_mercado: bool = False,
) -> PipelineAgendaResponse:
    """Agenda de compromisos de la organización: pursuits, tareas, contratos y señales.

    Cada ``kind`` es un compromiso con **su** fecha, y ``due_kind`` dice cuál:

    - ``pursuit``: el plazo externo de presentación (``tender_deadline``) y
      nada más. Antes ``due_date`` era el mínimo entre ese plazo y
      ``next_action_due``, y quien miraba la fila no sabía si lo que vencía
      era la licitación o su propia acción; ahora la acción tiene su fila.
    - ``hito``: cada plazo que el pliego fija además del de presentación
      (``hito_pliego``): fin de consultas, visita, garantía definitiva… Su
      fecha es la escrita o la calculada, y ``hito.origen_fecha`` dice cuál;
      sin ninguna, la fila va junto a su oportunidad con el texto del pliego.
    - ``tarea``: cada tarea abierta de un pursuit abierto, con su vencimiento
      (``accion``). Un pursuit con ``next_action`` manual y sin tareas emite
      también una, con ``tarea_id`` NULL: es la próxima acción que se edita
      con ``PATCH /pursuits/{id}``.
    - ``contrato``: cada contrato de la cartera propia. Su fecha es el inicio
      de la ventana de relicitación mientras no haya renovación preparada
      (``relicitacion``: es cuándo hay que moverse) y el fin efectivo si ya la
      hay o no hay ventana (``fin_contrato``).
    - ``senal``: matches sin triar de las reglas activas del usuario, con el
      plazo de la licitación. Reutilizan el triaje del Radar: seguir = crear
      pursuit, descartar = ``radar_dismissals``.
    - ``renovacion``: contratos **del mercado** que vencen en el horizonte.
      No son un compromiso de la organización —son oportunidad ajena, y los
      propios ya entran como ``contrato``— y por eso dejaron de fusionarse
      por defecto: solo con ``incluir_mercado``.

    La fusión, el orden y las bandas se calculan aquí; el frontend solo agrupa
    por la banda que ya viene puesta (ADR-014). Cada fila lleva además los
    contadores de la franja en los que cuenta (``cuenta_en``), para que filtrar
    por uno enseñe exactamente las filas que suma. ``tecnologia`` y
    ``ccaa`` admiten varios valores separados por comas (OR dentro de cada
    dimensión). ``solo_mios`` acota pursuits y tareas por el responsable del
    pursuit; los contratos son de la organización y no se filtran por persona.
    """
    tecnologias = csv_values(tecnologia)
    ccaas = csv_values(ccaa)
    responsable = user_id if solo_mios else None
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _):
        # Peninsular y no UTC: «faltan N días» se lee contra el calendario de
        # quien mira, y hasta las 02:00 de verano el día UTC es todavía ayer.
        hoy = hoy_peninsular()

        # Las señales no entran en este grupo: abren el suyo si hay varias reglas,
        # y con una sola que lleve banda no se retiene la conexión al puntuar.
        with lecturas_agrupadas():
            pursuit_rows, pursuits_truncados = _repo.agenda_rows(
                resolved_id,
                responsible_user_id=responsable,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_PURSUITS_MAX,
            )
            tarea_rows, tareas_truncadas = _tareas_repo.agenda_rows(
                resolved_id,
                responsible_user_id=responsable,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_TAREAS_MAX,
            )
            hitos = list(
                hitos_pendientes(
                    hoy,
                    organization_id=resolved_id,
                    responsible_user_id=responsable,
                    tecnologias=tecnologias,
                    ccaas=ccaas,
                )
            )
            cartera = listar_cartera(resolved_id)
            reglas = [regla for regla in list_rules(user_id, resolved_id) if regla.active]

        items = [_pursuit_item(row, hoy) for row in pursuit_rows]
        items.extend(agenda_hitos(hitos, hoy))
        items.extend(_agenda_tareas(pursuit_rows, tarea_rows, hoy))
        items.extend(_agenda_contratos(cartera, hoy, tecnologias=tecnologias, ccaas=ccaas))
        senal_items, senales_truncadas = _agenda_senales(
            reglas,
            user_id,
            resolved_id,
            hoy,
            tecnologias=tecnologias,
            ccaas=ccaas,
        )
        items.extend(senal_items)
        if incluir_mercado:
            items.extend(
                _agenda_renovaciones(
                    _repo.licitacion_ids(resolved_id),
                    hoy,
                    tecnologias=tecnologias,
                    ccaas=ccaas,
                )
            )

        items = _ordenar_agenda(_marcar(items))
        return PipelineAgendaResponse(
            organization_id=resolved_id,
            solo_mios=solo_mios,
            items=items,
            kpis=_agenda_kpis(items),
            pursuits_total=len(pursuit_rows),
            pursuits_truncados=pursuits_truncados,
            senales_truncadas=senales_truncadas,
            renovaciones_horizonte_meses=AGENDA_RENOVACIONES_MESES,
            tareas_truncadas=tareas_truncadas,
            contadores=_agenda_contadores(items),
            reglas_activas=len(reglas),
        )


def _normalizar_patch_update(
    current: PursuitRow,
    requested: Mapping[str, object],
) -> dict[str, object]:
    """Limpia nulos en columnas NOT NULL, normaliza texto/fecha y descarta no-ops.

    ``status``, ``decision`` y ``outcome`` son NOT NULL en la tabla y el contrato
    los admite como ``null`` por defecto: un ``null`` explícito equivale a no
    tocar ese campo (ver ``tests/test_pursuit_maquina_property.py``).
    """
    changes: dict[str, object] = {}
    for field, value in requested.items():
        if field in ("status", "decision", "outcome") and value is None:
            continue
        if field == "next_action":
            value = str(value or "").strip() or None
        elif field == "next_action_due" and isinstance(value, date):
            # La columna es TEXT ISO (v83); serializar aquí mantiene comparable
            # el diff contra ``current`` y el payload JSON-serializable.
            value = value.isoformat()
        if current.get(field) != value:
            changes[field] = value
    return changes


def _sincronizar_status_y_outcome(changes: dict[str, object]) -> None:
    """Deriva ``status`` u ``outcome`` cuando el parche solo informa uno de los dos."""
    requested_outcome = changes.get("outcome")
    requested_status = changes.get("status")
    if requested_outcome in ("won", "lost") and requested_status is None:
        changes["status"] = requested_outcome
    elif requested_outcome == "cancelled" and requested_status is None:
        changes["status"] = "withdrawn"
    requested_status = changes.get("status")
    if requested_status in _TERMINAL_OUTCOME and "outcome" not in changes:
        changes["outcome"] = _TERMINAL_OUTCOME[str(requested_status)]


def _validar_transicion_y_decision(
    current: PursuitRow,
    changes: dict[str, object],
) -> tuple[str, str]:
    """Valida transición de estado y reglas go/no-go; devuelve ``(next_status, now)``."""
    previous_status = str(current["status"])
    next_status = str(changes.get("status", previous_status))
    next_decision = str(changes.get("decision", current["decision"]))
    if next_status != previous_status and not _transicion_permitida(
        previous_status, next_status, next_decision
    ):
        raise PursuitTransitionError(
            f"Transición no permitida: {previous_status} -> {next_status}."
        )

    now = now_utc_iso()
    next_decision_reason = changes.get("decision_reason", current.get("decision_reason"))
    if next_decision != "pending" and not str(next_decision_reason or "").strip():
        raise PursuitValidationError("Una decisión go/no-go exige motivo.")
    if "decision" in changes:
        changes["decision_at"] = None if next_decision == "pending" else now

    if next_status in {"preparing", "submitted", "won", "lost"} and next_decision != "go":
        raise PursuitValidationError("Preparar o presentar una oferta exige decisión go.")
    if next_decision == "no_go" and next_status not in {"go_no_go", "withdrawn"}:
        raise PursuitValidationError("Una decisión no-go debe cerrar la oportunidad.")
    return next_status, now


def _validar_justificacion_cierre(
    current: PursuitRow,
    changes: Mapping[str, object],
    next_outcome: str,
) -> None:
    """Exige importe/motivo en ``won`` y motivo codificado (D37) en ``lost``."""
    if next_outcome == "won":
        awarded = changes.get("awarded_amount_eur", current.get("awarded_amount_eur"))
        reason = changes.get("outcome_reason", current.get("outcome_reason"))
        if awarded is None and not str(reason or "").strip():
            raise PursuitValidationError(
                "Una oportunidad ganada exige importe adjudicado o justificación."
            )
    # F3.1 — cerrar en `lost` exige motivo codificado (D37). También impide
    # borrar el motivo con un ``null`` explícito en una pérdida ya codificada.
    if next_outcome == "lost" and ("outcome" in changes or "outcome_reason_code" in changes):
        codigo = changes.get("outcome_reason_code", current.get("outcome_reason_code"))
        # Un código que solo es de retirada («sin capacidad») contaría como
        # pérdida una licitación a la que se fue y se perdió por otra causa.
        if codigo not in MOTIVOS_PERDIDA:
            raise PursuitValidationError(
                "Cerrar una oportunidad como perdida exige un motivo codificado: "
                + ", ".join(MOTIVOS_PERDIDA)
                + "."
            )


def _validar_cierre(
    current: PursuitRow,
    changes: dict[str, object],
    *,
    next_status: str,
    now: str,
) -> None:
    """Sella ``submitted_at``/``closed_at`` y valida coherencia de cierre."""
    if next_status == "submitted" and current.get("submitted_at") is None:
        changes.setdefault("submitted_at", now)
    if next_status in {"won", "lost"} and current.get("submitted_at") is None:
        raise PursuitValidationError("Ganar o perder exige una oferta presentada.")
    if next_status in _TERMINAL_OUTCOME and current.get("closed_at") is None:
        changes.setdefault("closed_at", now)

    next_outcome = str(changes.get("outcome", current["outcome"]))
    expected_outcome = _TERMINAL_OUTCOME.get(next_status)
    if expected_outcome is not None and next_outcome != expected_outcome:
        raise PursuitValidationError("El resultado no coincide con el estado terminal.")
    if next_status not in _TERMINAL_OUTCOME and next_outcome != "pending":
        raise PursuitValidationError("Solo un estado terminal puede tener resultado final.")
    _validar_justificacion_cierre(current, changes, next_outcome)


#: Fecha que manda la persona → columna que sella el servicio.
_FECHAS_REALES = {"fecha_presentacion": "submitted_at", "fecha_cierre": "closed_at"}


def _dia(instante: object) -> date | None:
    """Día peninsular de un instante guardado, que es el que se ve en la ficha."""
    momento = _parse_iso_datetime(instante)
    return hoy_peninsular(momento) if momento is not None else None


def _aplicar_fechas_reales(
    current: PursuitRow, changes: dict[str, object], fechas: Mapping[str, object]
) -> None:
    """Pone en ``changes`` las fechas que la persona corrige, si cambian el día.

    Se guardan a mediodía UTC: el mismo día en la península en cualquier época
    del año. Hoy es «ahora», para no sellar un instante que aún no ha llegado.
    """
    hoy = hoy_peninsular()
    for campo, columna in _FECHAS_REALES.items():
        fecha = fechas.get(campo)
        if not isinstance(fecha, date) or fecha == _dia(current.get(columna)):
            continue
        if fecha > hoy:
            raise PursuitValidationError(
                "La fecha de presentación o de cierre no puede ser futura."
            )
        changes[columna] = now_utc_iso() if fecha == hoy else f"{fecha.isoformat()}T12:00:00+00:00"


def _validar_fechas_reales(
    current: PursuitRow, changes: Mapping[str, object], next_status: str
) -> None:
    """Sólo tiene fecha lo que ya pasó, y no se resuelve antes de presentar."""
    presentada = changes.get("submitted_at", current.get("submitted_at"))
    cerrada = changes.get("closed_at", current.get("closed_at"))
    if (
        "submitted_at" in changes
        and next_status not in {"submitted", "won", "lost"}
        and current.get("submitted_at") is None
    ):
        raise PursuitValidationError("Sólo una oferta presentada tiene fecha de presentación.")
    if "closed_at" in changes and next_status not in _TERMINAL_OUTCOME:
        raise PursuitValidationError("Sólo una oportunidad cerrada tiene fecha de cierre.")
    dia_presentada, dia_cerrada = _dia(presentada), _dia(cerrada)
    if (
        {"submitted_at", "closed_at"} & changes.keys()
        and dia_presentada is not None
        and dia_cerrada is not None
        and dia_cerrada < dia_presentada
    ):
        raise PursuitValidationError("El cierre no puede ser anterior a la presentación.")


def _normalize_and_validate_update(
    current: PursuitRow,
    requested: dict[str, Any],
    organization_id: int,
) -> dict[str, Any]:
    fechas = {campo: requested.pop(campo, None) for campo in _FECHAS_REALES}
    changes = _normalizar_patch_update(current, requested)
    _aplicar_fechas_reales(current, changes, fechas)
    if not changes:
        return {}

    responsable = changes.get("responsible_user_id")
    if isinstance(responsable, SupportsInt | str):
        require_active_member(organization_id, int(responsable))

    _sincronizar_status_y_outcome(changes)
    next_status, now = _validar_transicion_y_decision(current, changes)
    _validar_cierre(current, changes, next_status=next_status, now=now)
    _validar_fechas_reales(current, changes, next_status)
    return changes


def _as_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat()


def _elapsed_hours(start: object, end: object) -> float | None:
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    start_dt = _parse_iso_datetime(start)
    end_dt = _parse_iso_datetime(end)
    if start_dt is None or end_dt is None:
        return None
    seconds = (end_dt - start_dt).total_seconds()
    return max(0.0, seconds / 3600)


def _agenda_senales(
    reglas: Sequence[WatchlistRule],
    user_id: int,
    organization_id: int,
    hoy: date,
    *,
    tecnologias: Sequence[str],
    ccaas: Sequence[str],
) -> tuple[list[PipelineAgendaItem], bool]:
    """Matches vivos y sin triar de las reglas activas del usuario, deduplicados.

    ``reglas`` son las activas, ya filtradas por quien llama: ``get_agenda``
    necesita además cuántas son, para decir «no tienes reglas» en vez de
    enseñar una bandeja vacía que parece triada.

    Deduplica reglas con predicado idéntico y agrupa las lecturas en una única
    conexión (`lecturas_agrupadas`) para evitar el N+1 por regla.
    """
    elegibles = [regla for regla in reglas[:AGENDA_REGLAS_MAX] if regla.id is not None]
    if not elegibles:
        return [], False

    n_unicas = len({clave_predicado_regla(regla) for regla in elegibles})
    contexto = lecturas_agrupadas() if n_unicas > 1 else nullcontext()

    recogidas: dict[str, PipelineAgendaItem] = {}
    claves_evaluadas: set[tuple[object, ...]] = set()
    with contexto:
        for regla in elegibles:
            clave = clave_predicado_regla(regla)
            if clave in claves_evaluadas:
                continue
            try:
                # El mismo predicado de la vista previa y de las alertas: los diez
                # criterios, keyword sin caja y la banda del Radar.
                criterios = predicado_de_regla(regla, hoy_iso=hoy.isoformat())
            except Exception as exc:
                # Fail-open por regla, como ``ids_abiertas_que_casan``: un scorer
                # caído (``banda_min``) no puede tumbar la agenda entera.
                log.warning("agenda_regla_no_evaluable", rule_id=regla.id, error=str(exc))
                continue
            claves_evaluadas.add(clave)
            if criterios is None:
                continue
            etiqueta = regla.nombre or regla.keyword or regla.cpv or f"Regla {regla.id}"
            for row in signal_rows(
                criterios,
                user_id=user_id,
                organization_id=organization_id,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_SENALES_POR_REGLA,
            ):
                licitacion_id = str(row["id_externo"])
                if licitacion_id in recogidas:
                    continue
                deadline = _parse_iso_date(row.get("fecha_limite"))
                dias = (deadline - hoy).days if deadline is not None else None
                recogidas[licitacion_id] = PipelineAgendaItem.model_validate(
                    {
                        "kind": "senal",
                        "urgencia": _urgencia(dias),
                        "banda": _urgencia(dias),
                        "due_date": deadline,
                        "due_hora": hora_local_de_plazo(row.get("fecha_limite")),
                        "due_kind": "plazo",
                        "dias_restantes": dias,
                        "licitacion_id": licitacion_id,
                        "titulo": row.get("titulo"),
                        "organo": row.get("organo"),
                        "importe_eur": row.get("importe_eur"),
                        "ccaa": row.get("ccaa"),
                        "tecnologia": row.get("tecnologia"),
                        "url": row.get("url"),
                        "pursuit_id": None,
                        "status": None,
                        "decision": None,
                        "responsible_user_id": None,
                        "responsible_name": None,
                        "next_action": None,
                        "next_action_due": None,
                        "version": None,
                        "rule_id": regla.id,
                        "rule_nombre": etiqueta,
                        "adjudicatario": None,
                        "riesgo_cambio": None,
                    }
                )
    senales = list(recogidas.values())
    senales.sort(key=_agenda_orden)
    return senales[:AGENDA_SENALES_MAX], len(senales) > AGENDA_SENALES_MAX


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
    ``media_perdidas`` la de las señales **descartadas**. Los nombres se
    conservan para no romper el contrato; la pantalla rotula por ``fuente``.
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
    #: Oportunidades abiertas y descartes permanentes con desglose sellado.
    n_abiertas: int = Field(default=0, ge=0)
    n_descartadas: int = Field(default=0, ge=0)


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
) -> tuple[list[dict[str, float]], list[dict[str, float]]]:
    """Desgloses de lo que el equipo abrió y de lo que descartó (``v169``)."""
    from db import radar_dismissals

    abiertas = [
        d
        for crudo in _repo.opened_scored_breakdowns(organization_id)
        if (d := _leer_desglose(crudo)) is not None
    ]
    descartadas = [
        d
        for crudo in radar_dismissals.descartes_con_desglose(organization_id)
        if (d := _leer_desglose(crudo)) is not None
    ]
    return abiertas, descartadas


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
        abiertas, descartadas = _desgloses_triaje(resolved_id)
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
                origen_pesos_actuales=origen,
                pesos_actuales=pesos_actuales,
                pesos_propuestos=propuestos,
                dimensiones=evidencia or [],
            )

        if n_cierres >= PESOS_MINIMO_CIERRES:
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
    # El ranking cacheado se calculó con los pesos viejos.
    invalidate_user_scoped("analytics", "scoring", user_id)
    invalidate_organization_scoped("analytics", "scoring", resolved_id)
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
        },
    )
    return PesosPropuestosAplicados(
        organization_id=resolved_id,
        pesos=pesos,
        visibility=visibility,
        n_cierres=propuesta.n_cierres,
        fuente=propuesta.fuente,
    )


def _bloque_competencia(licitacion_id: str, organization_id: int) -> BloqueFicha:
    """El bloque «Competencia esperada» del one-pager (F2.7).

    Es lectura de mercado —adjudicaciones públicas— más la identidad fiscal de
    la organización **ya resuelta** por :func:`get_pursuit`, que es lo único
    que se usa de ella: para no contarla entre sus rivales. Un fallo aquí no
    tumba el documento: el bloque lo dice con su nota y el resto del papel
    sigue sirviendo para el comité.
    """
    from services.competitive.competencia_esperada import bloque_ficha, competencia_esperada

    try:
        competencia = competencia_esperada(licitacion_id, organization_id=organization_id)
    except Exception:
        log.warning("ficha_pdf_competencia_error", licitacion_id=licitacion_id, exc_info=True)
        return BloqueFicha(
            titulo="Competencia esperada",
            nota_vacio="No se pudo calcular la competencia esperada al generar el documento.",
        )
    if competencia is None:
        return BloqueFicha(
            titulo="Competencia esperada",
            nota_vacio="El expediente ya no está disponible: no hay segmento que medir.",
        )
    return bloque_ficha(competencia)


#: `decisionCopy` de `web/src/components/pursuits/pursuit-presenters.tsx`.
_NOMBRE_DECISION: dict[str, str] = {"pending": "Pendiente", "go": "GO", "no_go": "NO-GO"}


def ficha_pdf(user_id: int, pursuit_id: int, *, organization_id: int | None = None) -> bytes:
    """F2.7 — el one-pager de una oportunidad, en PDF.

    Reutiliza :func:`get_pursuit`, que ya resuelve la organización y comprueba
    la pertenencia: el PDF **no** puede tener su propia ruta de lectura, porque
    entonces habría dos sitios donde olvidarse del ámbito y sólo uno con test
    de aislamiento.

    Los bloques sin dato no se rellenan: se omiten con la nota de por qué. Un
    one-pager con guiones en la mitad de las filas se lee como que el producto
    no sabe nada; la nota se lee como trazabilidad, que es lo que sí sabe.
    """
    detalle = get_pursuit(user_id, pursuit_id, organization_id=organization_id)

    bloques: list[BloqueFicha] = [
        BloqueFicha(
            titulo="Expediente",
            filas=[
                ("Órgano", detalle.tender_organo or "—"),
                ("Identificador", detalle.licitacion_id),
                (
                    "Fecha límite",
                    detalle.tender_deadline.date().isoformat()
                    if detalle.tender_deadline
                    else "sin publicar",
                ),
            ],
        ),
        # Entre el expediente y la decisión: es el contexto con el que el
        # comité lee el go/no-go (contra cuántos y contra quién).
        _bloque_competencia(detalle.licitacion_id, detalle.organization_id),
        BloqueFicha(
            titulo="Decisión",
            filas=[
                ("Etapa", NOMBRE_FASE.get(detalle.status, detalle.status)),
                ("Decisión", _NOMBRE_DECISION.get(detalle.decision, detalle.decision)),
                *([("Motivo", detalle.decision_reason)] if detalle.decision_reason else []),
                ("Responsable", detalle.responsible_name or "sin asignar"),
                ("Próxima acción", detalle.next_action or "sin definir"),
                *(
                    [("Vence", detalle.next_action_due.isoformat())]
                    if detalle.next_action_due
                    else []
                ),
            ],
        ),
    ]

    if detalle.offer_price_eur is not None:
        bloques.append(
            BloqueFicha(
                titulo="Oferta",
                filas=[("Precio ofertado", f"{detalle.offer_price_eur:,.2f} €")],
                procedencia="Precio registrado por el equipo, no publicado por la fuente.",
            )
        )
    else:
        bloques.append(
            BloqueFicha(
                titulo="Oferta",
                nota_vacio="Todavía no se ha registrado precio ofertado.",
            )
        )

    if detalle.expected_award is not None:
        prevista = detalle.expected_award
        bloques.append(
            BloqueFicha(
                titulo="Fecha prevista de adjudicación",
                filas=[
                    ("Estimación", prevista.fecha.isoformat()),
                    ("Rango p25-p75", f"{prevista.p25.isoformat()} — {prevista.p75.isoformat()}"),
                ],
                procedencia=(
                    f"Estimada sumando el lead-time mediano del órgano a la fecha límite, "
                    f"sobre {prevista.n} adjudicaciones de los últimos 24 meses."
                ),
            )
        )
    else:
        bloques.append(
            BloqueFicha(
                titulo="Fecha prevista de adjudicación",
                nota_vacio=(
                    "Sin estimación: el órgano no tiene adjudicaciones suficientes en los "
                    "últimos 24 meses para calcular un lead-time fiable."
                ),
            )
        )

    if detalle.adjudicacion is not None:
        adj = detalle.adjudicacion
        bloques.append(
            BloqueFicha(
                titulo="Adjudicación observada",
                filas=[
                    ("Adjudicatario", adj.adjudicatarios[0].nombre if adj.adjudicatarios else "—"),
                    (
                        "Fecha",
                        (adj.adjudicatarios[0].fecha_adjudicacion or "—")
                        if adj.adjudicatarios
                        else "—",
                    ),
                    (
                        "Importe adjudicado",
                        f"{adj.importe_total:,.2f} €" if adj.importe_total is not None else "—",
                    ),
                    ("Ofertas recibidas", str(adj.n_ofertas) if adj.n_ofertas is not None else "—"),
                ],
                procedencia="Publicado por la fuente; no es el resultado que registró el equipo.",
            )
        )

    return construir_pdf(
        FichaOportunidad(
            titulo=detalle.tender_title or detalle.licitacion_id,
            subtitulo=f"Oportunidad #{detalle.id} · organización {detalle.organization_id}",
            bloques=bloques,
        )
    )


def _documentos_del_pliego(licitacion_id: str) -> tuple[EstadoFicha, list[RequiredDocumentFact]]:
    """Los documentos exigidos de la ficha, y en qué estado está esa ficha."""
    from services.rag.fact_sheet import get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    if record is None or record.status == "pending":
        return "sin_ficha", []
    if record.facts is None:
        return "fallida", []
    return "extraida", list(record.facts.required_documents)


def kit_de_pursuit(
    user_id: int, pursuit_id: int, *, organization_id: int | None = None
) -> KitPresentacion:
    """F2.3 — el kit de una oportunidad, con su estado.

    El ámbito y la pertenencia, como en :func:`get_pursuit`; no la llama porque
    armaría la ficha entera —historial, adjudicación, plazos— para usar solo el
    expediente.
    """
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        row = _repo.get(resolved_id, pursuit_id)
        if row is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return _kit(str(row["licitacion_id"]), resolved_id, pursuit_id)


def _tareas_vivas(organization_id: int, pursuit_id: int) -> dict[int, TareaRow]:
    """Tareas de la oportunidad por id, para poner responsable al kit.

    Fail-open: sin tareas el kit sigue diciendo qué hay que entregar, que es
    lo que no puede dejar de hacer; sólo pierde la columna del responsable.
    """
    from db.repositories.pursuit_tasks import PursuitTasksRepository

    try:
        filas = PursuitTasksRepository().list_by_pursuit(organization_id, pursuit_id)
    except Exception as exc:
        log.warning("kit_tareas_error", error=str(exc)[:200])
        return {}
    return {int(fila["id"]): fila for fila in filas}


def _kit(licitacion_id: str, organization_id: int, pursuit_id: int) -> KitPresentacion:
    estado_ficha, documentos = _documentos_del_pliego(licitacion_id)
    return construir_kit(
        licitacion_id,
        documentos,
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        tareas=_tareas_vivas(organization_id, pursuit_id),
        estado_ficha=estado_ficha,
    )


def asignar_kit_de_pursuit(
    user_id: int,
    pursuit_id: int,
    *,
    clave: str,
    responsable_user_id: int,
    vence: str | None = None,
    organization_id: int | None = None,
) -> KitPresentacion:
    """Da responsable a un documento del kit, a través de una tarea (C6.1).

    Si el documento ya tiene tarea viva, se **reasigna** esa tarea en vez de
    crear otra: dos tareas para el mismo papel son dos personas creyendo que
    lo lleva la otra. Si no la tiene —nunca se asignó, o se borró—, se crea
    una con el nombre del documento y se anota el vínculo en el ledger.

    Pasa por el servicio de tareas y no por su repositorio: la comprobación de
    que el responsable es miembro activo y la derivación de ``next_action``
    viven allí, y duplicarlas aquí sería el segundo sitio donde olvidarlas.
    """
    from services.kit_presentacion import anotar_tarea
    from services.pursuit_tasks import create_task, update_task

    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        detalle = get_pursuit(user_id, pursuit_id, organization_id=resolved_id)
        kit = _kit(detalle.licitacion_id, resolved_id, pursuit_id)
        item = next((i for i in kit.items if i.clave == clave), None)
        if item is None:
            raise PursuitValidationError("Ese documento no está en el kit de esta oportunidad.")

        if item.tarea_id is not None:
            update_task(
                user_id,
                pursuit_id,
                item.tarea_id,
                organization_id=resolved_id,
                responsable_user_id=responsable_user_id,
                vence=vence,
            )
        else:
            tarea = create_task(
                user_id,
                pursuit_id,
                titulo=f"Kit: {item.nombre}",
                responsable_user_id=responsable_user_id,
                vence=vence,
                organization_id=resolved_id,
            )
            anotar_tarea(
                organization_id=resolved_id,
                pursuit_id=pursuit_id,
                actor_user_id=user_id,
                clave=clave,
                tarea_id=int(tarea["id"]),
            )
        return _kit(detalle.licitacion_id, resolved_id, pursuit_id)


def marcar_kit_de_pursuit(
    user_id: int,
    pursuit_id: int,
    *,
    clave: str,
    listo: bool,
    organization_id: int | None = None,
) -> KitPresentacion:
    """Marca un ítem y devuelve el kit actualizado.

    Se resuelve la organización **con permiso de escritura**: marcar es una
    modificación del trabajo del equipo, y un `viewer` no debe poder decir que
    la garantía está lista.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        detalle = get_pursuit(user_id, pursuit_id, organization_id=resolved_id)
        marcar_item(
            organization_id=resolved_id,
            pursuit_id=pursuit_id,
            actor_user_id=user_id,
            clave=clave,
            listo=listo,
        )
        return _kit(detalle.licitacion_id, resolved_id, pursuit_id)
