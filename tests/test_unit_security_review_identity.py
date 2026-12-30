"""MFA pendiente y rotación de claves, sin Postgres: se sustituye la capa ``db``.

La baja de una cuenta, la clave de un usuario desactivado y el flag de admin de OAuth
están en ``test_unit_admin_users.py``, ``test_unit_validar_api_key.py`` y
``test_admin_grant_provenance.py``.
"""

from __future__ import annotations

import asyncio
import inspect
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.routes.admin_users as admin_users
import api.routes.auth as auth_routes
import api.routes.me as me_routes
from api.routes.analytics import router as analytics_router
from api.routes.auth import comun, oauth, sesion
from api.routes.exports import router as exports_router

_SESSION_TOKEN = "tok-de-prueba"  # pragma: allowlist secret

# ── El gate de MFA vive en la dependencia base ───────────────────────────────


def _sesion(monkeypatch: pytest.MonkeyPatch, **campos: Any) -> None:
    """Sustituye la consulta de sesión; por defecto, con el segundo factor pendiente."""
    principal = {
        "user_id": 7,
        "authenticated_at": "2026-08-02T00:00:00+00:00",
        "mfa_verified_at": None,
        "id": 7,
        "email": "usuario@example.com",
        "display_name": "Usuario",
        "is_admin": False,
        "mfa_required": True,
        **campos,
    }
    monkeypatch.setattr(comun, "validate_session_principal", lambda _token: principal)


@pytest.mark.parametrize(
    "campos",
    [{"mfa_verified_at": "2026-08-02T00:05:00+00:00"}, {"mfa_required": False}],
    ids=["verificado", "sin mfa"],
)
def test_sin_nada_pendiente_se_pasa_el_gate(
    monkeypatch: pytest.MonkeyPatch, campos: dict[str, Any]
) -> None:
    _sesion(monkeypatch, **campos)
    assert asyncio.run(auth_routes.get_current_session_user(_SESSION_TOKEN))["user_id"] == 7


def test_el_bypass_no_es_un_parametro_de_la_dependencia() -> None:
    """FastAPI lo expondría como query param y se desactivaría el gate desde fuera."""
    params = inspect.signature(auth_routes.get_current_session_user).parameters
    assert list(params) == ["session"]


def _pedir(metodo: str, ruta: str, *, csrf: bool = False, **kwargs: Any) -> httpx.Response:
    """Contra los routers reales, sin el middleware ni la BD de ``api.app``."""
    app = FastAPI()
    for router in (analytics_router, exports_router, auth_routes.router):
        app.include_router(router)
    cabeceras = {"X-CSRF-Token": comun._csrf_for_session(_SESSION_TOKEN)} if csrf else {}
    client = TestClient(app, cookies={"session": _SESSION_TOKEN}, headers=cabeceras)
    return client.request(metodo, ruta, **kwargs)


@pytest.mark.parametrize("ruta", ["/analytics/overview", "/exports/download?format=csv"])
def test_con_mfa_pendiente_no_se_llega_a_los_datos(
    monkeypatch: pytest.MonkeyPatch, ruta: str
) -> None:
    _sesion(monkeypatch)
    assert _pedir("GET", ruta).status_code == 403


def test_auth_me_funciona_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    """El SPA lo necesita para saber que debe pedir el código."""
    _sesion(monkeypatch)
    resp = _pedir("GET", "/auth/me")
    assert resp.status_code == 200
    assert resp.json()["mfa_required"] is True


def test_logout_funciona_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    """Abandonar un login a medias no puede exigir completarlo."""
    revocadas: list[str] = []
    _sesion(monkeypatch)
    monkeypatch.setattr(sesion, "revoke_session", revocadas.append)

    assert _pedir("POST", "/auth/logout", csrf=True).status_code == 200
    assert revocadas == [_SESSION_TOKEN]


def test_totp_verify_exige_csrf_tambien_con_mfa_pendiente(monkeypatch: pytest.MonkeyPatch) -> None:
    _sesion(monkeypatch)
    resp = _pedir("POST", "/auth/totp/verify", json={"code": "123456"})
    assert resp.status_code == 403
    assert "CSRF" in resp.json()["detail"]


