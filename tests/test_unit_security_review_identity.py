"""Regresiones del review de seguridad sobre identidad, sesión y autorización.

Cubre cuatro arreglos:

- El gate de MFA vive en ``get_current_session_user`` (antes solo lo aplicaba
  ``dual_auth.require_any_auth``, así que analytics y ``/exports/download`` se
  lo saltaban) y las tres rutas que deben funcionar con MFA pendiente.
- ``require_api_key`` comprueba al propietario de la key, si lo tiene.
- ``rotate_my_key`` exige step-up de sesión y ``key_id`` propio.
- ``_sync_oauth_admin`` refleja ``OAUTH_ADMIN_EMAILS`` en ambos sentidos.

Los tests no tocan Postgres: monkeypatchean la capa ``db`` para poder correr en
entornos sin base de datos.
"""

from __future__ import annotations

import asyncio
import inspect
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.auth as api_auth
import api.routes.auth as auth_routes
import api.routes.me as me_routes
from api.routes.auth import comun, oauth, sesion
from config import settings

_SESSION_TOKEN = "tok-de-prueba"  # pragma: allowlist secret
_USER_ID = 7


def _stub_session(
    monkeypatch: pytest.MonkeyPatch,
    *,
    mfa_required: bool,
    mfa_verified_at: str | None = None,
) -> None:
    """Sustituye la capa db que consulta ``_session_principal``.

    Desde 2026-08 la sesión, el usuario y el estado de MFA se resuelven en una
    sola consulta (``db.sessions.validate_session_principal``), así que el stub
    es uno en vez de tres.
    """
    monkeypatch.setattr(
        comun,
        "validate_session_principal",
        lambda token: {
            "user_id": _USER_ID,
            "authenticated_at": "2026-08-02T00:00:00+00:00",
            "mfa_verified_at": mfa_verified_at,
            "id": _USER_ID,
            "email": "usuario@example.com",
            "display_name": "Usuario",
            "is_admin": False,
            "mfa_required": mfa_required,
        },
    )


# ---------------------------------------------------------------------------
# A1 — el gate de MFA vive en la dependencia base
# ---------------------------------------------------------------------------


def test_sesion_con_mfa_pendiente_es_rechazada(monkeypatch: pytest.MonkeyPatch) -> None:
    """MFA exigido y sin verificar → 403 en la dependencia base."""
    _stub_session(monkeypatch, mfa_required=True)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth_routes.get_current_session_user(_SESSION_TOKEN))

    assert exc.value.status_code == 403


def test_sesion_con_mfa_verificado_pasa_el_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con el segundo factor ya verificado la dependencia devuelve el principal."""
    _stub_session(monkeypatch, mfa_required=True, mfa_verified_at="2026-08-02T00:05:00+00:00")

    principal = asyncio.run(auth_routes.get_current_session_user(_SESSION_TOKEN))

    assert principal["user_id"] == _USER_ID


def test_sesion_sin_mfa_configurado_pasa_el_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un usuario sin TOTP confirmado no se ve afectado por el gate."""
    _stub_session(monkeypatch, mfa_required=False)

    principal = asyncio.run(auth_routes.get_current_session_user(_SESSION_TOKEN))

    assert principal["mfa_required"] is False


def test_variante_pending_mfa_no_aplica_el_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """La variante explícita devuelve el principal aunque falte el segundo factor."""
    _stub_session(monkeypatch, mfa_required=True)

    principal = asyncio.run(auth_routes.get_session_user_pending_mfa(_SESSION_TOKEN))

    assert principal["mfa_required"] is True
    assert principal["mfa_verified_at"] is None


def test_pending_mfa_no_es_un_parametro_de_la_dependencia() -> None:
    """El bypass no debe poder invocarse desde la query string.

    Si ``allow_pending_mfa`` fuese un parámetro de la dependencia, FastAPI lo
    expondría como query param y ``?allow_pending_mfa=true`` desactivaría el
    gate desde fuera.
    """
    params = inspect.signature(auth_routes.get_current_session_user).parameters

    assert list(params) == ["session"]


def _mini_app(*routers: Any) -> TestClient:
    """App mínima con routers reales, sin el middleware ni la BD de api.app."""
    app = FastAPI()
    for router in routers:
        app.include_router(router, prefix="/api/v1")
    client = TestClient(app)
    client.cookies.set("session", _SESSION_TOKEN)
    return client


