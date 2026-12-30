"""Catálogo de eventos de auditoría y lectura del ``detail`` persistido, sin BD."""

from __future__ import annotations

import pytest

from db.repositories.audit import descomponer_detalle
from shared import audit_events as ev


def test_cada_evento_pertenece_a_una_sola_familia():
    tipos = [tipo for familia in ev.FAMILIAS.values() for tipo in familia]
    assert sorted(tipos) == sorted(ev.EVENTOS)


def test_los_nombres_siguen_la_forma_familia_accion():
    for tipo in ev.EVENTOS:
        familia, punto, accion = tipo.partition(".")
        assert punto and familia and accion, tipo
        assert tipo == tipo.lower(), tipo


def test_toda_constante_publica_esta_en_el_catalogo():
    """Una constante nueva que no entre en ``FAMILIAS`` no existe para nadie."""
    constantes = {v for k, v in vars(ev).items() if k.isupper() and isinstance(v, str)}
    assert constantes == set(ev.EVENTOS)


def test_los_nombres_ya_persistidos_no_cambian():
    """Renombrar uno partiría el rastro histórico en dos."""
    exigidos = {
        "org.created",
        "org.deleted",
        "org.settings_updated",
        "org.nifs_updated",
        "org.capabilities_updated",
        "org.member_added",
        "org.member_role_changed",
        "org.member_removed",
        "org.ownership_transferred",
        "org.left",
        "org.invitation_sent",
        "org.invitation_resent",
        "org.invitation_revoked",
        "org.invitation_accepted",
        "auth.login_success",
        "auth.login_failed",
        "auth.logout",
        "auth.logout_all",
        "auth.password_reset_requested",
        "auth.password_reset_completed",
        "auth.totp_enabled",
        "auth.totp_disabled",
        "export.downloaded",
        "export.calendar_link_created",
        "auth.session_revoked",
        "api_key.created",
        "api_key.rotated",
        "api_key.revoked",
        "gdpr.export",
        "gdpr.delete",
        "feature_flag.set",
        "user.admin_changed",
        "webhook.secret_rotated",
    }
    assert exigidos <= ev.EVENTOS


def test_es_evento_conocido():
    assert ev.es_evento_conocido(ev.ORG_CREATED)
    assert not ev.es_evento_conocido("org.inventado")
    assert not ev.es_evento_conocido("")


@pytest.mark.parametrize(
    ("detail", "esperado"),
    [
        (
            'event=org.created | outcome=success | resource=org:7 | {"organization_id": 7}',
            {
                "event": "org.created",
                "outcome": "success",
                "resource": "org:7",
                "detail": '{"organization_id": 7}',
            },
        ),
        # Sin payload: el detalle queda vacío, no `None`.
        (
            "event=auth.logout | outcome=success",
            {"event": "auth.logout", "outcome": "success", "detail": ""},
        ),
        # Un payload con `=` no se confunde con una cabecera.
        (
            "event=user.admin_changed | outcome=success | resource=user:3 | is_admin=True",
            {
                "event": "user.admin_changed",
                "outcome": "success",
                "resource": "user:3",
                "detail": "is_admin=True",
            },
        ),
        # El separador dentro del payload no lo parte.
        (
            "event=x.y | outcome=success | a | resource=org:1",
            {"event": "x.y", "outcome": "success", "detail": "a | resource=org:1"},
        ),
        # `ip` es cabecera cuando `log_event` la recibe.
        (
            "event=x.y | outcome=denied | ip=10.0.0.1 | resource=org:2 | {}",
            {
                "event": "x.y",
                "outcome": "denied",
                "ip": "10.0.0.1",
                "resource": "org:2",
                "detail": "{}",
            },
        ),
        ("", {"detail": ""}),
    ],
)
def test_descomponer_detalle(detail: str, esperado: dict[str, str]):
    assert descomponer_detalle(detail) == esperado
