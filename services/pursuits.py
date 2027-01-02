"""Oportunidades: alta, listado, detalle y edición.

El resto del dominio vive al lado: las reglas de la edición y sus errores en
:mod:`services.pursuits_reglas`, las métricas en :mod:`services.pursuits_metricas`,
la agenda en :mod:`services.pursuits_agenda_montaje`, la propuesta de pesos en
:mod:`services.pursuits_pesos` y el PDF y el kit en :mod:`services.pursuits_ficha`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, timedelta

from db.connection import lecturas_agrupadas
from db.repositories.adjudicaciones import AdjudicacionRepository
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.pursuits import (
    PursuitConcurrencyError,
    PursuitEventRow,
    PursuitRepository,
    PursuitRow,
)
from observability.logging import get_logger
from services.analytics.lead_time import estimar_adjudicacion
from services.jobs import solicitar_despacho_de_eventos
from services.organizations import alcance_resuelto, require_active_member
from services.puntuaciones_acta import puntuaciones_de_pursuit, validar_fila_acta
from services.pursuit_awards import (
    identidad_fiscal_o_vacia,
    sugerir_importe,
    sugerir_resultado,
    total_adjudicado,
)
from services.pursuits_metricas import _lead_time_por_organo
from services.pursuits_reglas import _FECHAS_REALES, _normalize_and_validate_update

# Quien llama a este módulo captura sus errores importándolos de aquí.
from services.pursuits_reglas import PursuitConflictError as PursuitConflictError
from services.pursuits_reglas import PursuitNotFoundError as PursuitNotFoundError
from services.pursuits_reglas import PursuitTransitionError as PursuitTransitionError
from services.pursuits_reglas import PursuitValidationError as PursuitValidationError
from services.recurso_adjudicacion import (
    estado_guardado,
    perdida_ante_otra,
    recurso_contra_adjudicacion,
)
from shared.dates import a_fecha, hoy_peninsular
from shared.dto import (
    FilaActaRef,
    PuntuacionesActa,
    PursuitAdjudicacionDetectada,
    PursuitAdjudicatario,
    PursuitCreate,
    PursuitDetail,
    PursuitFiltroAccion,
    PursuitListResponse,
    PursuitPlazo,
    PursuitStatus,
    PursuitSummary,
    PursuitUpdate,
    RecursoAdjudicacion,
    RecursoCambio,
)
from shared.estados import ESTADOS_CERRADOS
from shared.events import tipos_de_cambio_pursuit

_repo = PursuitRepository()
_adj_repo = AdjudicacionRepository()
_lic_repo = LicitacionRepository()
log = get_logger(__name__)

_ESTADOS_TERMINALES = frozenset({"won", "lost", "withdrawn"})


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
        # Si ya existe, `create` devuelve la que hay y conserva su puntuación.
        if body.score_al_abrir is None and not _repo.abierta(
            organization_id, body.licitacion_id, lote_numero
        ):
            body = body.model_copy(
                update=_puntuacion_al_abrir(body.licitacion_id, organization_id, user_id)
            )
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


def _puntuacion_al_abrir(
    licitacion_id: str, organization_id: int, user_id: int
) -> dict[str, int | str | dict[str, float]]:
    """Los tres campos ``*_al_abrir`` cuando quien abre no traía la puntuación delante.

    Solo el Radar y el resumen diario la mandan; el resto de entradas (ficha,
    Investigador, Watchlist, Agenda, renovaciones, API) la dejaban en ``NULL``,
    y después no se puede recalcular. Se puntúa lo mismo que puntúa el Radar:
    un expediente abierto y en plazo. Fuera de eso el número no diría nada de
    una oportunidad y se queda en ``NULL``.

    Nunca lanza: abrir la oportunidad es la acción y medir, el efecto secundario.
    """
    # Aquí y no arriba: arrastra pandas, y el MCP importa este módulo sin él.
    from services.analytics.scoring import ScoringFilters, get_scoring

    try:
        with lecturas_agrupadas():
            puntuadas = get_scoring(
                ScoringFilters(ids=[licitacion_id]), organization_id, user_id=user_id
            ).opportunities
    except Exception as exc:
        log.warning("pursuit_puntuacion_al_abrir_error", error=str(exc)[:200])
        return {}
    if not puntuadas:
        return {}
    puntuada = puntuadas[0]
    plazo = a_fecha(puntuada.fecha_limite)
    if puntuada.estado in ESTADOS_CERRADOS or plazo is None or plazo < hoy_peninsular():
        return {}
    return {
        "score_al_abrir": puntuada.score,
        "banda_al_abrir": puntuada.band,
        "desglose_al_abrir": puntuada.desglose,
    }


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


def _puntuaciones(row: PursuitRow, organization_id: int | None) -> PuntuacionesActa | None:
    """Las puntuaciones del acta de la mesa para la ficha, o ``None`` si no se pueden dar.

    Nunca lanza, por lo mismo que ``identidad_fiscal_o_vacia``: es información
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
    # En un SDA vivo son las empresas que ya entraron: ni el resultado de esta ni qué recurrir.
    if row.get("admite_empresas"):
        return None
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
    identidad = identidad_fiscal_o_vacia(organization_id, evento="pursuit_resultado_sugerido_error")
    status = str(row.get("status"))
    cierre_pendiente = status not in _ESTADOS_TERMINALES
    return PursuitAdjudicacionDetectada(
        estado_licitacion=licitacion.get("estado"),
        fecha_adjudicacion=max(fechas, default=None),
        adjudicatarios=adjudicatarios,
        importe_total=total_adjudicado(adjudicatarios),
        importe_sugerido=sugerir_importe(adjudicatarios, identidad),
        n_ofertas=max(ofertas) if ofertas else None,
        resultado_sugerido=sugerir_resultado(adjudicatarios, identidad),
        cierre_pendiente=cierre_pendiente,
        renovacion_anticipada=(
            cierre_pendiente and status != "submitted" and _repo.es_anticipada(int(row["id"]))
        ),
        puntuaciones=_puntuaciones(row, organization_id),
    )


