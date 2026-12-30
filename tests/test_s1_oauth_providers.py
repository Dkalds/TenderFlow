"""Proveedores OIDC: Microsoft entra, y Google entra igual que antes."""

from __future__ import annotations

import asyncio
import urllib.parse
from importlib import import_module
from typing import Any

import pytest
from fastapi import HTTPException, Response

from api.routes.auth import oauth as auth_routes
from tests.oidc_comun import (
    CLIENT_ID,
    CORREO,
    DISCOVERY,
    NONCE,
    Canje,
    canje,  # noqa: F401 -- fixture
    microsoft_configurado,  # noqa: F401 -- fixture
    volver_del_proveedor,
)

MICROSOFT = auth_routes._PROVIDERS["microsoft"]
GOOGLE = auth_routes._PROVIDERS["google"]


@pytest.fixture()
def proveedores(monkeypatch, request) -> list[str]:
    """El callback sin BD; devuelve los proveedores con los que se da de alta la cuenta."""
    request.getfixturevalue("canje")
    altas: list[str] = []

    async def run_inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    def alta(**kwargs: Any) -> int:
        altas.append(kwargs["oauth_provider"])
        return 7

    monkeypatch.setattr(auth_routes, "get_or_create_oauth_user", alta)
    monkeypatch.setattr(auth_routes, "_sync_oauth_admin", lambda *_args: None)
    monkeypatch.setattr(auth_routes, "_activar_invitaciones", lambda *_args: None)
    monkeypatch.setattr(auth_routes, "log_access", lambda **_kwargs: None)
    monkeypatch.setattr("db.totp.is_totp_required", lambda _user_id: False)
    monkeypatch.setattr(auth_routes, "_set_session_cookie", lambda *_args: "csrf")
    monkeypatch.setattr(auth_routes, "run_db", run_inline)
    return altas


def test_los_proveedores_coinciden_con_el_check_de_la_migracion():
    """Un proveedor que la BD rechaza duplicaría la identidad de una persona."""
    migracion = import_module("db.alembic.versions.v105_users_oauth_provider")
    assert migracion._PROVIDERS == auth_routes.OAUTH_PROVIDERS


def test_un_proveedor_desconocido_es_404():
    with pytest.raises(HTTPException) as exc:
        auth_routes._provider_or_404("okta")

    assert exc.value.status_code == 404


# ── Correo del token ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("claims", "esperado"),
    [
        ({"email": "a@empresa.test"}, "a@empresa.test"),
        ({"email": "Ana@Empresa.TEST"}, "ana@empresa.test"),
        # Entra ID con cuenta de trabajo: sin `email`, el UPN es la identidad.
        ({"preferred_username": "b@empresa.test"}, "b@empresa.test"),
        ({"upn": "c@empresa.test"}, "c@empresa.test"),
        ({"preferred_username": "solo-un-nombre"}, ""),
        ({}, ""),
        # «Lo que va tras el último `@`» sería un dominio ajeno a la cuenta.
        ({"email": "x@evil.com@empresa.test"}, ""),
        ({"email": "@empresa.test"}, ""),
        ({"email": "persona@"}, ""),
        ({"preferred_username": "x@evil.com@empresa.test"}, ""),
        # Mal formado el primer claim con `@`, no se sigue buscando otro que sí entre.
        ({"email": "x@evil.com@empresa.test", "preferred_username": "b@empresa.test"}, ""),
    ],
)
def test_email_from_claims(claims, esperado):
    assert auth_routes._email_from_claims(claims) == esperado


def test_cada_proveedor_toma_el_correo_solo_de_email():
    """`preferred_username` y `upn` los escribe el tenant: no deciden nada (ADR-037)."""
    assert MICROSOFT.claims_de_correo == ("email",)
    assert MICROSOFT.claim_correo_verificado == "xms_edov"
    assert GOOGLE.claim_correo_verificado is None
    for claims, claims_de_correo, esperado in (
        ({"preferred_username": "b@empresa.test"}, MICROSOFT.claims_de_correo, ""),
        ({"upn": "c@empresa.test"}, MICROSOFT.claims_de_correo, ""),
        ({"email": "a@empresa.test"}, GOOGLE.claims_de_correo, "a@empresa.test"),
    ):
        assert auth_routes._email_from_claims(claims, claims_de_correo) == esperado


# ── Authorize ───────────────────────────────────────────────────────────────


def test_el_redirect_uri_de_microsoft_deriva_del_de_google(monkeypatch):
    raiz = "https://api.example.test/api/v1/auth/oauth"
    monkeypatch.setattr(auth_routes.settings, "OAUTH_REDIRECT_URI", f"{raiz}/google/callback")

    assert auth_routes._provider_redirect_uri(GOOGLE) == f"{raiz}/google/callback"
    assert auth_routes._provider_redirect_uri(MICROSOFT) == f"{raiz}/microsoft/callback"


