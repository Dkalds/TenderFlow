"""Reglas de db/services sin BD: agotar un adjunto, clasificar un cambio de contrato y
validar el PATCH de una oportunidad."""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest

from services import jobs
from services import memoria_organizacion as memoria
from services import pursuits_reglas as pursuits_svc
from services.contract_events import _classify

# ── marcar_agotado ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("escrita", "marcado"), [((11,), True), (None, False)], ids=["pending", "ya-listo"]
)
def test_marcar_agotado_solo_borra_fragmentos_si_el_adjunto_seguia_pendiente(
    monkeypatch: pytest.MonkeyPatch, escrita: tuple[int] | None, marcado: bool
) -> None:
    """La guarda va en el propio UPDATE: contra Postgres, ``test_adjuntos_indexado_carreras``."""
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = escrita
    monkeypatch.setattr("db.repositories.pursuit_attachments.connect", lambda: conn)
    monkeypatch.setattr(jobs, "job_activo", lambda *_a, **_kw: None)

    assert memoria.marcar_agotado(11, 7) is marcado

    update, *borrados = (llamada.args for llamada in conn.execute.call_args_list)
    assert "(NOT %s OR index_status = 'pending')" in update[0]
    assert update[1] == ("error", memoria._ERROR_AGOTADO, 11, 7, True)
    assert ["DELETE FROM pursuit_attachment_chunks" in sql for sql, *_ in borrados] == (
        [True] if marcado else []
    )


# ── _classify ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("antes", "despues", "tipo"),
    [
        ("PUB", "ADJ", "adjudicacion"),
        ("PUB", "ADJUDICADA", "adjudicacion"),
        ("ADJ", "RES", "formalizacion"),
        ("PUB", "ANUL", "anulacion"),
        ("PUB", "EV", "cambio_estado"),
    ],
)
def test_clasificar_un_cambio_de_estado(antes: str, despues: str, tipo: str) -> None:
    evento = _classify("estado", antes, despues)
    assert evento is not None
    assert evento[:2] == (tipo, None)
    assert f"{antes} → {despues}" in evento[2]


@pytest.mark.parametrize(
    ("despues", "delta"), [(125_000.0, 25_000.0), (85_000.0, -15_000.0)], ids=["sube", "baja"]
)
def test_clasificar_un_cambio_de_importe(despues: float, delta: float) -> None:
    assert _classify("importe", 100_000.0, despues) == (
        "modificacion",
        delta,
        f"importe 100000.0 → {despues}",
    )


@pytest.mark.parametrize(
    ("campo", "antes", "despues"),
    [
        ("estado", "ADJ", "ADJ"),
        ("importe", 100_000.0, 100_000.001),  # ruido float4 bajo FLOAT_REL_TOL_HISTORIAL
        ("importe", None, 50_000.0),
        ("importe", 50_000.0, None),
        ("importe", "no-numero", 50_000.0),
        ("importe", True, 2.0),
        ("fecha_fin", None, "2027-06-30"),
        ("fecha_fin", "2026-12-31", ""),
        ("titulo", "Antes", "Después"),
    ],
)
def test_lo_que_no_es_un_evento(campo: str, antes: object, despues: object) -> None:
    assert _classify(campo, antes, despues) is None


# Con unidad, la duración está en ``test_contract_events.py``.
@pytest.mark.parametrize(
    ("campo", "antes", "despues", "tipo"),
    [
        ("fecha_fin", "2026-12-31", "2027-06-30", "prorroga"),
        ("fecha_fin", "2027-06-30", "2026-12-31", "modificacion"),
        ("duracion_valor", 6, 12, "prorroga"),
        ("duracion_valor", 12, 6, "modificacion"),
        ("duracion_unidad", "DESCONOCIDA", "OTRA", "modificacion"),
    ],
)
def test_clasificar_un_cambio_de_plazo(campo: str, antes: object, despues: object, tipo: str):
    evento = _classify(campo, antes, despues)
    assert evento is not None and evento[0] == tipo


# ── _normalize_and_validate_update ──────────────────────────────────────────

_EN_SUBMITTED = {
    "status": "submitted",
    "decision": "go",
    "decision_reason": "OK",
    "submitted_at": "2026-11-01T10:00:00+00:00",
}
_CON_ACCION = {"next_action": "Llamar", "next_action_due": "2026-12-01"}


def _validar(actual: dict[str, Any], cambios: dict[str, Any]) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": "identified",
        "decision": "pending",
        "decision_reason": None,
        "decision_at": None,
        "outcome": "pending",
        "outcome_reason": None,
        "outcome_reason_code": None,
        "awarded_amount_eur": None,
        "offer_price_eur": None,
        "submitted_at": None,
        "closed_at": None,
        "next_action": None,
        "next_action_due": None,
        "responsible_user_id": 1,
        "version": 1,
    }
    return pursuits_svc._normalize_and_validate_update(
        base | actual, dict(cambios), organization_id=7
    )