def recurso_de(
    row: PursuitRow, eventos: Sequence[PursuitEventRow], adjudicada_el: date | None
) -> RecursoAdjudicacion:
    """Qué recurso cabe contra la adjudicación de este expediente, con lo que dijo la empresa."""
    dicho = next(
        (e["payload"] for e in reversed(eventos) if e["event_type"] == _repo.RECURSO_EVENT_TYPE),
        None,
    )
    licitacion = _lic_repo.get_by_id(str(row["licitacion_id"])) or {}
    return recurso_contra_adjudicacion(
        tipo_contrato=licitacion.get("tipo_contrato"),
        valor_estimado=licitacion.get("valor_estimado"),
        nuts_code=licitacion.get("nuts_code"),
        tramitacion=licitacion.get("tramitacion"),
        sistema_contratacion=licitacion.get("sistema_contratacion"),
        fondos_codigos=licitacion.get("fondos_codigos"),
        fuente=licitacion.get("fuente"),
        adjudicada_el=adjudicada_el,
        estado=estado_guardado(dicho),
        hoy=hoy_peninsular(),
    )


def _primera_adjudicacion(adjudicacion: PursuitAdjudicacionDetectada | None) -> date | None:
    """Desde cuándo pudo empezar a correr el plazo para recurrir; la ficha enseña la última."""
    adjudicatarios = adjudicacion.adjudicatarios if adjudicacion else []
    fechas = [a_fecha(a.fecha_adjudicacion) for a in adjudicatarios]
    hoy = hoy_peninsular()
    return min((f for f in fechas if f is not None and f <= hoy), default=None)


