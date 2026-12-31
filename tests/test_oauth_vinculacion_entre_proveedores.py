"""Entra con un correo que no consta como suyo no se queda con la cuenta de nadie (ADR-037).

El callback real, con un token bien firmado y el correo en la allowlist: lo que
decide es ``xms_edov`` y que ``get_or_create_oauth_user`` no vincule una
identidad a una cuenta que ya entra con **otro** proveedor.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import Response

from api.routes.auth import oauth as auth_routes
from db.repositories.audit import AuditRepository
from db.users import (
    CuentaDeOtroProveedorError,
    CuentaDesactivadaError,
    create_user,
    deactivate_user,
    get_or_create_oauth_user,
    get_user_by_email,
)
from tests.oidc_comun import (
    CORREO,
    Canje,
    canje,  # noqa: F401 -- fixture
    claims_de_entra,
    clave_rsa,  # noqa: F401 -- fixture
    firmar,
    microsoft_configurado,  # noqa: F401 -- fixture
    volver_del_proveedor,
)

_HASH_LOCAL = "-".join(("hash", "de", "la", "cuenta", "local"))


@pytest.fixture()
def entra(tmp_db, request, monkeypatch) -> Callable[..., Response]:
    """El callback de Microsoft con un token firmado con esos claims."""
    request.getfixturevalue("microsoft_configurado")
    request.getfixturevalue("canje")
    clave = request.getfixturevalue("clave_rsa")

    def _callback(**claims: Any) -> Response:
        monkeypatch.setattr(Canje, "id_token", firmar(clave, claims_de_entra(**claims)))
        return volver_del_proveedor(provider="microsoft")

    return _callback


def _identidad(email: str = CORREO) -> tuple[int, str | None, str | None]:
    usuario = get_user_by_email(email)
    assert usuario is not None
    return usuario["id"], usuario["oauth_provider"], usuario["oauth_sub"]


def _cuenta_de_google() -> int:
    return get_or_create_oauth_user(
        email=CORREO, oauth_provider="google", oauth_sub="sub-de-google"
    )


def _cuenta_local() -> int:
    return create_user(email=CORREO, password_hash=_HASH_LOCAL)


def test_un_token_de_entra_firmado_sin_correo_verificado_no_entra(entra):
    uid = _cuenta_de_google()

    resultado = entra(xms_edov=None)

    assert resultado.status_code == 302
    assert resultado.headers["location"].endswith("/login?error=oauth_failed")
    assert _identidad() == (uid, "google", "sub-de-google")
    assert "session=" not in resultado.headers.get("set-cookie", "")


def test_sin_correo_verificado_tampoco_se_queda_con_una_cuenta_local(entra):
    uid = _cuenta_local()

    resultado = entra(xms_edov=False)

    assert resultado.headers["location"].endswith("/login?error=oauth_failed")
    assert _identidad()[:2] == (uid, None)
    assert get_user_by_email(CORREO)["password_hash"] == _HASH_LOCAL


def test_con_correo_verificado_no_se_vincula_a_una_cuenta_de_google(entra):
    """Ni con `xms_edov`: un tenant de Entra no responde de una cuenta de Google."""
    uid = _cuenta_de_google()

    assert entra().headers["location"].endswith("/login?error=account_other_provider")
    assert _identidad() == (uid, "google", "sub-de-google")


def test_con_correo_verificado_se_vincula_a_una_cuenta_local(entra):
    """El dueño del dominio acredita el buzón, como un enlace de reset."""
    uid = _cuenta_local()

    assert entra().headers["location"].endswith("/resumen")
    assert _identidad() == (uid, "microsoft", "sub-de-entra")


def test_el_correo_sale_de_email_y_no_de_preferred_username(entra):
    _cuenta_local()

    resultado = entra(email="otra@empresa.test", preferred_username=CORREO)

    assert resultado.headers["location"].endswith("/resumen")
    assert _identidad()[1] is None
    assert _identidad("otra@empresa.test")[1] == "microsoft"


# ── El rechazo queda en el rastro de la cuenta ──────────────────────────────


def _rechazos(user_id: int) -> list[tuple[str | None, str | None]]:
    filas = AuditRepository().fallos_de_entrada(user_id, limit=5)
    return [(f["motivo"], f["proveedor"]) for f in filas]


def test_entrar_sin_acceso_se_audita_en_la_cuenta_que_existe(entra, monkeypatch, db):
    uid = create_user(email="Persona@Empresa.test", password_hash=_HASH_LOCAL)
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", AsyncMock(return_value=False))

    assert entra().headers["location"].endswith("/login?error=email_not_allowed")

    assert _rechazos(uid) == [("email_not_allowed", "microsoft")]
    with db.connect_read() as c:
        detalles = c.execute("SELECT detail FROM audit_log").fetchall()
    assert CORREO not in str(detalles).lower()


def test_un_correo_sin_cuenta_no_escribe_en_la_auditoria(entra, monkeypatch, db):
    """Sin esto cualquiera con una cuenta de Google podría llenar la tabla."""
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", AsyncMock(return_value=False))

    assert entra().headers["location"].endswith("/login?error=email_not_allowed")

    with db.connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def test_entrar_en_una_cuenta_desactivada_se_audita(entra):
    uid = _cuenta_local()
    deactivate_user(uid)

    assert entra().headers["location"].endswith("/login?error=account_deactivated")

    assert _rechazos(uid) == [("account_deactivated", "microsoft")]


# ── La vinculación en `db/users.py` ─────────────────────────────────────────


def test_no_vincula_una_cuenta_de_otro_proveedor(tmp_db):
    uid = _cuenta_de_google()

    with pytest.raises(CuentaDeOtroProveedorError) as error:
        get_or_create_oauth_user(email=CORREO, oauth_provider="microsoft", oauth_sub="sub-ms")

    assert error.value.user_id == uid
    assert error.value.proveedor_existente == "google"
    assert CORREO not in str(error.value)
    assert _identidad() == (uid, "google", "sub-de-google")


def test_no_vincula_ni_reabre_una_cuenta_desactivada(db):
    """Dada de baja y encontrada por el correo: el primer acceso con OAuth no la revive."""
    uid = _cuenta_local()
    deactivate_user(uid)

    with pytest.raises(CuentaDesactivadaError):
        get_or_create_oauth_user(email=CORREO, oauth_provider="google", oauth_sub="g")

    with db.connect_read() as c:
        filas = c.execute(
            "SELECT id, oauth_provider, oauth_sub, password_hash, deactivated_at IS NOT NULL "
            "FROM users"
        ).fetchall()
    assert [tuple(f) for f in filas] == [(uid, None, None, _HASH_LOCAL, True)]


@pytest.mark.parametrize("cuenta", [_cuenta_local, _cuenta_de_google], ids=["local", "otro-sub"])
def test_regresion_google_sigue_vinculando_lo_suyo(tmp_db, cuenta):
    uid = cuenta()

    assert get_or_create_oauth_user(email=CORREO, oauth_provider="google", oauth_sub="g2") == uid
    assert _identidad() == (uid, "google", "g2")
