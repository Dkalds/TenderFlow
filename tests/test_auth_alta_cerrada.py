"""Alta cerrada con correo y contraseña (RFC 2026-10-21-alta-con-contrasena-tras-concesion).

Se fuerza el **modo cerrado** y la lista estática vacía, como en producción: solo
cuentan las concesiones de ``access_grants``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import pytest
from pydantic import SecretStr

from config import settings
from db.access_grants import revoke_access
from db.database import connect
from db.email_verification import delete_stale_unverified, register_unverified
from db.password_reset import consume_reset_token, create_reset_token_for_user
from db.users import (
    create_user,
    get_or_create_oauth_user,
    get_user_by_id,
    get_users_by_email_ci,
    set_admin,
)
from observability.mailer import credenciales_que_faltan
from shared.auth_core import hash_password
from tests.concesiones import conceder

pytestmark = pytest.mark.usefixtures("kdf_barato")

_REGISTER = "/api/v1/auth/register"
_VERIFY = "/api/v1/auth/verify-email"
_LOGIN = "/api/v1/auth/login"
_ME = "/api/v1/auth/me"
_CONFIRM = "/api/v1/auth/password-reset/confirm"
_ANA = "ana@empresa.example"
_PASSWORD = "AltaCerrada2026"  # pragma: allowlist secret # gitleaks:allow
_OTRA = "OtraClave2026Segura"  # pragma: allowlist secret # gitleaks:allow
_FUTURO = "2999-01-01T00:00:00+00:00"


class _Buzon:
    """Recoge los correos que el servicio intenta enviar."""

    def __init__(self) -> None:
        self.enviados: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> bool:
        self.enviados.append(kwargs)
        return True

    def ultimo_token(self, ruta: str = "/verificar-correo") -> str:
        """El token del último enlace a ``ruta``."""
        for correo in reversed(self.enviados):
            m = re.search(re.escape(ruta) + r"#token=([^\s\"]+)", correo["texto"])
            if m:
                return unquote(m.group(1))
        raise AssertionError(f"ningún correo con enlace a {ruta}: {self.enviados}")


@pytest.fixture()
def buzon(client) -> Iterator[_Buzon]:
    """Modo cerrado, sin lista estática, con un buzón falso y un origen conocido."""
    b = _Buzon()
    with (
        patch("api.routes.auth.registro._registro_abierto", return_value=False),
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        patch("services.email_verification.enviar_email_transaccional", new=b),
        patch.object(settings, "CORS_ALLOWED_ORIGINS", "https://app.example"),
    ):
        yield b


def _alta(client, email: str = _ANA, password: str = _PASSWORD):
    return client.post(_REGISTER, json={"email": email, "password": password})


def _alta_concedida(client, buzon: _Buzon) -> str:
    """Concede el acceso a Ana, la da de alta y devuelve el token de su enlace."""
    conceder("email", _ANA)
    assert _alta(client).status_code == 202
    return buzon.ultimo_token()


def _verificar(client, token: str, password: str = _PASSWORD):
    return client.post(_VERIFY, json={"token": token, "password": password})


def _login(client, email: str = _ANA, password: str = _PASSWORD):
    return client.post(_LOGIN, json={"email": email, "password": password})


def _usuario(email: str = _ANA) -> dict[str, Any] | None:
    filas = get_users_by_email_ci(email, include_deactivated=True)
    return filas[0] if filas else None


def _google(email: str = _ANA) -> int:
    return get_or_create_oauth_user(email=email, oauth_provider="google", oauth_sub=f"sub-{email}")


def test_alta_sin_concesion_da_403_y_no_crea_cuenta(client, buzon):
    resp = _alta(client, "nadie@empresa.example")

    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "access_not_granted"
    assert _usuario("nadie@empresa.example") is None
    assert buzon.enviados == []


def test_alta_concedida_crea_cuenta_sin_verificar_y_manda_el_enlace(client, buzon):
    conceder("email", _ANA)

    with patch("api.routes.auth.registro._activar_invitaciones") as activar:
        resp = _alta(client, "Ana@Empresa.example")

    assert resp.status_code == 202, resp.text
    user = _usuario()
    assert user is not None
    assert user["email"] == _ANA
    assert user["email_verified_at"] is None
    assert user["password_hash"]
    # Ni sesión ni invitaciones: eso pasa al verificar.
    assert client.get(_ME).status_code == 401
    activar.assert_not_called()
    assert [c["to_addr"] for c in buzon.enviados] == [_ANA]
    assert buzon.ultimo_token()


def test_concesion_por_dominio_vale_para_cualquier_direccion_del_dominio(client, buzon):
    conceder("domain", "empresa.example")

    assert _alta(client, "cualquiera@empresa.example").status_code == 202
    assert _verificar(client, buzon.ultimo_token()).status_code == 200


def test_la_respuesta_del_alta_no_distingue_si_la_cuenta_existia(client, buzon):
    conceder("domain", "empresa.example")
    create_user(email="vieja@empresa.example", password_hash="x")

    nueva = _alta(client, "nueva@empresa.example")
    existente = _alta(client, "vieja@empresa.example")

    assert nueva.status_code == existente.status_code == 202
    assert nueva.json() == existente.json()


def test_verificar_abre_sesion_activa_invitaciones_y_gasta_el_enlace(client, buzon):
    token = _alta_concedida(client, buzon)

    # Una invitación que no se puede canjear no deja a nadie fuera de su cuenta.
    with patch(
        "services.organizations._repo.accept_invitations_for_email", side_effect=RuntimeError
    ) as activar:
        resp = _verificar(client, token)

    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == _ANA
    activar.assert_called_once()
    assert client.get(_ME).status_code == 200
    user = _usuario()
    assert user is not None and user["email_verified_at"] is not None

    assert _verificar(client, token).status_code == 400


def test_verificar_con_la_concesion_revocada_da_403_sin_gastar_el_enlace(client, buzon):
    grant_id = conceder("email", _ANA)["id"]
    _alta(client)
    token = buzon.ultimo_token()
    revoke_access(grant_id)

    resp = _verificar(client, token)

    assert resp.status_code == 403
    assert resp.json()["detail"] == "access_not_granted"
    assert client.get(_ME).status_code == 401
    # Al volver a conceder, el mismo enlace sigue sirviendo.
    conceder("email", _ANA)
    assert _verificar(client, token).status_code == 200


def test_un_token_inventado_da_400(client, buzon):
    # Sin argon2: un token inventado no debe costar 64 MiB.
    with patch("api.routes.auth.registro.hash_password") as hashear:
        resp = _verificar(client, "x" * 43)
    assert resp.status_code == 400
    hashear.assert_not_called()


@pytest.mark.parametrize("claves", [(_PASSWORD, _OTRA), (_OTRA, _PASSWORD)])
def test_la_contrasena_del_alta_nunca_abre_la_cuenta(client, buzon, claves):
    """Un tercero se da de alta con el correo concedido de Ana, antes o después que ella.

    A Ana le llegan los dos correos, iguales. La contraseña que cuenta es la que
    escribe quien tiene el enlace, no la de ninguna de las dos altas.
    """
    conceder("domain", "empresa.example")
    for clave in claves:
        assert _alta(client, password=clave).status_code == 202

    elegida = "LaQueEligeAna2026"  # pragma: allowlist secret # gitleaks:allow
    resp = _verificar(client, buzon.ultimo_token(), elegida)
    assert resp.status_code == 200, resp.text

    client.cookies.clear()
    assert [_login(client, password=c).status_code for c in (*claves, elegida)] == [401, 401, 200]


def test_una_contrasena_fuera_de_politica_no_gasta_el_enlace(client, buzon):
    token = _alta_concedida(client, buzon)

    resp = _verificar(client, token, "corta")

    # 422 y no 400: la web tiene que distinguirla de un enlace caducado.
    assert resp.status_code == 422, resp.text
    assert "contraseña" in resp.json()["detail"]
    assert client.get(_ME).status_code == 401
    assert _verificar(client, token).status_code == 200


def test_el_enlace_de_activacion_no_cambia_la_contrasena_de_una_cuenta_ya_verificada(client, buzon):
    """Verificada por otro camino, el enlace del alta no puede valer de reset de 24 h."""
    token = _alta_concedida(client, buzon)
    _google()

    assert _verificar(client, token).status_code == 400
    user = _usuario()
    assert user is not None and user["password_hash"] is None


def test_la_segunda_alta_sin_verificar_invalida_el_enlace_anterior(client, buzon):
    token_viejo = _alta_concedida(client, buzon)
    _alta(client, password=_OTRA)
    token_nuevo = buzon.ultimo_token()

    assert token_nuevo != token_viejo
    assert _verificar(client, token_viejo).status_code == 400
    assert _verificar(client, token_nuevo).status_code == 200


def test_alta_sobre_cuenta_verificada_no_toca_la_contrasena_y_avisa(client, buzon):
    conceder("email", _ANA)
    create_user(email=_ANA, password_hash=hash_password(_PASSWORD))

    assert _alta(client, password=_OTRA).status_code == 202
    assert buzon.enviados[-1]["subject"] == "Ya tienes una cuenta en TenderFlow"
    assert buzon.ultimo_token("/restablecer-contrasena")
    assert _login(client).status_code == 200


def test_cuenta_solo_google_estrena_contrasena_con_el_enlace_del_alta(client, buzon):
    conceder("email", _ANA)
    _google()

    assert _alta(client).status_code == 202
    reset = buzon.ultimo_token("/restablecer-contrasena")
    confirm = client.post(_CONFIRM, json={"token": reset, "password": _OTRA})

    assert confirm.status_code == 200, confirm.text
    assert _login(client, password=_OTRA).status_code == 200


def test_se_entra_con_el_correo_escrito_con_mayusculas_como_en_el_alta(client, buzon):
    """El alta cerrada guarda el correo en minúsculas; el login no puede exigirlo."""
    conceder("email", _ANA)
    _alta(client, "Ana@Empresa.example")
    _verificar(client, buzon.ultimo_token())
    client.cookies.clear()

    assert _login(client, "Ana@Empresa.example").status_code == 200


def test_login_sin_verificar_da_403_con_la_contrasena_buena_y_401_con_la_mala(client, buzon):
    _alta_concedida(client, buzon)

    buena = _login(client)
    assert buena.status_code == 403
    assert buena.json()["detail"] == "email_not_verified"
    assert _login(client, password=_OTRA).status_code == 401


def test_revocar_la_concesion_corta_el_login_con_contrasena_salvo_al_admin(client, buzon):
    ids = {}
    for email in (_ANA, "jefa@empresa.example"):
        grant_id = conceder("email", email)["id"]
        ids[email] = create_user(email=email, password_hash=hash_password(_PASSWORD))
        revoke_access(grant_id)
    set_admin(ids["jefa@empresa.example"], True)

    ana = _login(client)
    assert ana.status_code == 403
    assert ana.json()["detail"] == "access_not_granted"
    assert _login(client, "jefa@empresa.example").status_code == 200


def _registrar_sin_verificar(email: str = _ANA) -> int:
    estado, user_id = register_unverified(
        email=email,
        password_hash="hash-de-un-tercero",  # pragma: allowlist secret
        display_name=None,
        token_hash=email.ljust(64, "t"),
        expires_at=_FUTURO,
    )
    assert estado == "created" and user_id is not None
    return user_id


def _por_id(user_id: int) -> dict[str, Any]:
    user = get_user_by_id(user_id)
    assert user is not None
    return user


def test_google_sobre_cuenta_sin_verificar_la_verifica_y_borra_su_contrasena(tmp_db):
    user_id = _registrar_sin_verificar()

    assert _google() == user_id
    user = _por_id(user_id)
    assert user["password_hash"] is None
    assert user["email_verified_at"] is not None


def test_google_sobre_cuenta_verificada_conserva_su_contrasena(tmp_db):
    user_id = create_user(email=_ANA, password_hash="hash-propio")
    _google()

    assert _por_id(user_id)["password_hash"] == "hash-propio"  # pragma: allowlist secret


def test_consumir_un_reset_verifica_la_cuenta(tmp_db):
    user_id = _registrar_sin_verificar()
    assert create_reset_token_for_user(user_id, "r" * 64, _FUTURO)

    assert consume_reset_token("r" * 64, "hash-nuevo") == user_id
    assert _por_id(user_id)["email_verified_at"] is not None


def test_las_cuentas_creadas_por_otros_caminos_nacen_verificadas(tmp_db):
    """`DEFAULT NOW()` de v154: OAuth, alta abierta y scripts no saben de la columna."""
    local = create_user(email="local@empresa.example", password_hash="x")
    oauth = _google("google@empresa.example")

    assert _por_id(local)["email_verified_at"] is not None
    assert _por_id(oauth)["email_verified_at"] is not None


def test_la_retencion_borra_solo_las_altas_sin_verificar_abandonadas(tmp_db):
    abandonada = _registrar_sin_verificar("abandonada@empresa.example")
    reciente = _registrar_sin_verificar("reciente@empresa.example")
    verificada = create_user(email="vieja@empresa.example", password_hash="x")
    with connect() as connection:
        connection.execute(
            "UPDATE users SET created_at = '2020-01-01T00:00:00+00:00' WHERE id IN (%s, %s)",
            (abandonada, verificada),
        )

    assert delete_stale_unverified(7, apply=False) == 1
    assert delete_stale_unverified(7) == 1

    assert get_user_by_id(abandonada, include_deactivated=True) is None
    assert get_user_by_id(reciente, include_deactivated=True) is not None
    assert get_user_by_id(verificada, include_deactivated=True) is not None


@pytest.mark.parametrize(
    ("valores", "faltan"),
    [
        ({}, ["ALERT_SMTP_USER", "ALERT_SMTP_PASSWORD"]),
        ({"ALERT_SMTP_USER": "yo@gmail.com", "ALERT_SMTP_PASSWORD": SecretStr("abcd")}, []),
        ({"EMAIL_BACKEND": "resend"}, ["EMAIL_API_KEY", "EMAIL_FROM"]),
        ({"EMAIL_BACKEND": "console"}, []),
    ],
)
def test_credenciales_que_faltan_por_backend(valores: dict[str, Any], faltan: list[str]):
    base = {
        "EMAIL_BACKEND": "smtp",
        "ALERT_SMTP_USER": "",
        "ALERT_SMTP_PASSWORD": SecretStr(""),
        "EMAIL_API_KEY": SecretStr(""),
        "EMAIL_FROM": "",
        "EMAIL_FROM_NAME": "TenderFlow",
    }
    assert credenciales_que_faltan(MagicMock(**(base | valores))) == faltan
