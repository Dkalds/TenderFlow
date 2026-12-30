"""Regresión de organizaciones, workflow, aislamiento y ledger de pursuits."""

from __future__ import annotations

import json
from datetime import timedelta

import psycopg.errors
import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from services.analytics.scoring import ScoringFilters, get_scoring
from services.organizations import OrganizationAccessError
from services.pursuits import (
    PursuitTransitionError,
    create_pursuit,
    list_pursuits,
    update_pursuit,
)
from services.pursuits_metricas import get_metrics
from shared.dates import hoy_peninsular
from shared.dto import PursuitCreate, PursuitUpdate


def _user(email: str) -> int:
    from db.users import create_user

    return create_user(email=email, password_hash="test-hash", display_name=email.split("@")[0])


def _licitacion(db_mod, id_externo: str = "LIC-PURSUIT-1") -> None:
    with db_mod.connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fecha_limite, fecha_extraccion) VALUES (%s, %s, %s, %s)",
            (id_externo, "Servicio SAP", "2026-12-01T12:00:00+00:00", "2026-07-30T10:00:00+00:00"),
        )


def _shared_team(db_mod) -> tuple[int, int, int, int]:
    owner = _user("owner@example.test")
    member = _user("member@example.test")
    outsider = _user("outsider@example.test")
    organization_repo = OrganizationRepository()
    organization = organization_repo.create_organization("Equipo", owner)
    organization_id = int(organization["id"])
    organization_repo.add_membership(organization_id, member, "member")
    _licitacion(db_mod)
    return owner, member, outsider, organization_id


def test_personal_organization_is_idempotent(tmp_db):
    _db_mod, _ = tmp_db
    user_id = _user("personal@example.test")
    repo = OrganizationRepository()

    first = repo.ensure_personal_organization(user_id)
    second = repo.ensure_personal_organization(user_id)

    assert first["id"] == second["id"]
    assert first["role"] == "owner"
    with _db_mod.connect_read() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM organizations WHERE personal_owner_user_id = %s",
            (user_id,),
        ).fetchone()
    assert count[0] == 1


def test_shared_members_see_same_pursuit_and_outsider_is_denied(tmp_db):
    db_mod, _ = tmp_db
    owner, member, outsider, organization_id = _shared_team(db_mod)

    created, was_created = create_pursuit(
        owner,
        PursuitCreate(
            licitacion_id="LIC-PURSUIT-1",
            organization_id=organization_id,
            responsible_user_id=member,
        ),
    )
    duplicate, duplicate_created = create_pursuit(
        member,
        PursuitCreate(
            licitacion_id="LIC-PURSUIT-1",
            organization_id=organization_id,
        ),
    )

    assert was_created is True
    assert duplicate_created is False
    assert duplicate.id == created.id
    assert list_pursuits(member, organization_id=organization_id).total == 1
    with pytest.raises(OrganizationAccessError):
        list_pursuits(outsider, organization_id=organization_id)
    assert len(PursuitRepository().list_events(organization_id, created.id)) == 1


def _al_abrir(db_mod, pursuit_id: int) -> tuple[int | None, str | None, str | None]:
    with db_mod.connect_read() as conn:
        return conn.execute(
            "SELECT score_al_abrir, banda_al_abrir, desglose_al_abrir FROM pursuits WHERE id = %s",
            (pursuit_id,),
        ).fetchone()


def _poner(db_mod, *, estado: str, dias: int) -> None:
    limite = (hoy_peninsular() + timedelta(days=dias)).isoformat()
    with db_mod.connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET estado = %s, fecha_limite = %s, importe = 250000 "
            "WHERE id_externo = 'LIC-PURSUIT-1'",
            (estado, limite),
        )


def test_abrir_sin_puntuacion_la_sella_en_el_servidor(tmp_db):
    """CU-10: las entradas que no la mandan (ficha, API…) quedaban en NULL."""
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    _poner(db_mod, estado="PUB", dias=20)

    pursuit, _ = create_pursuit(
        owner, PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id)
    )

    esperada = get_scoring(
        ScoringFilters(ids=["LIC-PURSUIT-1"]), organization_id, user_id=owner
    ).opportunities[0]
    score, banda, desglose = _al_abrir(db_mod, pursuit.id)
    assert (score, banda) == (esperada.score, esperada.band)
    assert json.loads(desglose) == esperada.desglose


def test_abrir_conserva_la_puntuacion_que_se_vio_en_pantalla(tmp_db):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    _poner(db_mod, estado="PUB", dias=20)

    pursuit, _ = create_pursuit(
        owner,
        PursuitCreate(
            licitacion_id="LIC-PURSUIT-1",
            organization_id=organization_id,
            score_al_abrir=99,
            banda_al_abrir="Caliente",
        ),
    )

    assert _al_abrir(db_mod, pursuit.id) == (99, "Caliente", None)


