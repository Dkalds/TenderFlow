"""Lo que deja quien sale de una organización, contra Postgres.

`tests/test_unit_organizations_baja_y_cuotas.py` fija qué SQL se emite; aquí, que
las filas quedan como se espera.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.password_reset import (
    consume_reset_token,
    create_reset_token_for_email,
    create_reset_token_for_user,
)
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.user_profiles import get_user_profile, upsert_user_profile
from db.repositories.webhooks import WebhookRepository
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario

_HOY = "2026-11-01"


@pytest.fixture()
def equipo(tmp_db):
    """Una organización con un owner y un miembro que ha dejado cosas creadas."""
    repo = OrganizationRepository()
    owner = crear_usuario("baja-owner@example.test")
    miembro = crear_usuario("baja-miembro@example.test")
    organization_id = int(repo.create_organization("Equipo de baja", owner)["id"])
    repo.add_membership(organization_id, miembro, "admin")

    def webhook(autor: int) -> int:
        return WebhookRepository().create(
            name=f"de-{autor}",
            url=f"https://hooks.example.com/{autor}",
            event_types=["*"],
            organization_id=organization_id,
            created_by=autor,
        )[0]

    repo.create_invitation(
        organization_id,
        "alias@example.test",
        "admin",
        token_hash="a" * 64,  # pragma: allowlist secret
        invited_by_user_id=miembro,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    upsert_user_profile(
        {"weights": {"encaje": 3}}, organization_id, "organization", user_id=miembro
    )
    return {
        "repo": repo,
        "owner": owner,
        "miembro": miembro,
        "organization_id": organization_id,
        "webhook_miembro": webhook(miembro),
        "webhook_owner": webhook(owner),
    }


def _webhook_activo(webhook_id: int) -> bool:
    with connect() as c:
        fila = c.execute("SELECT active FROM webhooks WHERE id = %s", (webhook_id,)).fetchone()
    return bool(fila and fila[0])


def _cambiar_rol(equipo: dict, rol: str, **campos: str) -> None:
    equipo["repo"].add_membership(
        equipo["organization_id"],
        equipo["miembro"],
        rol,
        invited_by_user_id=equipo["owner"],
        **campos,
    )


@pytest.mark.parametrize(
    ("cambio", "conserva_el_perfil"),
    [
        pytest.param(
            lambda e: e["repo"].salir(e["organization_id"], e["miembro"]), False, id="se-va"
        ),
        pytest.param(
            lambda e: _cambiar_rol(e, "admin", status="revoked"), False, id="lo-retira-un-admin"
        ),
        # Webhooks e invitaciones solo los crea owner/admin; compartir el perfil, cualquiera.
        pytest.param(lambda e: _cambiar_rol(e, "member"), True, id="pasa-a-member"),
    ],
)
def test_quien_deja_de_ser_gestor_no_conserva_lo_que_lo_exige(equipo, cambio, conserva_el_perfil):
    organization_id = equipo["organization_id"]

    cambio(equipo)

    assert not _webhook_activo(equipo["webhook_miembro"])
    assert _webhook_activo(equipo["webhook_owner"]), "el webhook de otro no se toca"
    assert equipo["repo"].list_invitations(organization_id) == []
    perfil = get_user_profile(organization_id, user_id=equipo["owner"])
    assert (perfil is not None) is conserva_el_perfil


def test_repetir_el_rol_de_admin_no_retira_nada(equipo):
    _cambiar_rol(equipo, "admin")

    assert _webhook_activo(equipo["webhook_miembro"])
    assert len(equipo["repo"].list_invitations(equipo["organization_id"])) == 1


def test_la_tarea_de_quien_salio_vence_sin_destinatario(equipo):
    organization_id = equipo["organization_id"]
    sembrar_licitacion("BAJA-1", "Expediente")
    with connect() as c:
        pursuit_id = int(
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, "
                " status, created_at, updated_at, version) "
                "VALUES (%s, 'BAJA-1', %s, 'identified', '2026-09-01', '2026-09-01', 1) "
                "RETURNING id",
                (organization_id, equipo["owner"]),
            ).fetchone()[0]
        )
    tareas = PursuitTasksRepository()
    tareas.create(
        pursuit_id=pursuit_id,
        organization_id=organization_id,
        titulo="Pedir el pliego",
        responsable_user_id=equipo["miembro"],
        vence=_HOY,
    )

    assert tareas.vencen_en(fecha=_HOY)[0]["responsable_user_id"] == equipo["miembro"]

    assert equipo["repo"].salir(organization_id, equipo["miembro"]) is True

    assert tareas.vencen_en(fecha=_HOY)[0]["responsable_user_id"] is None


def test_un_aviso_de_cuenta_sin_verificar_no_gasta_el_enlace_vigente_del_titular(tmp_db):
    """Repetir el alta no mata el enlace de recuperación que el titular pidió."""
    user_id = crear_usuario("titular-reset@example.test")
    futuro = "2999-01-01T00:00:00+00:00"
    assert create_reset_token_for_email("titular-reset@example.test", "1" * 64, futuro)

    assert create_reset_token_for_user(user_id, "2" * 64, futuro)

    assert consume_reset_token("1" * 64, "hash-nuevo") == user_id
