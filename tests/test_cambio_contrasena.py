"""Cambiar la contraseña: desde Ajustes con la actual, o con el enlace del correo.

``POST /auth/password/change`` deja viva la sesión que hace el cambio y cierra
las demás. Las dos formas desactivan las claves de API —una creada por quien
tuviera la cuenta no puede sobrevivir a que el titular la recupere— y avisan al
titular por correo, sin ningún token en el aviso.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, call, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.auth import create_api_key
from api.errors import ContrasenaActualErronea
from api.routes.auth.comun import _csrf_for_session
from db.database import connect
from db.password_reset import change_password, consume_reset_token, create_reset_token_for_email
from db.sessions import create_session, validate_session_principal
from db.users import deactivate_user, get_or_create_oauth_user
from observability.logging import configure_logging, get_logger
from services import app_urls
from services import password_reset as servicio
from services.password_reset import token_hash
from services.rate_limiting import DbRateLimiter
from tests.escenarios import PASSWORD, Sesion, abrir_sesion
from tests.usuarios import crear_usuario

pytestmark = pytest.mark.usefixtures("kdf_barato")

_CHANGE = "/api/v1/auth/password/change"
_CONFIRM = "/api/v1/auth/password-reset/confirm"
_LOGIN = "/api/v1/auth/login"
_NUEVA = "OtraClave-2026-Segura"  # pragma: allowlist secret # gitleaks:allow
_HASH_NUEVO = "hash-nuevo"  # pragma: allowlist secret
_ORIGEN = "https://app.example"
_FUTURO = "2999-01-01T00:00:00+00:00"


@pytest.fixture()
def origen_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", _ORIGEN, raising=False)
    monkeypatch.setattr(app_urls.settings, "OAUTH_REDIRECT_URI", "", raising=False)


def _una(sql: str, *params: Any) -> Any:
    with connect() as c:
        return c.execute(sql, params).fetchone()


def _claves_activas(user_id: int) -> int:
    (n,) = _una("SELECT count(*) FROM api_keys WHERE user_id = %s AND is_active = 1", user_id)
    return int(n)


def _cambiar(sesion: Sesion, actual: str, nueva: str) -> Any:
    return sesion.post(
        "/auth/password/change", json={"current_password": actual, "new_password": nueva}
    )


def _entrar(cliente: TestClient, email: str, password: str) -> int:
    return cliente.post(_LOGIN, json={"email": email, "password": password}).status_code


# ── Contra el SQL real ───────────────────────────────────────────────────────


def test_el_reset_desactiva_las_claves_de_api(tmp_db):
    user_id = crear_usuario("claves@example.test")
    ajeno = crear_usuario("ajeno@example.test")
    for nombre, dueno in (("integración", user_id), ("otra", user_id), ("del vecino", ajeno)):
        create_api_key(nombre, user_id=dueno)
    digest = token_hash("token-claves-" + "x" * 32)
    assert create_reset_token_for_email("claves@example.test", digest, _FUTURO) is True

    assert consume_reset_token(digest, _HASH_NUEVO) == user_id

    assert _claves_activas(user_id) == 0
    assert _claves_activas(ajeno) == 1


def test_el_cambio_deja_la_sesion_actual_y_revoca_lo_demas(tmp_db):
    user_id = crear_usuario("cambio@example.test")
    actual = create_session(user_id)
    otra = create_session(user_id)
    create_api_key("integración", user_id=user_id)
    digest = token_hash("token-pendiente-" + "x" * 32)
    assert create_reset_token_for_email("cambio@example.test", digest, _FUTURO) is True

    assert change_password(user_id, _HASH_NUEVO, sesion_actual=actual) == 1

    assert validate_session_principal(actual) is not None
    assert validate_session_principal(otra) is None
    assert _claves_activas(user_id) == 0
    assert _una("SELECT password_hash FROM users WHERE id = %s", user_id)[0] == _HASH_NUEVO
    # Un enlace pedido antes del cambio ya no sirve para deshacerlo.
    (usado,) = _una("SELECT used_at FROM password_reset_tokens WHERE token_hash = %s", digest)
    assert usado is not None


def test_el_cambio_no_toca_una_cuenta_desactivada(tmp_db):
    user_id = crear_usuario("baja@example.test")
    sesion = create_session(user_id)
    deactivate_user(user_id)

    assert change_password(user_id, _HASH_NUEVO, sesion_actual=sesion) is None


# ── Por HTTP ─────────────────────────────────────────────────────────────────


def test_cambio_por_http_cierra_lo_demas_y_avisa(client, origen_frontend):
    sesion = abrir_sesion("cambiar@example.com", client)
    otro_equipo = TestClient(app)
    assert _entrar(otro_equipo, sesion.email, PASSWORD) == 200
    clave = sesion.post("/me/keys", json={"name": "Integración"}).json()["api_key"]

    with patch.object(servicio, "enviar_email_transaccional", return_value=True) as enviar:
        cambio = _cambiar(sesion, PASSWORD, _NUEVA)

    assert cambio.status_code == 200, cambio.text
    # La sesión que cambia sigue; la del otro equipo y la clave, no.
    assert sesion.get("/auth/me").status_code == 200
    assert otro_equipo.get("/api/v1/auth/me").status_code == 401
    maquina = TestClient(app)
    assert maquina.get("/api/v1/licitaciones", headers={"X-API-Key": clave}).status_code == 401
    assert _entrar(maquina, sesion.email, PASSWORD) == 401
    assert _entrar(maquina, sesion.email, _NUEVA) == 200

    # El aviso al titular, sin token y con la pantalla para pedir uno.
    enviar.assert_called_once()
    campos = enviar.call_args.kwargs
    assert campos["to_addr"] == sesion.email
    assert campos["subject"] == "Tu contraseña de Outvey ha cambiado"
    assert f"{_ORIGEN}/restablecer-contrasena" in campos["texto"]
    assert "token" not in campos["texto"] + campos["html"]

    fila = _una("SELECT user_id, detail FROM audit_log WHERE action = 'auth.password_changed'")
    assert fila is not None
    assert int(fila[0]) == sesion.user_id
    assert _NUEVA not in str(fila[1])


def test_la_contrasena_actual_equivocada_no_cambia_nada(client):
    sesion = abrir_sesion("equivocada@example.com", client)

    with patch.object(servicio, "enviar_email_transaccional") as enviar:
        respuesta = _cambiar(sesion, "No-Es-La-2026", _NUEVA)

    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == "La contraseña actual no es correcta."
    # Con él la pantalla sabe en qué campo decirlo; el 400 de la nueva lleva el genérico.
    assert respuesta.json()["type"] == ContrasenaActualErronea.tipo
    enviar.assert_not_called()
    assert _entrar(client, sesion.email, PASSWORD) == 200


def test_la_nueva_pasa_por_la_politica_del_alta(client):
    respuesta = _cambiar(
        abrir_sesion("politica@example.com", client), PASSWORD, "sinmayusculas2026"
    )

    assert respuesta.status_code == 400
    assert "contraseña" in respuesta.json()["detail"]
    assert respuesta.json()["type"] != ContrasenaActualErronea.tipo


def test_cinco_fallos_bloquean_aunque_la_sexta_sea_buena(client, monkeypatch):
    monkeypatch.setattr("services.rate_limiting.get_rate_limiter", lambda: DbRateLimiter())
    sesion = abrir_sesion("bloqueo@example.com", client)

    for _ in range(5):
        assert _cambiar(sesion, "No-Es-La-2026", _NUEVA).status_code == 400
    bloqueado = _cambiar(sesion, PASSWORD, _NUEVA)

    assert bloqueado.status_code == 429
    assert int(bloqueado.headers["Retry-After"]) >= 1


def test_sin_csrf_no_se_cambia(client):
    sesion = abrir_sesion("csrf@example.com", client)

    respuesta = client.post(_CHANGE, json={"current_password": PASSWORD, "new_password": _NUEVA})

    assert respuesta.status_code == 403
    assert _entrar(client, sesion.email, PASSWORD) == 200


def test_sin_sesion_no_se_cambia():
    respuesta = TestClient(app).post(
        _CHANGE, json={"current_password": PASSWORD, "new_password": _NUEVA}
    )

    assert respuesta.status_code == 401


def test_quien_entra_con_un_proveedor_pide_por_correo_su_primera_contrasena(client):
    """Sin contraseña actual no puede cambiarla (409): el enlace llega al correo de
    la cuenta y sirve para elegirla y entrar."""
    correo = "primera-clave@example.com"
    token = create_session(
        get_or_create_oauth_user(email=correo, oauth_provider="google", oauth_sub="sub-primera")
    )
    client.cookies.set("session", token)
    cab = {"X-CSRF-Token": _csrf_for_session(token)}

    cambio = client.post(
        _CHANGE, json={"current_password": PASSWORD, "new_password": _NUEVA}, headers=cab
    )
    assert cambio.status_code == 409
    assert "Pide en Mi perfil" in cambio.json()["detail"]

    with patch.object(servicio, "send_password_reset_email") as enviar:
        respuesta = client.post("/api/v1/auth/password/first", headers=cab)

    assert respuesta.status_code == 202, respuesta.text
    destinatario, secreto = enviar.call_args.args
    assert destinatario == correo
    assert secreto not in respuesta.text

    canje = client.post(_CONFIRM, json={"token": secreto, "password": _NUEVA})
    assert canje.status_code == 200, canje.text
    # Estrenar una forma de entrar cierra lo que hubiera abierto.
    assert client.get("/api/v1/me/account").status_code == 401
    assert _entrar(client, correo, _NUEVA) == 200
    cuenta = client.get("/api/v1/me/account").json()
    assert cuenta["has_password"] is True
    assert cuenta["oauth_provider"] == "google"

    otra_vez = client.post(
        "/api/v1/auth/password/first", headers={"X-CSRF-Token": client.cookies["csrf_token"]}
    )
    assert otra_vez.status_code == 409


# ── El aviso al titular ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("consumido", "status", "avisos"),
    [(7, 200, [call(7)]), (None, 400, [])],
    ids=["reset-hecho", "reset-fallido"],
)
def test_el_reset_avisa_al_titular_solo_si_cambio_algo(consumido, status, avisos):
    with (
        patch(
            "api.routes.auth.contrasena._password_reset_rate_allowed",
            new=AsyncMock(return_value=True),
        ),
        patch("db.password_reset.reset_token_vigente", return_value=True),
        patch("db.password_reset.consume_reset_token", return_value=consumido),
        patch("api.routes.auth.contrasena.log_event"),
        patch.object(servicio, "notify_password_changed") as avisar,
    ):
        respuesta = TestClient(app).post(
            _CONFIRM, json={"token": "tok_-" + "x" * 38, "password": _NUEVA}
        )

    assert respuesta.status_code == status, respuesta.text
    assert avisar.call_args_list == avisos


def test_el_aviso_nunca_lanza_y_no_deja_el_correo_en_el_log(capsys):
    configure_logging(level="INFO", json_logs=True)
    with (
        patch.object(servicio, "log", get_logger("tests.cambio_contrasena")),
        patch("db.users.get_user_by_id", return_value={"email": "ana@example.com"}),
        patch.object(
            servicio, "enviar_email_transaccional", side_effect=RuntimeError("ana@example.com")
        ),
    ):
        servicio.notify_password_changed(7)

    salida = capsys.readouterr()
    assert "password_changed_email_failed" in salida.err + salida.out
    assert "ana@example.com" not in salida.err + salida.out


def test_el_aviso_sin_url_del_frontend_sale_igual_sin_enlace(monkeypatch):
    """Sigue sirviendo: le dice al titular que algo cambió."""
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "", raising=False)
    monkeypatch.setattr(app_urls.settings, "OAUTH_REDIRECT_URI", "", raising=False)
    with patch.object(servicio, "enviar_email_transaccional", return_value=True) as enviar:
        assert servicio.send_password_changed_email("ana@example.com") is True

    assert "se cambió el" in enviar.call_args.kwargs["texto"]