@pytest.mark.parametrize(
    ("actual", "cambios", "esperado"),
    [
        pytest.param(
            _CON_ACCION,
            {
                "status": None,
                "decision": None,
                "outcome": None,
                "next_action": "  Llamar  ",
                "next_action_due": date(2026, 12, 1),
            },
            {},
            id="nulos-en-columnas-not-null-e-iguales-no-son-cambios",
        ),
        pytest.param(
            _CON_ACCION,
            {"next_action": "   ", "next_action_due": date(2026, 12, 15)},
            {"next_action": None, "next_action_due": "2026-12-15"},
            id="en-blanco-es-none-y-la-fecha-se-serializa",
        ),
        pytest.param(
            {
                "status": "go_no_go",
                "decision": "go",
                "decision_reason": "Revisar",
                "decision_at": "2026-11-01T10:00:00+00:00",
            },
            {"decision": "pending"},
            {"decision": "pending", "decision_at": None},
            id="volver-a-pending-limpia-la-fecha-de-decision",
        ),
    ],
)
def test_normaliza_el_patch(
    actual: dict[str, Any], cambios: dict[str, Any], esperado: dict[str, Any]
) -> None:
    assert _validar(actual, cambios) == esperado


def test_valida_miembro_activo_al_reasignar_responsable(monkeypatch: pytest.MonkeyPatch) -> None:
    comprobar = MagicMock()
    monkeypatch.setattr(pursuits_svc, "require_active_member", comprobar)

    assert _validar({}, {"responsible_user_id": 42}) == {"responsible_user_id": 42}
    comprobar.assert_called_once_with(7, 42)


@pytest.mark.parametrize(
    ("actual", "cambios", "deriva", "sella"),
    [
        pytest.param(
            {},
            {"status": "preparing", "decision": "go", "decision_reason": "Encaja"},
            {"status": "preparing", "decision": "go"},
            "decision_at",
            id="atajo-go",
        ),
        pytest.param(
            {"status": "qualifying"},
            {"status": "withdrawn"},
            {"status": "withdrawn", "outcome": "cancelled"},
            "closed_at",
            id="retirar",
        ),
        pytest.param(
            {"status": "preparing", "decision": "go", "decision_reason": "OK"},
            {"status": "submitted"},
            {"status": "submitted"},
            "submitted_at",
            id="presentar",
        ),
        pytest.param(
            _EN_SUBMITTED,
            {"outcome": "won", "awarded_amount_eur": 0.0},
            {"status": "won", "outcome": "won"},
            "closed_at",
            id="ganar-con-importe-cero",
        ),
        pytest.param(
            _EN_SUBMITTED,
            {"status": "lost", "outcome_reason_code": "precio"},
            {"status": "lost", "outcome": "lost"},
            "closed_at",
            id="perder-con-motivo",
        ),
    ],
)
def test_un_cambio_valido_deriva_estado_y_resultado_y_sella_su_fecha(
    actual: dict[str, Any], cambios: dict[str, Any], deriva: dict[str, str], sella: str
) -> None:
    resultado = _validar(actual, cambios)
    assert {campo: resultado[campo] for campo in deriva} == deriva
    assert resultado[sella] is not None


@pytest.mark.parametrize(
    ("actual", "cambios", "motivo"),
    [
        ({}, {"status": "submitted"}, "identified -> submitted"),
        ({}, {"status": "preparing"}, "identified -> preparing"),
        ({"status": "won", "outcome": "won"}, {"status": "qualifying"}, "won -> qualifying"),
    ],
)
def test_transiciones_no_permitidas(
    actual: dict[str, Any], cambios: dict[str, Any], motivo: str
) -> None:
    with pytest.raises(pursuits_svc.PursuitTransitionError, match=motivo):
        _validar(actual, cambios)


@pytest.mark.parametrize(
    ("actual", "cambios", "motivo"),
    [
        (
            {"status": "qualifying"},
            {"status": "go_no_go", "decision": "go", "decision_reason": "   "},
            "exige motivo",
        ),
        ({"status": "go_no_go"}, {"status": "preparing"}, "exige decisión go"),
        ({}, {"decision": "no_go", "decision_reason": "Sin margen"}, "no-go debe cerrar"),
        (_EN_SUBMITTED, {"status": "won"}, "importe adjudicado"),
        (_EN_SUBMITTED, {"status": "lost"}, "motivo codificado"),
        # Un motivo que solo es de retirada no explica una pérdida.
        (
            _EN_SUBMITTED,
            {"status": "lost", "outcome_reason_code": "sin_capacidad"},
            "motivo codificado",
        ),
        # Ni se puede borrar el de una ya cerrada.
        (
            {
                **_EN_SUBMITTED,
                "status": "lost",
                "outcome": "lost",
                "outcome_reason_code": "precio",
                "closed_at": "2026-11-10T00:00:00+00:00",
            },
            {"outcome_reason_code": None},
            "motivo codificado",
        ),
        (_EN_SUBMITTED, {"status": "won", "outcome": "lost"}, "no coincide"),
        ({}, {"status": "qualifying", "outcome": "won"}, "Solo un estado terminal"),
    ],
)
def test_decisiones_y_cierres_incoherentes(
    actual: dict[str, Any], cambios: dict[str, Any], motivo: str
) -> None:
    with pytest.raises(pursuits_svc.PursuitValidationError, match=motivo):
        _validar(actual, cambios)
