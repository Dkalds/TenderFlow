"""Invitaciones a correos sin cuenta: siete días, un solo uso y solo owner/admin."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.organizations import OrganizationRepository
from services import organizations as svc
from tests.recorridos import exigir
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_INVITADA = "invitada@example.test"


def test_el_token_lleva_firma_con_kid_y_se_verifica():
    token, digest = svc._issue_invitation_token()

    assert svc._invitation_signature_valid(token)
    assert digest == svc._invitation_token_hash(token)
    # `{nonce}.{kid}.{sig}`: sin el kid no sobreviviría a una rotación de clave.
    assert token.count(".") >= 2


@pytest.mark.parametrize(
    "manipular",
    [lambda t: t.replace(".", "x.", 1), lambda _t: "sin-separador", lambda _t: ""],
    ids=["nonce-cambiado", "sin-separador", "vacio"],
)
def test_un_token_manipulado_no_verifica(manipular: Callable[[str], str]):
    token, _ = svc._issue_invitation_token()
    assert not svc._invitation_signature_valid(manipular(token))


@pytest.mark.parametrize(
    ("caduca_en", "marca", "esperado"),
    [
        (timedelta(days=1), None, "invited"),
        (timedelta(seconds=-1), None, "expired"),
        (timedelta(days=1), "revoked_at", "revoked"),
        (timedelta(days=-9), "accepted_at", "accepted"),
    ],
)
def test_el_estado_se_deriva_de_las_marcas_de_tiempo(caduca_en, marca, esperado):
    """``expired`` no se persiste: se calcula al mostrarlo."""
    ahora = datetime.now(UTC)
    fila = {"expires_at": ahora + caduca_en} | ({marca: ahora} if marca else {})
    assert svc._invitation_status(fila) == esperado


@pytest.fixture()
def correos(monkeypatch) -> list[dict[str, str]]:
    """Los envíos, con el token bruto: en la BD solo vive su SHA-256."""
    enviados: list[dict[str, str]] = []

    def _fake(email: str, organization_name: str, token: str) -> bool:
        enviados.append({"email": email, "organization": organization_name, "token": token})
        return True

    monkeypatch.setattr(svc, "_send_invitation_email", _fake)
    return enviados


@pytest.fixture()
def equipo(tmp_db, correos) -> tuple[int, int]:
    """``(owner, organization_id)`` de un equipo: en la personal no se invita a nadie."""
    owner = crear_usuario("owner@example.test")
    return owner, int(OrganizationRepository().create_organization("Equipo", owner)["id"])


@pytest.fixture()
def invitacion(equipo):
    """Una invitación pendiente, como ``member``, para ``_INVITADA``."""
    return svc.invite_member_by_email(*equipo, _INVITADA, "member")


def _token_vigente(token: str) -> bool:
    return bool(svc._repo.get_pending_invitation_by_token(svc._invitation_token_hash(token)))


def test_invitar_a_un_correo_sin_cuenta_crea_la_fila_pendiente(equipo, correos):
    resultado = svc.invite_member_by_email(*equipo, "Sin-Cuenta@Example.TEST", "member")

    assert resultado.status == "invited"
    assert resultado.email == "sin-cuenta@example.test"
    assert resultado.role == "member"
    assert resultado.invited_by_user_id == equipo[0]
    restante = resultado.expires_at - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < restante <= timedelta(days=7)
    assert correos[0]["email"] == "Sin-Cuenta@Example.TEST"


def test_invitar_a_un_correo_con_cuenta_da_de_alta_en_el_acto(equipo, correos):
    existente = crear_usuario("ya-registrada@example.test", "Ya Registrada")

    resultado = svc.invite_member_by_email(*equipo, "ya-registrada@example.test", "member")

    assert resultado.status == "active"
    assert resultado.user_id == existente
    assert correos == []


def test_un_member_no_puede_invitar(equipo, correos):
    _, organization_id = equipo
    miembro = crear_usuario("miembro@example.test")
    OrganizationRepository().add_membership(organization_id, miembro, "member")

    with pytest.raises(svc.OrganizationPermissionError):
        svc.invite_member_by_email(miembro, organization_id, "otra@example.test", "member")

    assert OrganizationRepository().list_invitations(organization_id) == []
    assert correos == []


def test_reinvitar_al_mismo_correo_sustituye_la_pendiente(equipo, correos):
    """Sin esto, el índice único parcial haría fallar el segundo intento."""
    primera = svc.create_invitation(*equipo, "repe@example.test", "member")
    segunda = svc.create_invitation(*equipo, "repe@example.test", "viewer")

    pendientes = OrganizationRepository().list_invitations(equipo[1])
    assert [fila["id"] for fila in pendientes] == [segunda.id]
    assert segunda.id != primera.id
    assert not _token_vigente(correos[0]["token"])


def test_al_registrarse_con_ese_correo_la_membresia_pasa_a_active(equipo):
    _, organization_id = equipo
    svc.invite_member_by_email(*equipo, "nueva@example.test", "viewer")
    nueva = crear_usuario("nueva@example.test")

    assert svc.accept_invitations_for_email(nueva, "Nueva@example.test") == 1

    membresia = OrganizationRepository().get_active_membership(organization_id, nueva)
    assert membresia is not None
    assert membresia["role"] == "viewer"
    assert organization_id in [org.id for org in svc.list_organizations(nueva)]


def test_la_invitacion_es_de_un_solo_uso(invitacion, correos):
    invitada = crear_usuario(_INVITADA)
    token = correos[0]["token"]

    svc.accept_invitation_token(invitada, _INVITADA, token)

    with pytest.raises(svc.OrganizationInvitationNotFoundError):
        svc.accept_invitation_token(invitada, _INVITADA, token)


@pytest.mark.parametrize("motivo", ["caducada", "revocada"])
def test_una_invitacion_caducada_o_revocada_no_se_puede_canjear(
    equipo, invitacion, correos, motivo
):
    invitada = crear_usuario(_INVITADA)
    if motivo == "revocada":
        svc.revoke_invitation(*equipo, invitacion.id)
        # Revocar dos veces no es idempotente en silencio: la segunda avisa.
        with pytest.raises(svc.OrganizationInvitationNotFoundError):
            svc.revoke_invitation(*equipo, invitacion.id)
    else:
        with connect() as conn:
            conn.execute(
                "UPDATE organization_invitations SET expires_at = %s WHERE id = %s",
                (datetime.now(UTC) - timedelta(seconds=1), invitacion.id),
            )

    with pytest.raises(svc.OrganizationInvitationNotFoundError):
        svc.accept_invitation_token(invitada, _INVITADA, correos[0]["token"])
    assert svc.accept_invitations_for_email(invitada, _INVITADA) == 0


@pytest.mark.parametrize(
    "cambio",
    [
        "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s",
        "UPDATE organization_memberships SET role = 'member' WHERE user_id = %s",
        "DELETE FROM organization_memberships WHERE user_id = %s",
        "UPDATE users SET deactivated_at = now()::text WHERE id = %s",
    ],
    ids=["salio", "ya-no-gestiona", "sin-membresia", "cuenta-cerrada"],
)
def test_la_invitacion_de_quien_ya_no_gestiona_el_equipo_no_se_canjea(
    equipo, invitacion, correos, cambio
):
    """Se mira al canjear: una fila que ninguna baja anuló tampoco da entrada."""
    owner, organization_id = equipo
    invitada = crear_usuario(_INVITADA)
    with connect() as conn:
        conn.execute(cambio, (owner,))

    with pytest.raises(svc.OrganizationInvitationNotFoundError):
        svc.accept_invitation_token(invitada, _INVITADA, correos[0]["token"])
    assert OrganizationRepository().accept_invitation_by_id(invitacion.id, invitada) == []
    assert svc.accept_invitations_for_email(invitada, _INVITADA) == 0
    assert OrganizationRepository().get_active_membership(organization_id, invitada) is None


def test_la_lista_dice_que_ya_no_vale_y_otro_gestor_la_reenvia(equipo, correos):
    """La lista y el canje aplican la misma regla: lo que no abre no sale pendiente."""
    admin = crear_usuario("admin@example.test")
    OrganizationRepository().add_membership(equipo[1], admin, "admin")
    invitacion = svc.invite_member_by_email(admin, equipo[1], _INVITADA, "member")
    assert [i.status for i in svc.list_invitations(*equipo)] == ["invited"]

    # Por SQL: el cambio de rol normal la anula, y entonces ya no sale en la lista.
    with connect() as conn:
        conn.execute(
            "UPDATE organization_memberships SET role = 'member' WHERE user_id = %s", (admin,)
        )
    assert [i.status for i in svc.list_invitations(*equipo)] == ["expired"]

    svc.resend_invitation(*equipo, invitacion.id)
    assert [i.status for i in svc.list_invitations(*equipo)] == ["invited"]


def test_la_invitacion_de_un_admin_en_activo_se_canjea(equipo, correos):
    admin = crear_usuario("admin@example.test")
    OrganizationRepository().add_membership(equipo[1], admin, "admin")
    svc.invite_member_by_email(admin, equipo[1], _INVITADA, "member")

    invitada = crear_usuario(_INVITADA)
    assert svc.accept_invitation_token(invitada, _INVITADA, correos[0]["token"]).id == equipo[1]


def test_el_token_solo_vale_para_el_correo_al_que_se_envio(equipo, invitacion, correos):
    intrusa = crear_usuario("intrusa@example.test")

    with pytest.raises(svc.OrganizationPermissionError):
        svc.accept_invitation_token(intrusa, "intrusa@example.test", correos[0]["token"])

    assert OrganizationRepository().get_active_membership(equipo[1], intrusa) is None


def test_reenviar_emite_un_token_nuevo_e_invalida_el_anterior(equipo, invitacion, correos):
    invitada = crear_usuario(_INVITADA)

    svc.resend_invitation(*equipo, invitacion.id)

    viejo, nuevo = (correo["token"] for correo in correos)
    assert viejo != nuevo
    with pytest.raises(svc.OrganizationInvitationNotFoundError):
        svc.accept_invitation_token(invitada, _INVITADA, viejo)
    assert svc.accept_invitation_token(invitada, _INVITADA, nuevo).id == equipo[1]


@pytest.mark.parametrize("salio", [True, False])
def test_invitar_y_reenviar_dicen_si_el_correo_salio(equipo, monkeypatch, salio):
    """La invitación existe igual: lo que cambia es si hay que volver a enviarla."""
    monkeypatch.setattr(svc, "_send_invitation_email", lambda *_: salio)

    invitacion = svc.invite_member_by_email(*equipo, _INVITADA, "member")
    assert invitacion.email_sent is salio
    assert svc.resend_invitation(*equipo, invitacion.id).email_sent is salio

    # El listado no lo sabe, y no lo da por enviado.
    [listada] = svc.list_invitations(*equipo)
    assert listada.status == "invited"
    assert listada.email_sent is None


@pytest.mark.parametrize("cierre", ["revocada", "aceptada"])
def test_una_invitacion_cerrada_no_se_puede_reenviar(equipo, invitacion, correos, cierre):
    """Reenviarla la resucitaría con un token nuevo."""
    if cierre == "revocada":
        svc.revoke_invitation(*equipo, invitacion.id)
    else:
        svc.accept_invitations_for_email(crear_usuario(_INVITADA), _INVITADA)

    with pytest.raises(svc.OrganizationInvitationNotFoundError):
        svc.resend_invitation(*equipo, invitacion.id)

    assert len(correos) == 1
    assert OrganizationRepository().list_invitations(equipo[1]) == []


def test_aceptar_no_degrada_al_owner(equipo):
    owner, organization_id = equipo
    svc.create_invitation(*equipo, "owner@example.test", "viewer")

    svc.accept_invitations_for_email(owner, "owner@example.test")

    membresia = OrganizationRepository().get_active_membership(organization_id, owner)
    assert membresia is not None
    assert membresia["role"] == "owner"


def test_el_export_gdpr_del_invitado_incluye_la_invitacion(equipo, invitacion):
    from services.gdpr import export_collaboration_data

    exportado = export_collaboration_data(crear_usuario(_INVITADA))

    (pendiente,) = [f for f in exportado["organization_memberships"] if f["status"] == "invited"]
    assert pendiente["organization_id"] == equipo[1]
    assert pendiente["organization_name"] == "Equipo"
    assert pendiente["role"] == "member"


def test_el_borrado_gdpr_anonimiza_la_invitacion(equipo, invitacion, correos):
    OrganizationRepository().remove_memberships_for_user(crear_usuario(_INVITADA))

    with connect() as conn:
        ((email, revoked_at),) = conn.execute(
            "SELECT email, revoked_at FROM organization_invitations WHERE organization_id = %s",
            (equipo[1],),
        ).fetchall()
    # La fila sobrevive (la organización sabe que invitó a alguien), el correo no.
    assert email == ""
    assert revoked_at is not None
    assert not _token_vigente(correos[0]["token"])


# Por HTTP los invitados son `@example.com`: `EmailStr` rechaza los TLD reservados
# (`.test`), y el 422 taparía el 403 que se quiere comprobar.


def test_api_invitar_listar_reenviar_y_revocar(client, equipo):
    owner, organization_id = equipo
    base = f"/api/v1/organizations/{organization_id}"
    with autenticado_como(principal_de_sesion(owner)):
        alta = {"email": "sin-cuenta-api@example.com", "role": "member"}
        creada = exigir(client.post(f"{base}/members", json=alta), 201)
        assert creada["status"] == "invited"
        assert creada["email"] == "sin-cuenta-api@example.com"
        # El token solo viaja en el correo.
        assert "token" not in creada

        listadas = exigir(client.get(f"{base}/invitations"))
        assert [fila["id"] for fila in listadas] == [creada["id"]]

        reenviada = exigir(client.post(f"{base}/invitations/{creada['id']}/resend"))
        exigir(client.delete(f"{base}/invitations/{reenviada['id']}"))
        assert exigir(client.get(f"{base}/invitations")) == []


def test_api_un_member_no_ve_ni_crea_invitaciones(client, equipo):
    _, organization_id = equipo
    miembro = crear_usuario("miembro@example.test")
    OrganizationRepository().add_membership(organization_id, miembro, "member")
    base = f"/api/v1/organizations/{organization_id}"
    with autenticado_como(principal_de_sesion(miembro)):
        alta = {"email": "otra-api@example.com", "role": "member"}
        exigir(client.post(f"{base}/members", json=alta), 403)
        exigir(client.get(f"{base}/invitations"), 403)


def test_api_un_correo_no_entregable_se_rechaza_antes_de_crear_nada(client, equipo, correos):
    owner, organization_id = equipo
    base = f"/api/v1/organizations/{organization_id}"
    with autenticado_como(principal_de_sesion(owner)):
        alta = {"email": "nadie@example.test", "role": "member"}
        exigir(client.post(f"{base}/members", json=alta), 422)
        assert exigir(client.get(f"{base}/invitations")) == []
    assert correos == []


def test_api_canjear_el_token_devuelve_la_organizacion(client, equipo, correos):
    correo = "canje@example.com"
    svc.invite_member_by_email(*equipo, correo, "member")
    principal: dict[str, Any] = principal_de_sesion(crear_usuario(correo), email=correo)
    canje = {"token": correos[0]["token"]}
    with autenticado_como(principal):
        aceptada = exigir(client.post("/api/v1/organizations/invitations/accept", json=canje))
        assert aceptada["id"] == equipo[1]
        # Un token ya usado responde 404, no 500.
        exigir(client.post("/api/v1/organizations/invitations/accept", json=canje), 404)