def test_la_baja_administrativa_audita_cuantas_credenciales_cerro() -> None:
    cuentas = {"revoke_all_sessions": 2, "revoke_all_api_keys_for_user": 3, "revocar_tokens_mcp": 1}
    with patch.multiple(
        admin_users,
        get_user_by_id=MagicMock(return_value={"id": 5}),
        deactivate_user=MagicMock(),
        log_event=(auditoria := MagicMock()),
        **{nombre: MagicMock(return_value=n) for nombre, n in cuentas.items()},
    ):
        baja = admin_users.DeactivateBody(action="deactivate")
        assert admin_users.admin_deactivate_user(5, baja, admin={"user_id": 1}).status == "ok"

    assert auditoria.call_args.kwargs["detail"] == {
        "action": "deactivate",
        "sessions_revoked": 2,
        "api_keys_revoked": 3,
        "mcp_tokens_revoked": 1,
    }


def test_sin_lista_de_admins_oauth_no_retira_ni_lo_que_concedio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lista vacía es «OAuth no gobierna el flag», no «nadie es admin»."""
    monkeypatch.setattr(oauth.settings, "OAUTH_ADMIN_EMAILS", "")
    monkeypatch.setattr(oauth, "is_admin", lambda _uid: True)
    monkeypatch.setattr(oauth, "admin_granted_by", lambda _uid: "oauth")
    monkeypatch.setattr(oauth, "set_admin", set_admin := MagicMock())

    oauth._sync_oauth_admin(3, "quien@example.com")

    set_admin.assert_not_called()


# ── Rotar una API key exige step-up de sesión y que sea propia ───────────────


@pytest.fixture
def claves(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Lo que ``rotate_my_key`` lee y escribe; la clave es del usuario 4."""
    dobles = MagicMock()
    dobles.get_rotatable.return_value = {"user_id": 4, "name": "mi-key", "scopes": "read"}
    dobles.create_api_key.return_value = "token-nuevo"
    monkeypatch.setattr(me_routes._key_repo, "get_rotatable", dobles.get_rotatable)
    for nombre in ("set_key_expiry", "create_api_key", "log_event"):
        monkeypatch.setattr(me_routes, nombre, getattr(dobles, nombre))
    return dobles


def _rotar(key_id: int | None = 11, grace_days: int = 7) -> Any:
    ctx = {"user_id": 4, "auth_method": "session", "is_admin": False}
    return me_routes.rotate_my_key(ctx=ctx, key_id=key_id, grace_days=grace_days)


@pytest.mark.parametrize(
    ("key_id", "clave", "status"),
    [
        # Con sesión no hay clave de origen implícita.
        pytest.param(None, None, 400, id="sin decir cuál"),
        pytest.param(11, {"user_id": 99, "name": "x", "scopes": "read"}, 404, id="ajena"),
        # Acuñar otra a partir de una revocada anularía la revocación.
        pytest.param(11, None, 404, id="revocada o caducada"),
        pytest.param(11, {"user_id": 4, "name": "ops", "scopes": "*"}, 403, id="admin degradado"),
    ],
)
def test_no_se_rota_lo_que_no_se_puede(
    claves: MagicMock, key_id: int | None, clave: dict[str, Any] | None, status: int
) -> None:
    claves.get_rotatable.return_value = clave
    with pytest.raises(HTTPException) as exc:
        _rotar(key_id)

    assert exc.value.status_code == status
    claves.create_api_key.assert_not_called()


def test_rotar_usa_step_up_de_sesion() -> None:
    ctx = inspect.signature(me_routes.rotate_my_key).parameters["ctx"]
    assert ctx.default.dependency.__name__ == "require_recent_session"


@pytest.mark.parametrize(
    ("caduca_en", "vive"),
    [(1, 1), (365, 30), (None, 30)],
    ids=["caduca-antes-que-la-gracia", "caduca-despues", "no-caducaba"],
)
def test_rotar_emite_una_nueva_y_nunca_alarga_la_vida_de_la_vieja(
    claves: MagicMock, caduca_en: int | None, vive: int
) -> None:
    """La vieja caduca en ``min(caducidad actual, ahora + gracia)``."""
    ahora = datetime.now(UTC)
    if caduca_en:
        actual = ahora + timedelta(days=caduca_en)
        claves.get_rotatable.return_value["expires_at"] = actual.isoformat()

    resultado = _rotar(grace_days=30)

    assert resultado.new_token == "token-nuevo"
    nueva = claves.create_api_key.call_args.kwargs
    assert (nueva["user_id"], nueva["scopes"]) == (4, "read")
    ((key_id, caduca),) = [llamada.args for llamada in claves.set_key_expiry.call_args_list]
    assert key_id == 11
    sobra = datetime.fromisoformat(caduca) - ahora - timedelta(days=vive)
    assert timedelta(0) <= sobra < timedelta(minutes=1)
    assert resultado.old_key_expires_at == caduca