@pytest.mark.parametrize(("estado", "dias"), [("RES", 20), ("PUB", -1)])
def test_lo_que_el_radar_no_puntuaria_se_abre_sin_puntuacion(tmp_db, estado, dias):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    _poner(db_mod, estado=estado, dias=dias)

    pursuit, _ = create_pursuit(
        owner, PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id)
    )

    assert _al_abrir(db_mod, pursuit.id) == (None, None, None)


def test_reabrir_la_que_ya_existe_no_vuelve_a_puntuar(tmp_db, monkeypatch):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    _poner(db_mod, estado="PUB", dias=20)
    body = PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id)
    pursuit, _ = create_pursuit(owner, body)
    antes = _al_abrir(db_mod, pursuit.id)
    llamadas: list[object] = []
    monkeypatch.setattr(
        "services.analytics.scoring.get_scoring", lambda *a, **_k: llamadas.append(a)
    )

    _, created = create_pursuit(owner, body)

    assert created is False
    assert llamadas == []
    assert _al_abrir(db_mod, pursuit.id) == antes


def test_si_falla_la_puntuacion_la_oportunidad_se_abre_igual(tmp_db, monkeypatch):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    _poner(db_mod, estado="PUB", dias=20)

    def _roto(*_args, **_kwargs):
        raise RuntimeError("señales no disponibles")

    monkeypatch.setattr("services.analytics.scoring.get_scoring", _roto)
    pursuit, created = create_pursuit(
        owner, PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id)
    )

    assert created is True
    assert _al_abrir(db_mod, pursuit.id) == (None, None, None)


def test_workflow_events_and_metrics(tmp_db):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    pursuit, _ = create_pursuit(
        owner,
        PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id),
    )

    with pytest.raises(PursuitTransitionError):
        update_pursuit(
            owner,
            pursuit.id,
            PursuitUpdate(status="won", awarded_amount_eur=100),
            organization_id=organization_id,
        )

    detail = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="qualifying"),
        organization_id=organization_id,
    )
    detail = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="go_no_go", decision="go", decision_reason="Encaje estratégico"),
        organization_id=organization_id,
    )
    detail = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="preparing"),
        organization_id=organization_id,
    )
    detail = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="submitted", offer_price_eur=900),
        organization_id=organization_id,
    )
    detail = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="won", awarded_amount_eur=950),
        organization_id=organization_id,
        idempotency_key="close-won-1",
    )
    retried = update_pursuit(
        owner,
        pursuit.id,
        PursuitUpdate(status="won", awarded_amount_eur=950),
        organization_id=organization_id,
        idempotency_key="close-won-1",
    )

    assert detail.status == "won"
    assert detail.outcome == "won"
    assert retried.version == detail.version
    assert len(detail.events) == 6
    metrics = get_metrics(owner, organization_id=organization_id)
    assert metrics.pursuits_identified == 1
    assert metrics.pursuits_submitted == 1
    assert metrics.pursuits_won == 1
    assert metrics.win_rate == 1
    assert metrics.awarded_amount_eur == 950


def test_un_importe_ya_guardado_se_puede_corregir(tmp_db):
    """El importe anterior va al historial, y la BD lo da como ``Decimal``."""
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    pursuit, _ = create_pursuit(
        owner,
        PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id),
    )
    for precio in (900, 850.5):
        detail = update_pursuit(
            owner,
            pursuit.id,
            PursuitUpdate(offer_price_eur=precio),
            organization_id=organization_id,
        )

    assert detail.offer_price_eur == 850.5
    cambios = [e.payload["changes"] for e in detail.events if e.event_type == "pursuit.updated"]
    assert {"offer_price_eur": {"from": 900, "to": 850.5}} in cambios


def test_pursuit_events_reject_update_and_delete(tmp_db):
    db_mod, _ = tmp_db
    owner, _member, _outsider, organization_id = _shared_team(db_mod)
    pursuit, _ = create_pursuit(
        owner,
        PursuitCreate(licitacion_id="LIC-PURSUIT-1", organization_id=organization_id),
    )

    with pytest.raises((psycopg.errors.DatabaseError, ValueError), match="append-only"):
        with db_mod.connect() as conn:
            conn.execute(
                "UPDATE pursuit_events SET event_type = 'tampered' WHERE pursuit_id = %s",
                (pursuit.id,),
            )
    with pytest.raises((psycopg.errors.DatabaseError, ValueError), match="append-only"):
        with db_mod.connect() as conn:
            conn.execute("DELETE FROM pursuit_events WHERE pursuit_id = %s", (pursuit.id,))
