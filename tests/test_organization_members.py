"""Alta de miembros de organización por correo y protección del owner."""

from __future__ import annotations

import pytest

from api.routes.dual_auth import require_any_auth
from db.repositories.organizations import OrganizationRepository
from services.organizations import (
    OrganizationMemberNotFoundError,
    OrganizationPermissionError,
    add_member_by_email,
    upsert_membership,
)
from shared.dto import OrganizationMembershipUpsert


def _user(email: str, *, display_name: str | None = None) -> int:
    from db.users import create_user

    return create_user(
        email=email,
        password_hash="test-hash",  # pragma: allowlist secret
        display_name=display_name,
    )


def test_add_member_by_email_enrolls_existing_active_user(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-email@example.test")
    target = _user("new-member@example.test", display_name="Nueva Persona")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo por correo", owner)["id"])

    result = add_member_by_email(owner, organization_id, "New-Member@Example.TEST", "member")

    assert result.user_id == target
    assert result.role == "member"
    assert result.status == "active"
    assert result.display_name == "Nueva Persona"
    assert result.email == "new-member@example.test"


def test_add_member_by_email_rejects_unknown_email(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-unknown@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo sin match", owner)["id"])

    with pytest.raises(OrganizationMemberNotFoundError):
        add_member_by_email(owner, organization_id, "no-existe@example.test", "member")


def test_add_member_by_email_requires_owner_or_admin(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-viewer@example.test")
    viewer = _user("viewer-caller@example.test")
    target = _user("target-viewer-call@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo con viewer", owner)["id"])
    organizations.add_membership(organization_id, viewer, "viewer")

    with pytest.raises(OrganizationPermissionError):
        add_member_by_email(viewer, organization_id, "target-viewer-call@example.test", "member")

    # El objetivo nunca se incorporó: el rechazo ocurrió antes de tocar la BD.
    assert organizations.get_active_membership(organization_id, target) is None


def test_add_member_by_email_cannot_touch_an_existing_owner_row(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-self@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo owner", owner)["id"])

    # El propio owner intenta "re-añadirse" con un rol distinto vía correo.
    with pytest.raises(OrganizationPermissionError):
        add_member_by_email(owner, organization_id, "owner-self@example.test", "admin")


def test_upsert_membership_cannot_demote_owner(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-demote@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo demote", owner)["id"])

    with pytest.raises(OrganizationPermissionError):
        upsert_membership(
            owner,
            organization_id,
            OrganizationMembershipUpsert(user_id=owner, role="member", status="active"),
        )


def test_upsert_membership_can_change_role_of_a_non_owner_member(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-promote@example.test")
    member = _user("member-promote@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo promote", owner)["id"])
    organizations.add_membership(organization_id, member, "member")

    result = upsert_membership(
        owner,
        organization_id,
        OrganizationMembershipUpsert(user_id=member, role="admin", status="active"),
    )

    assert result.role == "admin"


def test_upsert_membership_de_un_user_id_inexistente_es_not_found(tmp_db):
    """El fuzzing de contrato lo encontró: sin la comprobación, el INSERT
    reventaba con ``ForeignKeyViolation`` y la ruta devolvía 500."""
    _db_mod, _ = tmp_db
    owner = _user("owner-fantasma@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo fantasma", owner)["id"])

    with pytest.raises(OrganizationMemberNotFoundError):
        upsert_membership(
            owner,
            organization_id,
            OrganizationMembershipUpsert(user_id=owner + 10_000, role="member", status="active"),
        )


def _seed_api(api_db) -> tuple[int, int]:
    owner = _user("api-owner@example.com", display_name="Owner API")
    _user("api-invitee@example.com", display_name="Invitada API")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo API", owner)["id"])
    return owner, organization_id


def test_post_organization_member_api_contract(client, api_db):
    from api.app import app

    owner, organization_id = _seed_api(api_db)
    app.dependency_overrides[require_any_auth] = lambda: {
        "user_id": owner,
        "auth_method": "session",
        "user_key": "org-members-test",
    }
    try:
        created = client.post(
            f"/api/v1/organizations/{organization_id}/members",
            json={"email": "api-invitee@example.com", "role": "member"},
        )
        assert created.status_code == 201
        body = created.json()
        assert body["role"] == "member"
        assert body["email"] == "api-invitee@example.com"
        assert body["display_name"] == "Invitada API"

        # Un correo sin cuenta ya no es 404: desde S1.1 se crea una invitación
        # pendiente y se le manda un enlace firmado (plan 2026-09 v2, §5 S1.1).
        # El detalle del flujo vive en tests/test_s1_invitaciones.py.
        invitado = client.post(
            f"/api/v1/organizations/{organization_id}/members",
            json={"email": "sin-cuenta@example.com", "role": "member"},
        )
        assert invitado.status_code == 201
        assert invitado.json()["status"] == "invited"

        listed = client.get(f"/api/v1/organizations/{organization_id}/members")
        assert listed.status_code == 200
        emails = {row["email"] for row in listed.json()}
        assert "api-invitee@example.com" in emails
    finally:
        app.dependency_overrides.pop(require_any_auth, None)


def test_post_organization_member_api_forbidden_for_non_admin(client, api_db):
    from api.app import app

    _owner, organization_id = _seed_api(api_db)
    outsider = _user("api-outsider@example.com")
    app.dependency_overrides[require_any_auth] = lambda: {
        "user_id": outsider,
        "auth_method": "session",
        "user_key": "org-members-outsider-test",
    }
    try:
        response = client.post(
            f"/api/v1/organizations/{organization_id}/members",
            json={"email": "api-invitee@example.com", "role": "member"},
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(require_any_auth, None)


def test_el_alta_directa_cuenta_en_la_cuota_y_el_canje_no_cuenta_dos_veces(tmp_db):
    from datetime import UTC, datetime, timedelta

    _db_mod, _ = tmp_db
    owner = _user("owner-cuota@example.test")
    _user("alta-directa@example.test")
    canjea = _user("canjea@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo cuota", owner)["id"])
    ayer = datetime.now(UTC) - timedelta(days=1)
    assert organizations.contar_invitaciones_desde(owner, ayer) == 0

    add_member_by_email(owner, organization_id, "alta-directa@example.test", "member")
    assert organizations.contar_invitaciones_desde(owner, ayer) == 1

    # Una invitación canjeada es una sola emisión, no dos.
    organizations.create_invitation(
        organization_id,
        "canjea@example.test",
        "member",
        token_hash="h-cuota",
        invited_by_user_id=owner,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    assert organizations.accept_invitations_for_email("canjea@example.test", canjea)
    assert organizations.contar_invitaciones_desde(owner, ayer) == 2


def test_add_member_by_email_rejects_a_personal_organization(tmp_db):
    _db_mod, _ = tmp_db
    owner = _user("owner-personal@example.test")
    _user("intrusa@example.test")
    organizations = OrganizationRepository()
    personal_id = int(organizations.ensure_personal_organization(owner)["id"])

    with pytest.raises(OrganizationPermissionError, match="personal"):
        add_member_by_email(owner, personal_id, "intrusa@example.test", "member")


def test_salir_conserva_la_membresia_revocada(tmp_db):
    """Un comentario firmado por alguien que ya no está sigue siendo suyo: la fila no se borra."""
    db_mod, _ = tmp_db
    owner = _user("owner-salida@example.test")
    miembro = _user("sale@example.test")
    organizations = OrganizationRepository()
    organization_id = int(organizations.create_organization("Equipo salida", owner)["id"])
    organizations.add_membership(organization_id, miembro, "member")

    assert organizations.salir(organization_id, miembro) is True

    with db_mod.connect() as c:
        filas = c.execute(
            "SELECT role, status FROM organization_memberships "
            "WHERE organization_id = %s AND user_id = %s",
            (organization_id, miembro),
        ).fetchall()
    assert [tuple(f) for f in filas] == [("member", "revoked")]


def test_la_personal_sin_membresia_se_repara_como_owner(tmp_db):
    db_mod, _ = tmp_db
    user_id = _user("personal-rota@example.test")
    organizations = OrganizationRepository()
    personal_id = organizations.ensure_personal_organization(user_id)["id"]
    with db_mod.connect() as c:
        c.execute("DELETE FROM organization_memberships WHERE user_id = %s", (user_id,))

    reparada = organizations.ensure_personal_organization(user_id)

    assert (reparada["id"], reparada["role"]) == (personal_id, "owner")


def test_una_membresia_revocada_de_la_personal_no_se_reactiva_sola(tmp_db):
    """`ensure_personal_organization` corre en cada petición sin organización: si la
    reactivara, devolvería el acceso a quien se le quitó."""
    db_mod, _ = tmp_db
    user_id = _user("personal-revocada@example.test")
    organizations = OrganizationRepository()
    organizations.ensure_personal_organization(user_id)
    with db_mod.connect() as c:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s",
            (user_id,),
        )

    with pytest.raises(RuntimeError, match="sin membresía"):
        organizations.ensure_personal_organization(user_id)
