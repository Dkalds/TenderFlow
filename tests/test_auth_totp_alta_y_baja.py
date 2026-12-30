"""Segundo factor: alta, login con código, códigos de recuperación y baja."""

from __future__ import annotations

import time
from urllib.parse import unquote

import pytest

from config import settings
from tests.escenarios import (
    PASSWORD,
    Sesion,
    abrir_sesion,
    codigo_totp,
    esperar_al_siguiente_codigo,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")


@pytest.fixture()
def sesion(client) -> Sesion:
    return abrir_sesion("mfa@example.com", client)


def _activar(sesion: Sesion) -> tuple[str, list[str]]:
    """Alta completa: devuelve el URI otpauth y los códigos de recuperación."""
    alta = sesion.post("/auth/totp/setup")
    assert alta.status_code == 200, alta.text
    uri = str(alta.json()["otpauth_uri"])
    confirmada = sesion.post("/auth/totp/confirm", json={"code": codigo_totp(uri)})
    assert confirmada.status_code == 200, confirmada.text
    return uri, list(confirmada.json()["recovery_codes"])


def _activo(sesion: Sesion) -> bool:
    return bool(sesion.get("/auth/me").json()["mfa_required"])


def test_totp_confirmation_requires_a_second_factor_before_access(client, sesion, monkeypatch):
    uri, recuperacion = _activar(sesion)
    assert len(recuperacion) == 10

    assert sesion.post("/auth/logout").status_code == 200
    login = client.post("/api/v1/auth/login", json={"email": sesion.email, "password": PASSWORD})
    assert login.status_code == 200
    assert sesion.get("/me/keys").status_code == 403

    esperar_al_siguiente_codigo(monkeypatch)
    verificado = client.post(
        "/api/v1/auth/totp/verify",
        json={"code": codigo_totp(uri)},
        headers={"X-CSRF-Token": login.cookies["csrf_token"]},
    )
    assert verificado.status_code == 200
    assert sesion.get("/me/keys").status_code == 200


@pytest.mark.parametrize("con_totp", [False, True])
def test_el_login_dice_si_falta_el_segundo_factor(client, sesion, con_totp):
    if con_totp:
        _activar(sesion)

    login = client.post("/api/v1/auth/login", json={"email": sesion.email, "password": PASSWORD})

    assert login.status_code == 200, login.text
    assert login.json()["mfa_required"] is con_totp


def test_el_alta_abandonada_se_puede_reempezar(sesion):
    primera = sesion.post("/auth/totp/setup")
    assert primera.status_code == 200, primera.text
    segunda = sesion.post("/auth/totp/setup")
    assert segunda.status_code == 200, segunda.text

    uri_vieja, uri_nueva = primera.json()["otpauth_uri"], segunda.json()["otpauth_uri"]
    assert uri_vieja != uri_nueva
    # Lo que vale es el secreto del último intento: el abandonado ya no abre nada.
    vieja = sesion.post("/auth/totp/confirm", json={"code": codigo_totp(uri_vieja)})
    if codigo_totp(uri_vieja) != codigo_totp(uri_nueva):
        assert vieja.status_code == 400
    nueva = sesion.post("/auth/totp/confirm", json={"code": codigo_totp(uri_nueva)})
    assert nueva.status_code == 200
    assert _activo(sesion)


def test_el_emisor_es_tenderflow(sesion):
    uri = unquote(sesion.post("/auth/totp/setup").json()["otpauth_uri"])

    assert "issuer=TenderFlow" in uri
    assert uri.startswith("otpauth://totp/TenderFlow:mfa@example.com")


def test_activo_no_se_reempieza_ni_se_quita_sin_un_codigo(sesion):
    _activar(sesion)

    assert sesion.post("/auth/totp/setup").status_code == 409
    assert sesion.delete("/auth/totp").status_code == 422
    assert sesion.delete("/auth/totp", json={"code": "000000"}).status_code == 400
    assert _activo(sesion)


def test_quitarlo_con_un_codigo_vigente(sesion, monkeypatch):
    uri, _ = _activar(sesion)

    esperar_al_siguiente_codigo(monkeypatch)
    quitado = sesion.delete("/auth/totp", json={"code": codigo_totp(uri)})

    assert quitado.status_code == 200, quitado.text
    assert not _activo(sesion)
    # Y se puede volver a activar desde cero.
    assert sesion.post("/auth/totp/setup").status_code == 200


def test_quitarlo_con_un_codigo_de_recuperacion(sesion):
    """Sin el móvil, un código de recuperación también vale para quitarlo."""
    _, recuperacion = _activar(sesion)

    quitado = sesion.delete("/auth/totp", json={"code": recuperacion[0]})

    assert quitado.status_code == 200, quitado.text
    assert not _activo(sesion)


def test_sin_segundo_factor_no_hay_nada_que_quitar_ni_regenerar(sesion):
    codigo = {"code": "123456"}
    assert sesion.delete("/auth/totp", json=codigo).status_code == 409
    assert sesion.post("/auth/totp/recovery-codes", json=codigo).status_code == 409


def test_el_codigo_del_alta_ya_no_quita_ni_regenera(client, monkeypatch):
    """Dentro de su ventana, el código que confirmó el alta abría también lo demás."""
    monkeypatch.setattr(time, "time", lambda: 1_740_000_007.0)
    sesion = abrir_sesion("gastado@example.com", client)
    uri, _ = _activar(sesion)
    gastado = {"code": codigo_totp(uri)}

    assert sesion.post("/auth/totp/recovery-codes", json=gastado).status_code == 400
    assert sesion.delete("/auth/totp", json=gastado).status_code == 400
    assert _activo(sesion)


def test_regenerar_los_codigos_sin_quitar_el_segundo_factor(sesion, monkeypatch):
    uri, viejos = _activar(sesion)

    esperar_al_siguiente_codigo(monkeypatch)
    regenerados = sesion.post("/auth/totp/recovery-codes", json={"code": codigo_totp(uri)})

    assert regenerados.status_code == 200, regenerados.text
    assert regenerados.headers["cache-control"] == "no-store"
    nuevos = list(regenerados.json()["recovery_codes"])
    assert len(nuevos) == len(viejos) and not set(nuevos) & set(viejos)
    assert _activo(sesion)
    # Un código viejo ya no vale; uno nuevo sí.
    assert sesion.delete("/auth/totp", json={"code": viejos[0]}).status_code == 400
    assert sesion.delete("/auth/totp", json={"code": nuevos[0]}).status_code == 200


def test_regenerar_exige_un_codigo_del_autenticador(sesion):
    """Un código de recuperación no sirve para fabricar diez más."""
    _, recuperacion = _activar(sesion)

    falso = sesion.post("/auth/totp/recovery-codes", json={"code": "000000"})
    assert falso.status_code == 400
    con_recuperacion = sesion.post("/auth/totp/recovery-codes", json={"code": recuperacion[0]})
    assert con_recuperacion.status_code == 400


def test_con_la_sesion_antigua_el_403_dice_que_hay_que_volver_a_entrar(sesion, monkeypatch):
    # Toda sesión es «antigua» con un margen de cero segundos.
    monkeypatch.setattr(settings, "SENSITIVE_ACTION_MAX_AGE_SECONDS", -1)

    resp = sesion.post("/auth/totp/setup")

    assert resp.status_code == 403
    assert resp.json()["type"].endswith("/reauthentication-required")
