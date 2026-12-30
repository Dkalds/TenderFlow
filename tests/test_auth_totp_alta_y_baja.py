"""Alta y baja del segundo factor: lo que la pantalla de Ajustes necesita.

``tests/test_auth_totp_endpoints.py`` fija el camino feliz del alta y el login
con código. Aquí van los bordes que deciden si la pantalla se puede usar:

- Empezar el alta y abandonarla no puede dejar la cuenta encerrada: el
  siguiente intento empieza de cero en vez de responder 409 para siempre.
- Quitar el segundo factor exige un código vigente (o uno de recuperación).
  Hasta ahora bastaba con la sesión, así que quien se sentara delante de un
  navegador abierto podía desactivarlo sin el móvil.
- El emisor que ve la app del móvil es TenderFlow.
"""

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


def _activar(sesion: Sesion) -> tuple[str, list[str]]:
    """Alta completa: devuelve el URI otpauth y los códigos de recuperación."""
    alta = sesion.post("/auth/totp/setup")
    assert alta.status_code == 200, alta.text
    uri = str(alta.json()["otpauth_uri"])
    confirmada = sesion.post("/auth/totp/confirm", json={"code": codigo_totp(uri)})
    assert confirmada.status_code == 200, confirmada.text
    return uri, list(confirmada.json()["recovery_codes"])


@pytest.mark.parametrize("con_totp", [True, False], ids=["con_totp", "sin_totp"])
def test_el_login_dice_si_falta_el_segundo_factor(client, api_db, con_totp):
    """Sin esa señal la web iría al panel y cada petición daría el 403 del segundo factor."""
    sesion = abrir_sesion("senal@example.com", client)
    if con_totp:
        _activar(sesion)

    login = client.post("/api/v1/auth/login", json={"email": sesion.email, "password": PASSWORD})

    assert login.status_code == 200, login.text
    assert login.json()["mfa_required"] is con_totp


def test_el_alta_abandonada_se_puede_reempezar(client, api_db):
    sesion = abrir_sesion("reempieza@example.com", client)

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
    assert (
        sesion.post("/auth/totp/confirm", json={"code": codigo_totp(uri_nueva)}).status_code == 200
    )
    assert sesion.get("/auth/me").json()["mfa_required"] is True


def test_con_el_segundo_factor_activo_no_se_reempieza(client, api_db):
    sesion = abrir_sesion("activo@example.com", client)
    _activar(sesion)

    assert sesion.post("/auth/totp/setup").status_code == 409


def test_el_emisor_es_tenderflow(client, api_db):
    sesion = abrir_sesion("emisor@example.com", client)

    uri = unquote(sesion.post("/auth/totp/setup").json()["otpauth_uri"])

    assert "issuer=TenderFlow" in uri
    assert uri.startswith("otpauth://totp/TenderFlow:emisor@example.com")


def test_quitarlo_exige_un_codigo(client, api_db):
    sesion = abrir_sesion("sin-codigo@example.com", client)
    _activar(sesion)

    assert sesion.delete("/auth/totp").status_code == 422
    assert sesion.delete("/auth/totp", json={"code": "000000"}).status_code == 400
    # Sigue activo: ni el cuerpo vacío ni el código falso lo quitaron.
    assert sesion.get("/auth/me").json()["mfa_required"] is True


def test_quitarlo_con_un_codigo_vigente(client, api_db, monkeypatch):
    sesion = abrir_sesion("con-codigo@example.com", client)
    uri, _ = _activar(sesion)

    esperar_al_siguiente_codigo(monkeypatch)
    quitado = sesion.delete("/auth/totp", json={"code": codigo_totp(uri)})

    assert quitado.status_code == 200, quitado.text
    assert sesion.get("/auth/me").json()["mfa_required"] is False
    # Y se puede volver a activar desde cero.
    assert sesion.post("/auth/totp/setup").status_code == 200


def test_sin_segundo_factor_no_hay_nada_que_quitar(client, api_db):
    sesion = abrir_sesion("nada@example.com", client)

    assert sesion.delete("/auth/totp", json={"code": "123456"}).status_code == 409


def test_quitarlo_con_un_codigo_de_recuperacion(client, api_db):
    """Sin el móvil, un código de recuperación también vale para quitarlo."""
    sesion = abrir_sesion("recupera@example.com", client)
    _, recuperacion = _activar(sesion)

    quitado = sesion.delete("/auth/totp", json={"code": recuperacion[0]})

    assert quitado.status_code == 200, quitado.text
    assert sesion.get("/auth/me").json()["mfa_required"] is False


def test_el_codigo_del_alta_ya_no_quita_ni_regenera(client, api_db, monkeypatch):
    """Dentro de su ventana, el código que confirmó el alta abría también lo demás."""
    monkeypatch.setattr(time, "time", lambda: 1_740_000_007.0)
    sesion = abrir_sesion("gastado@example.com", client)
    uri, _ = _activar(sesion)
    gastado = {"code": codigo_totp(uri)}

    assert sesion.post("/auth/totp/recovery-codes", json=gastado).status_code == 400
    assert sesion.delete("/auth/totp", json=gastado).status_code == 400
    assert sesion.get("/auth/me").json()["mfa_required"] is True


def test_regenerar_los_codigos_sin_quitar_el_segundo_factor(client, api_db, monkeypatch):
    """Los códigos nuevos sustituyen a los viejos y el segundo factor sigue activo."""
    sesion = abrir_sesion("regenera@example.com", client)
    uri, viejos = _activar(sesion)

    esperar_al_siguiente_codigo(monkeypatch)
    regenerados = sesion.post("/auth/totp/recovery-codes", json={"code": codigo_totp(uri)})

    assert regenerados.status_code == 200, regenerados.text
    assert regenerados.headers["cache-control"] == "no-store"
    nuevos = list(regenerados.json()["recovery_codes"])
    assert len(nuevos) == len(viejos) and not set(nuevos) & set(viejos)
    assert sesion.get("/auth/me").json()["mfa_required"] is True
    # Un código viejo ya no vale; uno nuevo sí.
    assert sesion.delete("/auth/totp", json={"code": viejos[0]}).status_code == 400
    assert sesion.delete("/auth/totp", json={"code": nuevos[0]}).status_code == 200


def test_regenerar_exige_un_codigo_del_autenticador(client, api_db):
    """Un código de recuperación no sirve para fabricar diez más."""
    sesion = abrir_sesion("regenera-sin-movil@example.com", client)
    _, recuperacion = _activar(sesion)

    assert sesion.post("/auth/totp/recovery-codes", json={"code": "000000"}).status_code == 400
    con_recuperacion = sesion.post("/auth/totp/recovery-codes", json={"code": recuperacion[0]})
    assert con_recuperacion.status_code == 400


def test_sin_segundo_factor_no_hay_codigos_que_regenerar(client, api_db):
    sesion = abrir_sesion("regenera-sin-2fa@example.com", client)

    assert sesion.post("/auth/totp/recovery-codes", json={"code": "123456"}).status_code == 409


def test_con_la_sesion_antigua_el_403_dice_que_hay_que_volver_a_entrar(client, api_db, monkeypatch):
    sesion = abrir_sesion("antigua@example.com", client)
    # Toda sesión es «antigua» con un margen de cero segundos.
    monkeypatch.setattr(settings, "SENSITIVE_ACTION_MAX_AGE_SECONDS", -1)

    resp = sesion.post("/auth/totp/setup")

    assert resp.status_code == 403
    assert resp.json()["type"].endswith("/reauthentication-required")
