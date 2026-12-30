"""Un Entra ID de prueba: tokens firmados, su JWKS y el callback con el canje simulado.

Los tokens llevan firma RSA de verdad: sin ella se probaría la lógica de claims,
pero no que un token fabricado se rechaza.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, ClassVar

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import Request, Response

from api.routes.auth import oauth as auth_routes
from shared import identity

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT_ID = "microsoft-client-id"
NONCE = "nonce-de-prueba"
CORREO = "persona@empresa.test"
DISCOVERY = {
    "issuer": "https://login.microsoftonline.com/{tenantid}/v2.0",
    "authorization_endpoint": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
    "token_endpoint": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
    "jwks_uri": "https://login.microsoftonline.com/common/discovery/v2.0/keys",
}
_KID = "kid-de-prueba"


def _b64u(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode("ascii")


def _b64u_uint(valor: int) -> str:
    return _b64u(valor.to_bytes((valor.bit_length() + 7) // 8, "big"))


@pytest.fixture()
def clave_rsa(monkeypatch: pytest.MonkeyPatch) -> rsa.RSAPrivateKey:
    """Clave efímera cuyo JWK sirve el proveedor, en vez de salir a la red."""
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numeros = clave.public_key().public_numbers()
    jwk = {"kid": _KID, "kty": "RSA", "n": _b64u_uint(numeros.n), "e": _b64u_uint(numeros.e)}
    monkeypatch.setattr(identity, "_http_get_json", lambda _url: {"keys": [jwk]})
    identity.reset_oidc_caches()
    return clave


def firmar(clave: rsa.RSAPrivateKey, claims: dict[str, Any], *, kid: str = _KID) -> str:
    cabecera = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    partes = ".".join(_b64u(json.dumps(parte).encode()) for parte in (cabecera, claims))
    firma = clave.sign(partes.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{partes}.{_b64u(firma)}"


def claims_de_entra(**cambios: Any) -> dict[str, Any]:
    """Un token válido con el correo acreditado; un cambio a ``None`` quita el claim."""
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "tid": TENANT,
        "aud": CLIENT_ID,
        "sub": "sub-de-entra",
        "exp": int(time.time()) + 600,
        "nonce": NONCE,
        "email": CORREO,
        "xms_edov": True,
        **cambios,
    }
    return {claim: valor for claim, valor in claims.items() if valor is not None}


class Canje:
    """Sustituye a ``httpx.AsyncClient`` en el canje del código por el token."""

    status_code = 200
    id_token: ClassVar[str] = "token-firmado"
    url: ClassVar[str] = ""

    def __init__(self, **_kwargs: object) -> None:
        pass

    async def __aenter__(self) -> Canje:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def post(self, url: str, **_kwargs: object) -> Canje:
        Canje.url = url
        return self

    def json(self) -> dict[str, str]:
        return {"id_token": self.id_token}


@pytest.fixture()
def microsoft_configurado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OAUTH_MICROSOFT_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OAUTH_MICROSOFT_CLIENT_SECRET", "microsoft-secret")
    monkeypatch.setenv("OAUTH_MICROSOFT_TENANT", "common")
    monkeypatch.setattr(auth_routes, "fetch_discovery_document", lambda _url: dict(DISCOVERY))


@pytest.fixture()
def canje(monkeypatch: pytest.MonkeyPatch) -> None:
    """State válido, correo en la allowlist y canje simulado: queda verificar el token."""

    async def permitido(_email: str) -> bool:
        return True

    monkeypatch.setattr(auth_routes, "verify_oauth_state", lambda _state: True)
    monkeypatch.setattr(auth_routes, "oauth_state_nonce", lambda _state: NONCE)
    monkeypatch.setattr(auth_routes, "_oauth_access_allowed", permitido)
    monkeypatch.setattr(auth_routes.httpx, "AsyncClient", Canje)


def volver_del_proveedor(ruta: Any = auth_routes.oauth_callback, **kwargs: Any) -> Response:
    """Llama a la ruta del callback como la llama el navegador al volver."""
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/oauth/microsoft/callback",
        "headers": [],
        "client": ("testclient", 50000),
    }
    return asyncio.run(
        ruta(
            code="code",
            state="state",
            response=Response(),
            request=Request(scope),
            pkce_verifier="verifier",
            **kwargs,
        )
    )
