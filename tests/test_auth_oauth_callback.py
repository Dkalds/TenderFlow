"""Tests del endpoint ``GET /api/v1/auth/oauth/google/callback``.

Lo entrega Google con una navegación de nivel superior, no un fetch del SPA:
cualquier fallo redirige a /login?error=<slug> en vez de servir JSON crudo.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request, Response

from api.routes.auth import oauth as auth_routes
from shared import auth_core

_CALLBACK = "/api/v1/auth/oauth/google/callback"


@pytest.mark.parametrize("caso", ["mal formado", "ya usado", "sin cookie pkce"])
def test_callback_sin_un_state_valido_redirige_a_login(client, monkeypatch, caso):
    """El mismo slug para los tres; sin cookie es quien abre el enlace en otro navegador."""
    monkeypatch.setattr(auth_core, "_nonce_store", None)
    state = "not-a-valid-state" if caso == "mal formado" else auth_core.generate_oauth_state()
    if caso == "ya usado":
        auth_core._get_nonce_store().add(state.split(":")[0], 600)
    if caso != "sin cookie pkce":
        client.cookies.set("oauth_pkce", "some-verifier")

    resp = client.get(
        _CALLBACK, params={"code": "fake-code", "state": state}, follow_redirects=False
    )

    assert resp.status_code == 302
    assert resp.headers["location"].endswith("/login?error=invalid_state")
    assert "detail" not in resp.text
    cookies = resp.headers.get_list("set-cookie")
    assert any("oauth_pkce=" in c and "Max-Age=0" in c for c in cookies)


@pytest.mark.parametrize("proveedor", ["google", "microsoft"])
@pytest.mark.parametrize(
    ("vuelta", "slug"),
    [
        ({"error": "access_denied", "state": "x"}, "access_denied"),
        ({"error": "access_denied"}, "access_denied"),
        ({"error": "server_error", "error_description": "AADSTS90094 <b>"}, "oauth_failed"),
        ({"state": "x"}, "oauth_failed"),
        ({"code": "x"}, "invalid_state"),
    ],
)
def test_callback_sin_codigo_vuelve_a_login(client, proveedor, vuelta, slug):
    """Quien cancela en el proveedor vuelve sin ``code``: antes veía un 422 en JSON crudo."""
    resp = client.get(
        f"/api/v1/auth/oauth/{proveedor}/callback", params=vuelta, follow_redirects=False
    )

    assert resp.status_code == 302
    # El final entero: lo que escriba el proveedor no viaja a la pantalla.
    assert resp.headers["location"].endswith(f"/login?error={slug}")
    cookies = resp.headers.get_list("set-cookie")
    assert any("oauth_pkce=" in c and "Max-Age=0" in c for c in cookies)
    assert not any(c.startswith("session=") for c in cookies)


@pytest.fixture()
def pasos(monkeypatch) -> MagicMock:
    """Deja pasar todo lo anterior a la allowlist y apunta lo que ocurre después.

    Con la dirección denegada, ``mock_calls`` tiene que quedar vacío: ni usuario,
    ni sesión, ni telemetría de login.
    """
    doble = MagicMock()
    doble.usuario.return_value = 7
    doble.mfa.return_value = False
    doble.sesion.return_value = "csrf"

    async def run_inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    cliente = MagicMock()
    cliente.return_value.__aenter__.return_value.post = AsyncMock(
        return_value=MagicMock(status_code=200, **{"json.return_value": {"id_token": "firmado"}})
    )
    monkeypatch.setattr(auth_routes, "verify_oauth_state", lambda _state: True)
    monkeypatch.setattr(auth_routes, "oauth_state_nonce", lambda _state: "nonce")
    monkeypatch.setattr(auth_routes.httpx, "AsyncClient", cliente)
    monkeypatch.setattr(auth_routes, "get_or_create_oauth_user", doble.usuario)
    monkeypatch.setattr(auth_routes, "_sync_oauth_admin", doble.admin)
    monkeypatch.setattr(auth_routes, "_activar_invitaciones", doble.invitaciones)
    monkeypatch.setattr(auth_routes, "log_access", doble.acceso)
    monkeypatch.setattr(auth_routes, "get_users_by_email_ci", lambda *_a, **_kw: [])
    monkeypatch.setattr("db.totp.is_totp_required", doble.mfa)
    monkeypatch.setattr(auth_routes, "_set_session_cookie", doble.sesion)
    monkeypatch.setattr(auth_routes, "run_db", run_inline)
    return doble


def _entrar(monkeypatch, email: str):
    """Llama al callback con un token de Google válido para ``email``."""
    claims = {"email": email, "sub": "google-sub", "name": "Alguien"}
    monkeypatch.setattr(auth_routes, "verify_google_id_token", lambda *_a, **_kw: claims)
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": _CALLBACK,
            "headers": [],
            "client": ("testclient", 50000),
        }
    )
    return asyncio.run(
        auth_routes.google_callback(
            code="code",
            state="state",
            response=Response(),
            request=request,
            pkce_verifier="verifier",
        )
    )


def _afirma_denegado(result, pasos: MagicMock) -> None:
    assert result.status_code == 302
    assert result.headers["location"].endswith("/login?error=email_not_allowed")
    assert pasos.mock_calls == []
    cookies = result.headers.getlist("set-cookie")
    assert not any(cookie.startswith("session=") for cookie in cookies)
    assert not any("oauth_login" in cookie for cookie in cookies)


@pytest.mark.parametrize("mfa", [False, True])
def test_callback_success_sets_telemetry_cookie_only_without_mfa(monkeypatch, pasos, mfa):
    pasos.mfa.return_value = mfa
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", AsyncMock(return_value=True))

    result = _entrar(monkeypatch, "allowed@example.test")

    cookies = result.headers.getlist("set-cookie")
    assert any("oauth_login=1" in cookie for cookie in cookies) is not mfa
    assert result.headers["location"].endswith("/login?mfa=required" if mfa else "/resumen")


def test_callback_sin_acceso_redirige_sin_crear_usuario_ni_sesion(monkeypatch, pasos):
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", AsyncMock(return_value=False))
    _afirma_denegado(_entrar(monkeypatch, "nadie@example.test"), pasos)


def test_si_el_rechazo_no_se_puede_auditar_el_callback_redirige_igual(monkeypatch, pasos):
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", AsyncMock(return_value=False))
    caida = MagicMock(side_effect=RuntimeError("database unavailable"))
    monkeypatch.setattr(auth_routes, "get_users_by_email_ci", caida)

    _afirma_denegado(_entrar(monkeypatch, "nadie@example.test"), pasos)
    caida.assert_called_once()


def test_callback_con_la_tabla_de_concesiones_caida_no_deja_entrar(monkeypatch, pasos):
    """Con la función real, no un doble: lista estática que no casa y Postgres caído."""
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda _email: False)
    caida = MagicMock(side_effect=RuntimeError("database unavailable"))
    monkeypatch.setattr("db.access_grants.is_access_granted", caida)

    _afirma_denegado(_entrar(monkeypatch, "nadie@example.test"), pasos)
    caida.assert_called_once()


def test_callback_con_una_concesion_dinamica_deja_entrar(monkeypatch, pasos):
    """El otro lado del mismo camino: sin lista estática, la concesión basta."""
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda _email: False)
    monkeypatch.setattr(
        "db.access_grants.is_access_granted", lambda email: email == "concedida@example.test"
    )

    result = _entrar(monkeypatch, "concedida@example.test")

    assert result.headers["location"].endswith("/resumen")
    pasos.usuario.assert_called_once()
    pasos.sesion.assert_called_once()


@pytest.mark.parametrize("email", ["x@evil.com@example.com", "@example.com", "persona@"])
def test_callback_con_un_email_mal_formado_no_llega_a_la_allowlist(monkeypatch, pasos, email):
    """Una allowlist abierta (`*`) no puede convertir esa cadena en la identidad de nadie."""
    permitir = AsyncMock(return_value=True)
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", permitir)

    _afirma_denegado(_entrar(monkeypatch, email), pasos)
    permitir.assert_not_called()