def test_analytics_con_mfa_pendiente_da_403(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un endpoint de analytics ya no es alcanzable con solo la contraseña."""
    from api.routes.analytics import router as analytics_router

    _stub_session(monkeypatch, mfa_required=True)
    client = _mini_app(analytics_router)

    assert client.get("/api/v1/analytics/overview").status_code == 403


def test_export_descarga_con_mfa_pendiente_da_403(monkeypatch: pytest.MonkeyPatch) -> None:
    """El corpus completo tampoco se descarga con la sesión a medio autenticar."""
    from api.routes.exports import router as exports_router

    _stub_session(monkeypatch, mfa_required=True)
    client = _mini_app(exports_router)

    assert client.get("/api/v1/exports/download?format=csv").status_code == 403


def test_auth_me_funciona_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    """El SPA necesita /auth/me para saber que debe pedir el TOTP."""
    _stub_session(monkeypatch, mfa_required=True)
    client = _mini_app(auth_routes.router)

    resp = client.get("/api/v1/auth/me")

    assert resp.status_code == 200
    assert resp.json()["mfa_required"] is True


def test_logout_funciona_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    """Abandonar un login a medias no puede exigir completarlo."""
    revocadas: list[str] = []
    _stub_session(monkeypatch, mfa_required=True)
    monkeypatch.setattr(sesion, "revoke_session", revocadas.append)
    client = _mini_app(auth_routes.router)

    resp = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": comun._csrf_for_session(_SESSION_TOKEN)},
    )

    assert resp.status_code == 200
    assert revocadas == [_SESSION_TOKEN]


def test_totp_verify_funciona_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    """Es la ruta donde se verifica el segundo factor: gatearla cerraría el login."""
    verificadas: list[str] = []
    _stub_session(monkeypatch, mfa_required=True)
    monkeypatch.setattr("db.rate_limits.is_mfa_locked_out", lambda *a, **kw: (False, 0.0))
    monkeypatch.setattr("db.rate_limits.clear_mfa_attempts", lambda user_id: None)
    monkeypatch.setattr(
        "db.totp.get_totp_secret",
        lambda user_id: {"secret": "JBSWY3DPEHPK3PXP", "confirmed": True},
    )
    monkeypatch.setattr("db.totp.use_totp_code", lambda user_id, secret, code: True)
    monkeypatch.setattr("db.sessions.mark_session_mfa_verified", verificadas.append)
    client = _mini_app(auth_routes.router)

    resp = client.post(
        "/api/v1/auth/totp/verify",
        json={"code": "123456"},
        headers={"X-CSRF-Token": comun._csrf_for_session(_SESSION_TOKEN)},
    )

    assert resp.status_code == 200
    assert verificadas == [_SESSION_TOKEN]


def test_totp_verify_sigue_exigiendo_csrf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Relajar el gate de MFA no relaja el CSRF de la mutación."""
    _stub_session(monkeypatch, mfa_required=True)
    client = _mini_app(auth_routes.router)

    resp = client.post("/api/v1/auth/totp/verify", json={"code": "123456"})

    assert resp.status_code == 403
    assert "CSRF" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# A2 — la API key y su propietario
#
# Que la baja revoca las credenciales está en `test_unit_admin_users.py`, y que
# la key de una cuenta desactivada da 401, en `test_unit_validar_api_key.py`.
# ---------------------------------------------------------------------------


def test_api_key_sin_propietario_no_consulta_usuarios(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las keys sin ``user_id`` (dev/tests) no pasan por la comprobación."""

    def _explota(uid: int, **kwargs: object) -> dict[str, Any] | None:
        raise AssertionError("no debe consultarse el usuario de una key sin user_id")

    record = SimpleNamespace(key_id=3, user_id=None, expires_at=None, scopes="*")
    monkeypatch.setattr(api_auth.auth_service, "lookup_active_key", lambda key_hash: record)
    monkeypatch.setattr(
        api_auth.auth_service, "get_stored_hash", lambda key_id: api_auth.hash_api_key("raw-key")
    )
    monkeypatch.setattr(api_auth.auth_service, "update_last_used", lambda key_id: None)
    monkeypatch.setattr(api_auth, "get_user_by_id", _explota)
    monkeypatch.setattr(settings, "ENV", "dev")

    ctx = asyncio.run(api_auth.require_api_key("raw-key"))

    assert ctx.user_id is None


# ---------------------------------------------------------------------------
# A3 — rotar una API key exige step-up de sesión
# ---------------------------------------------------------------------------


def test_rotate_exige_key_id_explicito() -> None:
    """Con sesión no hay key de origen implícita: hay que indicar cuál rotar."""
    with pytest.raises(HTTPException) as exc:
        me_routes.rotate_my_key(ctx={"user_id": 4, "auth_method": "session"}, key_id=None)

    assert exc.value.status_code == 400


def test_rotate_rechaza_key_de_otro_usuario(monkeypatch: pytest.MonkeyPatch) -> None:
    """El step-up prueba quién pide la rotación, no que la key sea suya."""
    monkeypatch.setattr(
        me_routes._key_repo,
        "get_rotatable",
        lambda key_id: {"user_id": 99, "name": "ajena", "scopes": "read"},
    )

    with pytest.raises(HTTPException) as exc:
        me_routes.rotate_my_key(ctx={"user_id": 4, "auth_method": "session"}, key_id=11)

    assert exc.value.status_code == 404


def test_rotate_no_resucita_una_key_revocada(monkeypatch: pytest.MonkeyPatch) -> None:
    """Una key revocada o caducada no se puede rotar.

    Mientras la rotación se autenticaba con la propia key solo se podía rotar
    una viva. Al pasar a step-up por sesión esa garantía se perdía: bastaba con
    conocer el id de una key revocada para acuñar otra activa con sus scopes,
    anulando la revocación del webhook de secret scanning de GitHub y la del
    alta de baja de un usuario. ``get_rotatable`` devuelve ``None`` para una
    key no activa, y el endpoint responde 404 sin emitir nada.
    """
    creadas: list[dict[str, Any]] = []
    monkeypatch.setattr(me_routes._key_repo, "get_rotatable", lambda key_id: None)
    monkeypatch.setattr(
        me_routes, "create_api_key", lambda **kw: (creadas.append(kw), "no-deberia")[1]
    )

    with pytest.raises(HTTPException) as exc:
        me_routes.rotate_my_key(ctx={"user_id": 4, "auth_method": "session"}, key_id=11)

    assert exc.value.status_code == 404
    assert creadas == []


def test_rotate_con_la_sesion_antigua_da_403(monkeypatch: pytest.MonkeyPatch) -> None:
    """Una sesión viva pero de hace días no rota nada: hay que volver a entrar.

    El 201 con la sesión recién abierta está en ``tests/test_me_keys_revocar.py``.
    """
    creadas: list[dict[str, Any]] = []
    _stub_session(monkeypatch, mfa_required=False)  # autenticada el 2026-08-02
    monkeypatch.setattr(
        me_routes._key_repo,
        "get_rotatable",
        lambda key_id: {"user_id": _USER_ID, "name": "mi-key", "scopes": "read"},
    )
    monkeypatch.setattr(me_routes, "set_key_expiry", lambda key_id, expires: None)
    monkeypatch.setattr(me_routes, "log_event", lambda **kw: None)
    monkeypatch.setattr(
        me_routes, "create_api_key", lambda **kw: (creadas.append(kw), "no-deberia")[1]
    )
    client = _mini_app(me_routes.router)

    resp = client.post(
        "/api/v1/me/keys/rotate?key_id=11",
        headers={"X-CSRF-Token": comun._csrf_for_session(_SESSION_TOKEN)},
    )

    assert resp.status_code == 403
    assert "Reauthenticate" in resp.json()["detail"]  # y no el 403 del CSRF
    assert creadas == []


def test_rotate_rota_la_key_propia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Camino feliz: expira la key indicada y emite una nueva para el usuario."""
    expiries: list[tuple[int, str]] = []
    creadas: list[dict[str, Any]] = []
    monkeypatch.setattr(
        me_routes._key_repo,
        "get_rotatable",
        lambda key_id: {"user_id": 4, "name": "mi-key", "scopes": "read"},
    )
    monkeypatch.setattr(
        me_routes, "set_key_expiry", lambda key_id, expires: expiries.append((key_id, expires))
    )
    monkeypatch.setattr(
        me_routes,
        "create_api_key",
        lambda **kw: (creadas.append(kw), "token-nuevo")[1],
    )
    monkeypatch.setattr(me_routes, "log_event", lambda **kw: None)

    # ``grace_days`` hay que pasarlo explícito: llamando a la función fuera de
    # FastAPI el default sigue siendo el objeto ``Query``, no el 7.
    resultado = me_routes.rotate_my_key(
        ctx={"user_id": 4, "auth_method": "session", "email": "u@example.com"},
        key_id=11,
        grace_days=7,
    )

    assert resultado.new_token == "token-nuevo"
    assert expiries[0][0] == 11
    assert creadas[0]["user_id"] == 4
    assert creadas[0]["scopes"] == "read"


@pytest.mark.parametrize(
    ("caduca_en", "acotada"),
    [(timedelta(days=1), True), (timedelta(days=365), False)],
    ids=["caduca-antes-que-la-gracia", "caduca-despues"],
)
def test_rotate_no_alarga_la_vida_de_la_key_vieja(
    monkeypatch: pytest.MonkeyPatch, caduca_en: timedelta, acotada: bool
) -> None:
    """La gracia acorta la vida de la key vieja, nunca la alarga.

    Una key que caducaba mañana, rotada con 30 días de gracia, vivía 30 días
    más; y rotarla otra vez le daba otros 30. La vieja caduca en
    ``min(caducidad actual, ahora + gracia)``.
    """
    actual = datetime.now(UTC) + caduca_en
    expiries: list[tuple[int, str]] = []
    monkeypatch.setattr(
        me_routes._key_repo,
        "get_rotatable",
        lambda key_id: {
            "user_id": 4,
            "name": "mi-key",
            "scopes": "read",
            "expires_at": actual.isoformat(),
        },
    )
    monkeypatch.setattr(
        me_routes, "set_key_expiry", lambda key_id, expires: expiries.append((key_id, expires))
    )
    monkeypatch.setattr(me_routes, "create_api_key", lambda **kw: "token-nuevo")
    monkeypatch.setattr(me_routes, "log_event", lambda **kw: None)

    resultado = me_routes.rotate_my_key(
        ctx={"user_id": 4, "auth_method": "session"}, key_id=11, grace_days=30
    )

    nueva = datetime.fromisoformat(expiries[0][1])
    assert (nueva == actual) is acotada
    assert nueva <= actual
    assert resultado.old_key_expires_at == expiries[0][1]


# ---------------------------------------------------------------------------
# A4 — is_admin de OAuth sincroniza en ambos sentidos
# ---------------------------------------------------------------------------


def test_oauth_admin_promueve_si_esta_en_la_lista(monkeypatch: pytest.MonkeyPatch) -> None:
    """Email en OAUTH_ADMIN_EMAILS → is_admin True, marcado como concesión de OAuth."""
    llamadas: list[tuple[int, bool, str | None]] = []
    monkeypatch.setattr(settings, "OAUTH_ADMIN_EMAILS", "jefe@example.com")
    monkeypatch.setattr(
        oauth,
        "set_admin",
        lambda uid, value, granted_by=None: llamadas.append((uid, value, granted_by)),
    )

    oauth._sync_oauth_admin(3, "jefe@example.com")

    assert llamadas == [(3, True, "oauth")]


def test_oauth_admin_degrada_si_salio_de_la_lista(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sacar a alguien de la lista sí le quita admin en su próximo login.

    Solo si la concesión era suya: ``admin_granted_by`` devuelve ``'oauth'``.
    """
    llamadas: list[tuple[int, bool, str | None]] = []
    monkeypatch.setattr(settings, "OAUTH_ADMIN_EMAILS", "jefe@example.com")
    monkeypatch.setattr(
        oauth,
        "set_admin",
        lambda uid, value, granted_by=None: llamadas.append((uid, value, granted_by)),
    )
    # La degradación se registra en el log, y para saber si hay algo que
    # registrar hace falta el estado previo.
    monkeypatch.setattr(oauth, "is_admin", lambda uid: True)
    monkeypatch.setattr(oauth, "admin_granted_by", lambda uid: "oauth")

    oauth._sync_oauth_admin(3, "exjefe@example.com")

    assert llamadas == [(3, False, None)]


def test_oauth_admin_no_degrada_una_concesion_del_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OAuth solo retira lo que OAuth concedió (``users.admin_granted_by``, v75)."""
    llamadas: list[tuple[int, bool, str | None]] = []
    monkeypatch.setattr(settings, "OAUTH_ADMIN_EMAILS", "jefe@example.com")
    monkeypatch.setattr(
        oauth,
        "set_admin",
        lambda uid, value, granted_by=None: llamadas.append((uid, value, granted_by)),
    )
    monkeypatch.setattr(oauth, "is_admin", lambda uid: True)
    monkeypatch.setattr(oauth, "admin_granted_by", lambda uid: "panel")

    oauth._sync_oauth_admin(3, "exjefe@example.com")

    assert llamadas == []


def test_oauth_admin_no_toca_nada_si_la_lista_esta_vacia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lista vacía significa "OAuth no gobierna el flag", no "nadie es admin"."""
    llamadas: list[tuple[int, bool]] = []
    monkeypatch.setattr(settings, "OAUTH_ADMIN_EMAILS", "")
    monkeypatch.setattr(oauth, "set_admin", lambda uid, value: llamadas.append((uid, value)))

    oauth._sync_oauth_admin(3, "quien@example.com")

    assert llamadas == []
