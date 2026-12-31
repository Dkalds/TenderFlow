"""Reglas de negocio del workflow de oportunidades, su ledger y sus métricas.

Cada guarda que impide que una oportunidad llegue a un estado incoherente: son
las que separan un funnel fiable de uno cuyos datos ninguna métrica puede
interpretar después. Los códigos HTTP de cada error, en
``test_pursuits_api_contract.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import psycopg.errors
import pytest

from db.database import connect
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from services.analytics.scoring import ScoringFilters, get_scoring
from services.organizations import OrganizationAccessError
from services.pursuits import (
    PursuitTransitionError,
    PursuitValidationError,
    create_pursuit,
    get_pursuit,
    list_pursuits,
    update_pursuit,
)
from services.pursuits_metricas import get_metrics
from shared.dates import hoy_peninsular
from shared.dto import PursuitCreate, PursuitDetail, PursuitMetrics, PursuitUpdate
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

_LIC = "LIC-RULES-1"
_GO = {"decision": "go", "decision_reason": "Encaje estratégico"}
_NO_GO = {"decision": "no_go", "decision_reason": "Fuera de perímetro"}

# Parches con los que se llega a cada fase por el camino canónico.
_CUALIFICADA = [{"status": "qualifying"}]
_CON_GO = [*_CUALIFICADA, {"status": "go_no_go", **_GO}]
_PRESENTADA = [*_CON_GO, {"status": "preparing"}, {"status": "submitted", "offer_price_eur": 900}]
_GANADA = [*_PRESENTADA, {"status": "won", "awarded_amount_eur": 900}]


@dataclass(frozen=True)
class Oportunidad:
    owner: int
    org: int
    id: int

    def ver(self) -> PursuitDetail:
        return get_pursuit(self.owner, self.id, organization_id=self.org)

    def mover(self, *, clave: str | None = None, **campos: Any) -> PursuitDetail:
        return update_pursuit(
            self.owner,
            self.id,
            PursuitUpdate(**campos),
            organization_id=self.org,
            idempotency_key=clave,
        )

    def recorrer(self, parches: list[dict[str, Any]]) -> None:
        for parche in parches:
            self.mover(**parche)

    def metricas(self, **periodo: datetime) -> PursuitMetrics:
        return get_metrics(self.owner, organization_id=self.org, **periodo)

    def forzar(self, **columnas: str | None) -> None:
        """Escribe en la fila sin pasar por el servicio."""
        asignaciones = ", ".join(f"{columna} = %s" for columna in columnas)
        with connect() as conn:
            conn.execute(
                f"UPDATE pursuits SET {asignaciones} WHERE id = %s",  # noqa: S608 -- columnas fijadas por el test
                (*columnas.values(), self.id),
            )


def _abrir(user_id: int, org: int, licitacion_id: str = _LIC, **campos: Any) -> tuple[Any, bool]:
    return create_pursuit(
        user_id, PursuitCreate(licitacion_id=licitacion_id, organization_id=org, **campos)
    )


@pytest.fixture()
def pursuit(tmp_db: Any) -> Oportunidad:
    """Una oportunidad recién abierta en una organización compartida."""
    owner = crear_usuario("owner@example.test")
    org = int(OrganizationRepository().create_organization("Equipo", owner)["id"])
    sembrar_licitacion(_LIC, "Servicio SAP")
    return Oportunidad(owner, org, _abrir(owner, org)[0].id)


def test_personal_organization_is_idempotent(tmp_db):
    user_id = crear_usuario("personal@example.test")
    repo = OrganizationRepository()

    first = repo.ensure_personal_organization(user_id)

    assert first["role"] == "owner"
    assert repo.ensure_personal_organization(user_id)["id"] == first["id"]
    with connect() as conn:
        [count] = conn.execute(
            "SELECT COUNT(*) FROM organizations WHERE personal_owner_user_id = %s", (user_id,)
        ).fetchone()
    assert count == 1


def test_shared_members_see_the_same_pursuit(pursuit):
    member = crear_usuario("member@example.test")
    OrganizationRepository().add_membership(pursuit.org, member, "member")

    sembrar_licitacion("LIC-RULES-2", "Otra")
    _, created = _abrir(pursuit.owner, pursuit.org, "LIC-RULES-2", responsible_user_id=member)
    duplicate, duplicate_created = _abrir(member, pursuit.org)

    assert (created, duplicate_created) == (True, False)
    assert duplicate.id == pursuit.id
    assert list_pursuits(member, organization_id=pursuit.org).total == 2
    assert len(pursuit.ver().events) == 1


def test_responsible_must_be_an_active_member(pursuit):
    outsider = crear_usuario("outsider@example.test")

    with pytest.raises(OrganizationAccessError, match="miembro activo"):
        pursuit.mover(responsible_user_id=outsider)


def test_an_unchanged_patch_is_a_no_op_without_a_new_event(pursuit):
    before = pursuit.ver()
    after = pursuit.mover(status="identified")

    assert after.version == before.version
    assert len(after.events) == len(before.events) == 1


# ── Guardas ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("previos", "parche", "motivo"),
    [
        pytest.param(
            [*_CUALIFICADA, {"status": "go_no_go", "decision": "pending"}],
            {"status": "preparing"},
            "decisión go",
            id="preparar_exige_go",
        ),
        # Un no-go dejando la oportunidad en ``identified`` la abandonaría abierta.
        pytest.param([], _NO_GO, "no-go", id="no_go_cierra"),
        pytest.param(
            _PRESENTADA,
            {"status": "won", "outcome": "lost", "awarded_amount_eur": 100},
            "no coincide",
            id="resultado_contradictorio",
        ),
        pytest.param(
            [], {"status": "qualifying", "outcome": "won"}, "estado terminal", id="final_en_abierta"
        ),
        pytest.param(_PRESENTADA, {"status": "won"}, "importe adjudicado", id="ganar_sin_importe"),
    ],
)
def test_a_broken_rule_is_rejected(pursuit, previos, parche, motivo):
    pursuit.recorrer(previos)

    with pytest.raises(PursuitValidationError, match=motivo):
        pursuit.mover(**parche)


@pytest.mark.parametrize(
    ("previos", "parche", "salto"),
    [
        ([], {"status": "won", "awarded_amount_eur": 100}, "identified -> won"),
        ([], {"status": "preparing"}, "identified -> preparing"),
        # El atajo del GO no llega más allá: presentar es otro paso.
        ([], {"status": "submitted", **_GO}, "identified -> submitted"),
        ([{"status": "withdrawn", **_NO_GO}], {"status": "qualifying"}, "withdrawn -> qualifying"),
    ],
)
def test_a_jump_over_the_workflow_is_rejected(pursuit, previos, parche, salto):
    pursuit.recorrer(previos)

    with pytest.raises(PursuitTransitionError, match=salto):
        pursuit.mover(**parche)


def test_closing_requires_a_submitted_offer(pursuit):
    """El workflow sella ``submitted_at`` siempre: se corrompe la fila para probar la guarda."""
    pursuit.recorrer(_PRESENTADA)
    pursuit.forzar(submitted_at=None)

    with pytest.raises(PursuitValidationError, match="oferta presentada"):
        pursuit.mover(status="won", awarded_amount_eur=100)


@pytest.mark.parametrize(
    ("previos", "parche", "cierre"),
    [
        pytest.param([], {"status": "withdrawn", **_NO_GO}, ("withdrawn", "cancelled"), id="no_go"),
        pytest.param(
            [],
            {"outcome": "cancelled", "outcome_reason": "Cliente cancela"},
            ("withdrawn", "cancelled"),
            id="solo_resultado_cancelada",
        ),
        pytest.param(
            _PRESENTADA,
            {"outcome": "lost", "outcome_reason": "Precio", "outcome_reason_code": "precio"},
            ("lost", "lost"),
            id="solo_resultado_perdida",
        ),
        pytest.param(
            _PRESENTADA,
            {"status": "won", "outcome_reason": "Adjudicación pendiente de importe"},
            ("won", "won"),
            id="ganada_sin_importe_justificada",
        ),
    ],
)
def test_status_and_outcome_infer_each_other_when_closing(pursuit, previos, parche, cierre):
    pursuit.recorrer(previos)

    detail = pursuit.mover(**parche)

    assert (detail.status, detail.outcome) == cierre
    assert detail.closed_at is not None
    assert detail.outcome_reason_code == parche.get("outcome_reason_code")


def test_reverting_a_decision_to_pending_clears_its_timestamp(pursuit):
    pursuit.recorrer(_CON_GO)
    assert pursuit.ver().decision_at is not None

    assert pursuit.mover(decision="pending", decision_reason=None).decision_at is None


def test_a_go_decision_can_jump_straight_to_preparing(pursuit):
    """Decidir desde la agenda deja el mismo rastro que el camino largo."""
    detail = pursuit.mover(status="preparing", **_GO)

    assert (detail.status, detail.decision) == ("preparing", "go")
    assert detail.decision_at is not None
    # Por tipo y no por posición: entrar en preparación instancia la plantilla
    # de tareas, que puede dejar sus propios eventos detrás.
    cambios = [e.payload["changes"] for e in detail.events if e.event_type == "pursuit.updated"]
    assert cambios[-1]["status"] == {"from": "identified", "to": "preparing"}


def test_un_importe_ya_guardado_se_puede_corregir(pursuit):
    """El importe anterior va al historial, y la BD lo da como ``Decimal``."""
    pursuit.mover(offer_price_eur=900)
    detail = pursuit.mover(offer_price_eur=850.5)

    assert detail.offer_price_eur == 850.5
    cambios = [e.payload["changes"] for e in detail.events if e.event_type == "pursuit.updated"]
    assert {"offer_price_eur": {"from": 900, "to": 850.5}} in cambios


# ── La puntuación que se sella al abrir ──────────────────────────────────


@pytest.fixture()
def alcance(tmp_db: Any) -> tuple[int, int]:
    return crear_usuario_con_organizacion("owner@example.test")


def _publicar(estado: str = "PUB", dias: int = 20) -> None:
    limite = (hoy_peninsular() + timedelta(days=dias)).isoformat()
    sembrar_licitacion(_LIC, "Servicio SAP", estado=estado, fecha_limite=limite)


def _sellada(pursuit_id: int) -> tuple[int | None, str | None, dict[str, Any] | None]:
    with connect() as conn:
        score, banda, desglose = conn.execute(
            "SELECT score_al_abrir, banda_al_abrir, desglose_al_abrir FROM pursuits WHERE id = %s",
            (pursuit_id,),
        ).fetchone()
    return score, banda, desglose and json.loads(desglose)


def test_abrir_sin_puntuacion_la_sella_y_reabrir_no_vuelve_a_puntuar(alcance, monkeypatch):
    """CU-10: las entradas que no la mandan (ficha, API…) quedaban en NULL."""
    _publicar()
    owner, org = alcance
    pursuit, _ = _abrir(owner, org)

    del_radar = get_scoring(ScoringFilters(ids=[_LIC]), org, user_id=owner).opportunities[0]
    esperada = (del_radar.score, del_radar.band, del_radar.desglose)
    assert _sellada(pursuit.id) == esperada

    puntuar = MagicMock()
    monkeypatch.setattr("services.analytics.scoring.get_scoring", puntuar)
    assert _abrir(owner, org)[1] is False
    puntuar.assert_not_called()
    assert _sellada(pursuit.id) == esperada


def test_abrir_conserva_la_puntuacion_que_se_vio_en_pantalla(alcance):
    _publicar()
    pursuit, _ = _abrir(*alcance, score_al_abrir=99, banda_al_abrir="Caliente")
    assert _sellada(pursuit.id) == (99, "Caliente", None)


@pytest.mark.parametrize(("estado", "dias"), [("RES", 20), ("PUB", -1)])
def test_lo_que_el_radar_no_puntuaria_se_abre_sin_puntuacion(alcance, estado, dias):
    _publicar(estado, dias)
    pursuit, _ = _abrir(*alcance)
    assert _sellada(pursuit.id) == (None, None, None)


def test_si_falla_la_puntuacion_la_oportunidad_se_abre_igual(alcance, monkeypatch):
    _publicar()
    roto = MagicMock(side_effect=RuntimeError("señales no disponibles"))
    monkeypatch.setattr("services.analytics.scoring.get_scoring", roto)

    pursuit, created = _abrir(*alcance)

    roto.assert_called_once()
    assert created is True
    assert _sellada(pursuit.id) == (None, None, None)


# ── Fechas reales de presentación y cierre ───────────────────────────────


def _hace(dias: int) -> date:
    return hoy_peninsular() - timedelta(days=dias)


def test_a_result_recorded_late_counts_on_the_day_it_happened(pursuit):
    """CU-24: registrarla hoy no la mete en el trimestre de hoy."""
    pursuit.mover(status="preparing", **_GO)
    pursuit.mover(status="submitted", fecha_presentacion=_hace(300))
    pursuit.mover(status="won", awarded_amount_eur=900, fecha_cierre=_hace(200))

    detail = pursuit.ver()
    assert hoy_peninsular(detail.submitted_at) == _hace(300)
    assert hoy_peninsular(detail.closed_at) == _hace(200)

    # Y se corrige después de cerrada, dejando rastro de qué cambió.
    pursuit.mover(fecha_cierre=_hace(100))
    detail = pursuit.ver()
    assert hoy_peninsular(detail.closed_at) == _hace(100)
    cambio = detail.events[-1].payload["changes"]["closed_at"]
    assert cambio["from"].startswith(_hace(200).isoformat())
    assert cambio["to"].startswith(_hace(100).isoformat())


@pytest.mark.parametrize(
    ("previos", "campo", "hace_dias", "motivo"),
    [
        (_GANADA, "fecha_cierre", -1, "futura"),
        (_GANADA, "fecha_cierre", 400, "anterior a la presentación"),
        (_GANADA, "fecha_presentacion", -1, "futura"),
        ([], "fecha_cierre", 3, "oportunidad cerrada"),
        ([], "fecha_presentacion", 3, "oferta presentada"),
    ],
)
def test_impossible_dates_are_rejected(pursuit, previos, campo, hace_dias, motivo):
    pursuit.recorrer(previos)

    with pytest.raises(PursuitValidationError, match=motivo):
        pursuit.mover(**{campo: _hace(hace_dias)})


# ── Métricas ─────────────────────────────────────────────────────────────


def test_workflow_events_and_metrics(pursuit):
    pursuit.recorrer(_PRESENTADA)
    detail = pursuit.mover(status="won", awarded_amount_eur=950, clave="close-won-1")
    retried = pursuit.mover(status="won", awarded_amount_eur=950, clave="close-won-1")

    assert (detail.status, detail.outcome) == ("won", "won")
    assert retried.version == detail.version
    assert len(detail.events) == 6
    metrics = pursuit.metricas()
    assert metrics.pursuits_identified == 1
    assert metrics.pursuits_submitted == 1
    assert metrics.pursuits_won == 1
    assert metrics.win_rate == 1
    assert metrics.awarded_amount_eur == 950


def test_metrics_window_excludes_pursuits_outside_the_period(pursuit):
    """Un periodo naive se interpreta como UTC, no se rechaza."""
    pursuit.forzar(identified_at="2020-01-01T00:00:00+00:00")

    inside = pursuit.metricas(period_from=datetime(2019, 1, 1), period_to=datetime(2021, 1, 1))
    outside = pursuit.metricas(period_from=datetime(2026, 1, 1), period_to=datetime(2027, 1, 1))

    assert inside.pursuits_identified == 1
    assert outside.pursuits_identified == 0
    assert outside.win_rate is None
    assert outside.awarded_amount_eur == 0


def test_metrics_tell_apart_what_still_waits_for_a_decision(pursuit):
    """Con el Go dado y sin mover de estado, ya no espera la decisión de nadie."""

    def en_decision() -> tuple[int, int]:
        fase = next(
            e for e in pursuit.metricas().oportunidades_por_estado if e.estado == "go_no_go"
        )
        return fase.n, fase.sin_decidir

    pursuit.recorrer([*_CUALIFICADA, {"status": "go_no_go"}])
    assert en_decision() == (1, 1)

    pursuit.mover(**_GO)
    assert en_decision() == (1, 0)


@pytest.mark.parametrize(
    ("identified_at", "decision_at", "horas"),
    [
        ("2026-07-01T00:00:00+00:00", "2026-07-02T12:00:00+00:00", 36.0),
        # Una fila con fechas corruptas se omite del cálculo, no lo tumba.
        ("no-es-una-fecha", "tampoco", None),
    ],
)
def test_median_decision_time_is_reported_in_hours(pursuit, identified_at, decision_at, horas):
    pursuit.recorrer(_CON_GO)
    pursuit.forzar(identified_at=identified_at, decision_at=decision_at)

    metrics = pursuit.metricas()

    assert metrics.pursuits_identified == 1
    assert metrics.median_decision_time_hours == horas


# ── Repositorio: filtros y ledger ────────────────────────────────────────


def test_list_filters_by_status_and_responsible(pursuit):
    sembrar_licitacion("LIC-RULES-2", "Otra")
    second = Oportunidad(
        pursuit.owner, pursuit.org, _abrir(pursuit.owner, pursuit.org, "LIC-RULES-2")[0].id
    )
    second.recorrer(_CUALIFICADA)

    repo = PursuitRepository()
    qualifying, total_qualifying = repo.list_scoped(pursuit.org, status="qualifying")
    mine, _ = repo.list_scoped(pursuit.org, responsible_user_id=pursuit.owner)

    assert [row["id"] for row in qualifying] == [second.id]
    assert total_qualifying == 1
    assert {row["id"] for row in mine} == {pursuit.id, second.id}
    assert repo.list_scoped(pursuit.org, responsible_user_id=pursuit.owner + 999) == ([], 0)


def test_update_refuses_a_column_outside_the_allowlist(pursuit):
    with pytest.raises(ValueError, match="no permitidas"):
        PursuitRepository().update(
            organization_id=pursuit.org,
            pursuit_id=pursuit.id,
            actor_user_id=pursuit.owner,
            changes={"organization_id": 42},
            expected_version=1,
            event_payload={},
        )


def test_gdpr_export_returns_each_table_under_its_own_key(pursuit):
    """La conexión expone un solo cursor: con dos abiertos a la vez, ``pursuits``
    llevaba las filas de ``pursuit_events``."""
    exported = PursuitRepository().export_personal_data(pursuit.owner)

    assert [(r["id"], r["licitacion_id"]) for r in exported["pursuits"]] == [(pursuit.id, _LIC)]
    assert [(r["event_type"], r["actor_user_id"]) for r in exported["pursuit_events"]] == [
        ("pursuit.created", pursuit.owner)
    ]


def test_gdpr_anonymisation_keeps_the_ledger_intact(pursuit):
    repo = PursuitRepository()

    repo.anonymize_user_references(pursuit.owner)

    row = repo.get(pursuit.org, pursuit.id)
    assert row is not None
    assert row["responsible_user_id"] is None
    # El ledger es append-only: el actor histórico no se reescribe.
    assert repo.list_events(pursuit.org, pursuit.id)[0]["actor_user_id"] == pursuit.owner


@pytest.mark.parametrize(
    "sentencia",
    [
        "UPDATE pursuit_events SET event_type = 'tampered' WHERE pursuit_id = %s",
        "DELETE FROM pursuit_events WHERE pursuit_id = %s",
    ],
)
def test_pursuit_events_reject_update_and_delete(pursuit, sentencia):
    with (
        pytest.raises((psycopg.errors.DatabaseError, ValueError), match="append-only"),
        connect() as conn,
    ):
        conn.execute(sentencia, (pursuit.id,))


def test_a_corrupt_event_payload_degrades_to_an_empty_dict(pursuit):
    with connect() as conn:
        conn.execute(
            "INSERT INTO pursuit_events "
            "(pursuit_id, organization_id, event_type, actor_user_id, payload_json, created_at) "
            "VALUES (%s, %s, 'pursuit.updated', %s, '{no es json', '2099-07-30T11:00:00+00:00')",
            (pursuit.id, pursuit.org, pursuit.owner),
        )

    creado, corrupto = PursuitRepository().list_events(pursuit.org, pursuit.id)
    assert creado["payload"]["status"] == "identified"
    assert corrupto["payload"] == {}