@pytest.mark.usefixtures("microsoft_configurado")
def test_authorize_de_microsoft_usa_el_endpoint_del_descubrimiento():
    response = Response()

    resultado = asyncio.run(auth_routes.oauth_authorize("microsoft", response))

    endpoint, _, query = resultado.authorization_url.partition("?")
    params = urllib.parse.parse_qs(query)
    assert endpoint == DISCOVERY["authorization_endpoint"]
    assert params["client_id"] == [CLIENT_ID]
    assert params["code_challenge_method"] == ["S256"]
    assert params["scope"] == ["openid email profile"]
    assert params["nonce"] and params["state"]
    # El verifier PKCE solo viaja al callback de SU proveedor.
    assert "Path=/api/v1/auth/oauth/microsoft" in response.headers["set-cookie"]


def test_authorize_de_microsoft_sin_configurar_responde_501(monkeypatch):
    monkeypatch.delenv("OAUTH_MICROSOFT_CLIENT_ID", raising=False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth_routes.oauth_authorize("microsoft", Response()))

    assert exc.value.status_code == 501


def test_regresion_authorize_de_google_no_cambia(monkeypatch):
    monkeypatch.setattr(auth_routes.settings, "GOOGLE_CLIENT_ID", "google-id")
    monkeypatch.setattr(
        auth_routes,
        "fetch_discovery_document",
        lambda _url: pytest.fail("Google no sale a un documento de descubrimiento"),
    )
    response = Response()

    resultado = asyncio.run(auth_routes.google_authorize(response))

    endpoint, _, query = resultado.authorization_url.partition("?")
    params = urllib.parse.parse_qs(query)
    assert endpoint == "https://accounts.google.com/o/oauth2/v2/auth"
    assert params["access_type"] == ["online"]
    assert params["prompt"] == ["select_account"]
    assert params["client_id"] == ["google-id"]
    assert "Path=/api/v1/auth/oauth/google" in response.headers["set-cookie"]


# ── Callback ────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("microsoft_configurado")
def test_callback_de_microsoft_sobre_un_descubrimiento_simulado(monkeypatch, proveedores):
    verificados: list[tuple[str, dict[str, Any]]] = []

    def _verify(raw: str, **kwargs: Any) -> dict[str, str]:
        verificados.append((raw, kwargs))
        return {"email": CORREO, "sub": "ms-sub", "name": "Persona"}

    monkeypatch.setattr(auth_routes, "verify_oidc_id_token", _verify)

    resultado = volver_del_proveedor(provider="microsoft")

    assert resultado.status_code == 302
    assert resultado.headers["location"].endswith("/resumen")
    assert Canje.url == DISCOVERY["token_endpoint"]
    assert verificados == [
        (
            "token-firmado",
            {
                "jwks_uri": DISCOVERY["jwks_uri"],
                "issuer": DISCOVERY["issuer"],
                "audience": CLIENT_ID,
                "expected_nonce": NONCE,
                "email_verified_claim": "xms_edov",
            },
        )
    ]
    assert proveedores == ["microsoft"]
    cookies = resultado.headers.getlist("set-cookie")
    # Quien lee la cookie histórica la compara contra `oauth_login=1` exacto.
    assert any(c.startswith("oauth_login=1;") for c in cookies)
    assert any(c.startswith("oauth_login_provider=microsoft;") for c in cookies)
    assert not any(CORREO in c for c in cookies)


@pytest.mark.usefixtures("microsoft_configurado")
def test_un_callback_de_microsoft_sin_email_no_entra(monkeypatch, proveedores):
    monkeypatch.setattr(
        auth_routes,
        "verify_oidc_id_token",
        lambda *_a, **_k: {"preferred_username": CORREO, "sub": "ms-sub"},
    )

    resultado = volver_del_proveedor(provider="microsoft")

    assert resultado.headers["location"].endswith("/login?error=email_not_allowed")
    assert proveedores == []


def test_regresion_callback_de_google_sigue_usando_su_verificador(monkeypatch, proveedores):
    monkeypatch.setattr(auth_routes.settings, "GOOGLE_CLIENT_ID", "google-id")
    verificados: list[tuple[str, dict[str, Any]]] = []

    def _verify_google(raw: str, **kwargs: Any) -> dict[str, str]:
        verificados.append((raw, kwargs))
        return {"email": CORREO, "sub": "google-sub", "name": "Persona"}

    monkeypatch.setattr(auth_routes, "verify_google_id_token", _verify_google)
    monkeypatch.setattr(
        auth_routes,
        "verify_oidc_id_token",
        lambda *_a, **_k: pytest.fail("Google no pasa por el verificador genérico"),
    )

    resultado = volver_del_proveedor(auth_routes.google_callback)

    assert resultado.status_code == 302
    assert resultado.headers["location"].endswith("/resumen")
    assert verificados == [("token-firmado", {"audience": "google-id", "expected_nonce": NONCE})]
    assert proveedores == ["google"]
    assert Canje.url == "https://oauth2.googleapis.com/token"
