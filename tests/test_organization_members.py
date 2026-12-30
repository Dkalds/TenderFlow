"""Alta de miembros de organización por correo y protección del owner."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import pytest

from db.repositories.organizations import OrganizationRepository
from services.organizations import (
    OrganizationMemberNotFoundError,
    OrganizationPermissionError,
    add_member_by_email,
    upsert_membership,
)
from shared.dto import OrganizationMembershipUpsert
from tests.recorridos import exigir
from tests.usuarios import (
    autenticado_como,
    crear_usuario,
    crear_usuario_con_organizacion,
    principal_de_sesion,
)

_REPO = OrganizationRepository()
_NUEVA = "nueva@example.com"  # la ruta rechaza los dominios reservados


class Equipo(NamedTuple):
    owner: int
    nueva: int
    org: int


def _equipo() -> Equipo:
    """Una organización con su propietaria y una usuaria que aún no es miembro."""
    owner = crear_usuario("owner@example.test")
    nueva = crear_usuario(_NUEVA, "Nueva Persona")
    return Equipo(owner, nueva, int(_REPO.create_organization("Equipo", owner)["id"]))


@pytest.fixture()
def equipo(tmp_db) -> Equipo:
    return _equipo()


@pytest.fixture()
def equipo_api(client) -> Equipo:
    return _equipo()


def _cambio(user_id: int, role: str) -> OrganizationMembershipUpsert:
    return OrganizationMembershipUpsert(user_id=user_id, role=role, status="active")


def test_el_alta_por_correo_no_distingue_mayusculas(equipo):
    alta = add_member_by_email(equipo.owner, equipo.org, "Nueva@Example.COM", "member")
    assert (alta.user_id, alta.role, alta.status) == (equipo.nueva, "member", "active")
    assert (alta.display_name, alta.email) == ("Nueva Persona", _NUEVA)


def test_un_correo_sin_cuenta_no_se_da_de_alta(equipo):
    with pytest.raises(OrganizationMemberNotFoundError):
        add_member_by_email(equipo.owner, equipo.org, "no-existe@example.test", "member")


def test_un_viewer_no_da_de_alta_a_nadie(equipo):
    viewer = crear_usuario("viewer@example.test")
    _REPO.add_membership(equipo.org, viewer, "viewer")

    with pytest.raises(OrganizationPermissionError):
        add_member_by_email(viewer, equipo.org, _NUEVA, "member")

    assert _REPO.get_active_membership(equipo.org, equipo.nueva) is None


def test_el_owner_no_se_puede_degradar_ni_a_si_mismo(equipo):
    with pytest.raises(OrganizationPermissionError):
        add_member_by_email(equipo.owner, equipo.org, "owner@example.test", "admin")
    with pytest.raises(OrganizationPermissionError):
        upsert_membership(equipo.owner, equipo.org, _cambio(equipo.owner, "member"))


def test_se_cambia_el_rol_de_quien_no_es_owner(equipo):
    _REPO.add_membership(equipo.org, equipo.nueva, "member")
    assert upsert_membership(equipo.owner, equipo.org, _cambio(equipo.nueva, "admin")).role == (
        "admin"
    )


def test_un_user_id_inexistente_es_not_found(equipo):
    """Sin la comprobación, el INSERT reventaba con ``ForeignKeyViolation``: un 500."""
    with pytest.raises(OrganizationMemberNotFoundError):
        upsert_membership(equipo.owner, equipo.org, _cambio(equipo.owner + 10_000, "member"))


def test_no_se_anade_a_nadie_a_una_organizacion_personal(equipo):
    personal = int(_REPO.ensure_personal_organization(equipo.owner)["id"])
    with pytest.raises(OrganizationPermissionError, match="personal"):
        add_member_by_email(equipo.owner, personal, _NUEVA, "member")


def test_salir_conserva_la_membresia_revocada(equipo, db):
    """Un comentario firmado por alguien que ya no está sigue siendo suyo: la fila no se borra."""
    _REPO.add_membership(equipo.org, equipo.nueva, "member")

    assert _REPO.salir(equipo.org, equipo.nueva) is True

    with db.connect() as c:
        filas = c.execute(
            "SELECT role, status FROM organization_memberships "
            "WHERE organization_id = %s AND user_id = %s",
            (equipo.org, equipo.nueva),
        ).fetchall()
    assert [tuple(f) for f in filas] == [("member", "revoked")]


def test_la_personal_sin_membresia_se_repara_como_owner(db):
    user_id, personal = crear_usuario_con_organizacion("personal-rota@example.test")
    with db.connect() as c:
        c.execute("DELETE FROM organization_memberships WHERE user_id = %s", (user_id,))

    reparada = _REPO.ensure_personal_organization(user_id)

    assert (reparada["id"], reparada["role"]) == (personal, "owner")


def test_una_membresia_revocada_de_la_personal_no_se_reactiva_sola(db):
    """`ensure_personal_organization` corre en cada petición sin organización: si la
    reactivara, devolvería el acceso a quien se le quitó."""
    user_id, _ = crear_usuario_con_organizacion("personal-revocada@example.test")
    with db.connect() as c:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s",
            (user_id,),
        )

    with pytest.raises(RuntimeError, match="sin membresía"):
        _REPO.ensure_personal_organization(user_id)


def test_el_alta_directa_cuenta_en_la_cuota_y_el_canje_no_cuenta_dos_veces(equipo):
    canjea = crear_usuario("canjea@example.test")
    ayer = datetime.now(UTC) - timedelta(days=1)
    assert _REPO.contar_invitaciones_desde(equipo.owner, ayer) == 0

    add_member_by_email(equipo.owner, equipo.org, _NUEVA, "member")
    assert _REPO.contar_invitaciones_desde(equipo.owner, ayer) == 1

    # Una invitación canjeada es una sola emisión, no dos.
    _REPO.create_invitation(
        equipo.org,
        "canjea@example.test",
        "member",
        token_hash="h-cuota",
        invited_by_user_id=equipo.owner,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    assert _REPO.accept_invitations_for_email("canjea@example.test", canjea)
    assert _REPO.contar_invitaciones_desde(equipo.owner, ayer) == 2


def test_la_api_da_de_alta_o_invita_y_lista_a_los_miembros(client, equipo_api):
    url = f"/api/v1/organizations/{equipo_api.org}/members"
    with autenticado_como(principal_de_sesion(equipo_api.owner)):
        alta = exigir(client.post(url, json={"email": _NUEVA, "role": "member"}), 201)
        assert (alta["role"], alta["email"]) == ("member", _NUEVA)
        assert alta["display_name"] == "Nueva Persona"

        # Sin cuenta se crea una invitación: el flujo, en test_s1_invitaciones.py.
        sin_cuenta = {"email": "sin-cuenta@example.com", "role": "member"}
        assert exigir(client.post(url, json=sin_cuenta), 201)["status"] == "invited"

        assert _NUEVA in {fila["email"] for fila in exigir(client.get(url))}


def test_la_api_no_deja_dar_de_alta_a_quien_no_es_miembro(client, equipo_api):
    url = f"/api/v1/organizations/{equipo_api.org}/members"
    with autenticado_como(principal_de_sesion(crear_usuario("ajena@example.test"))):
        exigir(client.post(url, json={"email": _NUEVA, "role": "member"}), 403)
