"""Reglas de una oportunidad: errores, transiciones y validación del parche.

Valida lo que pide una edición sobre la fila ya leída y devuelve los cambios que
hay que escribir; quien lee y escribe es :mod:`services.pursuits`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any, SupportsInt, get_args

from db.database import now_utc_iso
from db.repositories.pursuits import PursuitRow
from services.organizations import require_active_member
from shared.dates import hoy_peninsular
from shared.dates import instante_utc as _parse_iso_datetime
from shared.dto import PursuitOutcomeReasonCode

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


#: Los motivos de D37, como tupla, para el mensaje de error de la ruta.
#: Se derivan del `Literal` del contrato en vez de reescribirse: una lista
#: paralela sería lo primero en quedarse vieja el día que D37 se revise.
MOTIVOS_PERDIDA: tuple[str, ...] = get_args(PursuitOutcomeReasonCode)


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
