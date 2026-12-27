"""Un asistente (Claude, ChatGPT…) de mentira que se conecta al MCP como lo haría uno real.

Recorre OAuth 2.1 por HTTP contra la app de verdad: se registra, pide autorización,
vuelve de Google, aprueba en la pantalla de consentimiento y canjea el código con
PKCE. Lo único falso es Google. Necesita Postgres.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp_types.version import LATEST_HANDSHAKE_VERSION
from starlette.testclient import TestClient

URL_MCP = "http://localhost:8080"
REDIRECT = "https://claude.ai/api/mcp/auth_callback"


@contextmanager
def servidor_mcp(monkeypatch: pytest.MonkeyPatch, *, clientes: bool = True) -> Iterator[TestClient]:
    """La app del MCP en marcha. Google devuelve la cuenta cuyo correo va en ``code``."""
    from mcp_server.auth.google import ClienteGoogleReal, IdentidadGoogle
    from mcp_server.servidor import crear_app
    from services.rate_limiting import reset_rate_limiter

    async def identidad(self: ClienteGoogleReal, code: str, nonce: str) -> IdentidadGoogle:
        return IdentidadGoogle(email=code, sub=f"sub-{code}")

    monkeypatch.setattr(ClienteGoogleReal, "identidad", identidad)
    monkeypatch.setenv("MCP_PUBLIC_URL", URL_MCP)
    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", f"{URL_MCP}/oauth/google/callback")
    monkeypatch.setenv("MCP_CLIENTES_ENABLED", "true" if clientes else "false")
    reset_rate_limiter()
    with TestClient(crear_app(), base_url=URL_MCP, follow_redirects=False) as http:
        yield http
    reset_rate_limiter()


@dataclass
class Asistente:
    """Un cliente MCP registrado y, tras :meth:`conectar`, con sus tokens."""

    http: TestClient
    ruta: str = "/equipo/mcp"
    client_id: str = ""
    access: str = ""
    refresh: str = ""
    #: La última pantalla de consentimiento que vio la persona.
    pantalla: str = ""

    def registrar(self, scope: str | None = None) -> Any:
        cuerpo: dict[str, Any] = {
            "client_name": "Claude",
            "redirect_uris": [REDIRECT],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
        }
        if scope is not None:
            cuerpo["scope"] = scope
        r = self.http.post("/register", json=cuerpo)
        if r.status_code == 201:
            self.client_id = r.json()["client_id"]
        return r

    def autorizar(
        self, email: str, *, scope: str | None = "tenderflow:organizacion", recurso: str | None = ""
    ) -> tuple[Any, str]:
        """``/authorize`` y la vuelta de Google: ``(respuesta, verificador PKCE)``."""
        verificador = secrets.token_urlsafe(48)
        desafio = (
            base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": desafio,
            "code_challenge_method": "S256",
            "state": "estado",
        }
        if scope is not None:
            params["scope"] = scope
        if recurso is not None:
            params["resource"] = recurso or f"{URL_MCP}{self.ruta}"
        ida = self.http.get("/authorize", params=params)
        assert ida.status_code == 302, ida.text
        destino = parse_qs(urlsplit(ida.headers["location"]).query)
        if "error" in destino:
            return ida, verificador
        vuelta = self.http.get(
            "/oauth/google/callback", params={"state": destino["state"][0], "code": email}
        )
        return vuelta, verificador

    def aprobar(self, pagina: str, organization_id: int | None) -> Any:
        token = re.search(r"name='token' value='([^']+)'", pagina)
        assert token is not None, pagina
        datos = {"token": token.group(1), "accion": "aprobar"}
        if organization_id is not None:
            datos["organization_id"] = str(organization_id)
        return self.http.post("/oauth/consentimiento", data=datos, headers={"Origin": URL_MCP})

    def conectar(self, email: str, organization_id: int) -> None:
        if not self.client_id:
            assert self.registrar().status_code == 201
        vuelta, verificador = self.autorizar(email)
        assert vuelta.status_code == 200, vuelta.text
        self.pantalla = vuelta.text
        aprobada = self.aprobar(vuelta.text, organization_id)
        assert aprobada.status_code in (302, 303), aprobada.text
        codigo = parse_qs(urlsplit(aprobada.headers["location"]).query)["code"][0]
        canje = self.pedir_token(
            grant_type="authorization_code",
            code=codigo,
            redirect_uri=REDIRECT,
            code_verifier=verificador,
        )
        assert canje.status_code == 200, canje.text
        self.access, self.refresh = canje.json()["access_token"], canje.json()["refresh_token"]

    def pedir_token(self, **datos: str) -> Any:
        return self.http.post("/token", data={"client_id": self.client_id, **datos})

    def rpc(self, metodo: str, params: dict[str, Any], *, ruta: str | None = None) -> Any:
        """La respuesta HTTP tal cual: que sea 401 es lo que miran varios tests."""
        return self.http.post(
            ruta or self.ruta,
            headers={
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": LATEST_HANDSHAKE_VERSION,
                "Authorization": f"Bearer {self.access}",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params},
        )

    def herramientas(self) -> set[str]:
        r = self.rpc("tools/list", {})
        assert r.status_code == 200, r.text
        return {t["name"] for t in r.json()["result"]["tools"]}

    def preguntar(self, herramienta: str, **argumentos: Any) -> dict[str, Any]:
        """El ``structuredContent`` de una llamada que tiene que salir bien."""
        r = self.rpc("tools/call", {"name": herramienta, "arguments": argumentos})
        assert r.status_code == 200, r.text
        resultado = r.json()["result"]
        assert not resultado.get("isError"), resultado
        estructurado: dict[str, Any] = resultado["structuredContent"]
        return estructurado

    def error_de(self, herramienta: str, **argumentos: Any) -> str:
        """El texto de error de una llamada que tiene que fallar."""
        r = self.rpc("tools/call", {"name": herramienta, "arguments": argumentos})
        assert r.status_code == 200, r.text
        resultado = r.json()["result"]
        assert resultado["isError"] is True, resultado
        return str(resultado["content"][0]["text"])