def _detalle(row: PursuitRow, organization_id: int, pursuit_id: int) -> PursuitDetail:
    eventos = _repo.list_events(organization_id, pursuit_id)
    adjudicacion = _adjudicacion_detectada(row, organization_id=organization_id)
    perdida = perdida_ante_otra(
        str(row["status"]),
        row.get("outcome_reason_code"),
        adjudicacion.resultado_sugerido if adjudicacion else None,
    )
    detalle = PursuitDetail.model_validate(
        {
            **row,
            "events": eventos,
            "adjudicacion": adjudicacion,
            "limite_lotes": _repo.limite_de_lotes_superado(organization_id, row["licitacion_id"])
            if row.get("lote_numero") and row["status"] not in _ESTADOS_TERMINALES
            else None,
            "recurso_adjudicacion": recurso_de(row, eventos, _primera_adjudicacion(adjudicacion))
            if perdida and not row.get("admite_empresas")
            else None,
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
#: «Sin importe» sí mira las presentadas: esperan resultado y tampoco suman en Dirección.
_ESTADOS_CERRADOS: tuple[PursuitStatus, ...] = ("won", "lost", "withdrawn")


def ventana_de_plazo(plazo: PursuitPlazo | None, *, hoy: date) -> tuple[str | None, str | None]:
    """``(desde, hasta)`` del filtro de plazo: desde inclusive, hasta exclusivo.

    El repositorio ajusta el corte de hoy al instante de cierre si se conoce.
    ``7d``, ``14d`` y ``30d`` van de hoy al día N inclusive, y por eso el techo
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
    sin_importe: bool = False,
    sin_responsable: bool = False,
    licitacion_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> PursuitListResponse:
    hoy = hoy_peninsular()
    desde, hasta = ventana_de_plazo(plazo, hoy=hoy)
    excluidos: tuple[PursuitStatus, ...] = ()
    if plazo or accion:
        excluidos = ESTADOS_SIN_PLAZO_PENDIENTE
    elif sin_importe:
        excluidos = _ESTADOS_CERRADOS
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
            excluir_estados=excluidos,
            sin_importe=sin_importe,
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
        # La fila del acta y el recurso no son columnas de la oportunidad: van al ledger.
        requested.pop("fila_acta", None)
        requested.pop("recurso", None)
        fila_acta, recurso = body.fila_acta, body.recurso
        if fila_acta is not None and not validar_fila_acta(
            str(current["licitacion_id"]), fila_acta
        ):
            raise PursuitValidationError("Esa fila no está en el acta leída de este expediente.")
        if recurso is not None and (recurso.notificada_el or date.min) > hoy_peninsular():
            raise PursuitValidationError("La fecha de la notificación no puede ser futura.")
        # El sello automático no es un cambio de nadie y no se anota; una fecha
        # corregida a mano mueve un resultado de periodo, y sí.
        sellos = {"decision_at"} | {
            columna for campo, columna in _FECHAS_REALES.items() if requested.get(campo) is None
        }
        changes = _normalize_and_validate_update(current, requested, resolved_id)
        if (fila_acta is not None or recurso is not None) and not changes:
            # Solo hay algo que anotar: nada que actualizar, así que la versión no sube.
            _anotar_fila_acta(resolved_id, pursuit_id, user_id, fila_acta, idempotency_key)
            _anotar_recurso(resolved_id, pursuit_id, user_id, recurso, idempotency_key)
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
        _anotar_fila_acta(resolved_id, pursuit_id, user_id, fila_acta, idempotency_key)
        _anotar_recurso(resolved_id, pursuit_id, user_id, recurso, idempotency_key)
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
    fila_acta: FilaActaRef | None,
    idempotency_key: str | None,
) -> None:
    """Deja en el ledger la fila del acta que la persona confirma como suya.

    Una confirmación posterior del mismo lote la sustituye al leer
    (:func:`services.puntuaciones_acta.puntuaciones_de_pursuit`). La clave de
    idempotencia lleva sufijo propio porque el mismo PATCH puede anotar también
    ``pursuit.updated`` con la clave tal cual, y el índice único es por
    ``(pursuit_id, idempotency_key)``: repetir la petición no anota otra fila.
    """
    if fila_acta is None:
        return
    _repo.append_fila_acta_event(
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        actor_user_id=user_id,
        payload=fila_acta.model_dump(),
        idempotency_key=f"{idempotency_key}:fila_acta" if idempotency_key else None,
    )


def _anotar_recurso(
    organization_id: int,
    pursuit_id: int,
    user_id: int,
    recurso: RecursoCambio | None,
    idempotency_key: str | None,
) -> None:
    """Deja en el ledger cuándo notificaron la adjudicación y si se descarta recurrir."""
    if recurso is None:
        return
    _repo.append_recurso_event(
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        actor_user_id=user_id,
        payload=recurso.model_dump(mode="json"),
        idempotency_key=f"{idempotency_key}:recurso" if idempotency_key else None,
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
