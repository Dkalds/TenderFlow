"""Alta abierta con correo y contraseña, y la sesión que abre: ``/register``, ``/login``,
``/me`` y ``/logout`` de ``/api/v1/auth``."""

from __future__ import annotations

_REGISTER = "/api/v1/auth/register"
_ME = "/api/v1/auth/me"
_CREDS = {"email": "nuevo@example.com", "password": "Registro2026OK"}  # pragma: allowlist secret


def test_register_success_sets_session(client):
    resp = client.post(_REGISTER, json={**_CREDS, "display_name": "Nuevo Usuario"})

    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["email"] == _CREDS["email"]
    assert data["display_name"] == "Nuevo Usuario"
    assert data["is_admin"] is False
    assert data["user_id"] >= 1
    assert "session" in resp.cookies
    me = client.get(_ME)
    assert me.status_code == 200
    assert me.json()["email"] == _CREDS["email"]


def test_register_weak_password_rejected(client):
    resp = client.post(_REGISTER, json={**_CREDS, "password": "corta"})
    assert resp.status_code == 400
    assert "contraseña" in resp.json()["detail"].lower()


def test_register_duplicate_email_conflict(client):
    assert client.post(_REGISTER, json=_CREDS).status_code == 201
    assert client.post(_REGISTER, json=_CREDS).status_code == 409


def test_login_con_las_mismas_credenciales_y_logout(client):
    assert client.post(_REGISTER, json=_CREDS).status_code == 201

    login = client.post("/api/v1/auth/login", json=_CREDS)
    assert login.status_code == 200, login.text
    assert login.json()["email"] == _CREDS["email"]
    assert "session" in login.cookies

    logout = client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": login.cookies["csrf_token"]}
    )
    assert logout.status_code == 200
    assert client.get(_ME).status_code == 401


def test_me_exige_la_cookie_de_sesion_no_una_api_key(client, auth):
    assert client.get(_ME, headers=auth).status_code == 401
