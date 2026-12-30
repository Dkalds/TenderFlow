"""CIMD: clientes OAuth del MCP que se identifican con la URL de su documento.

Lo que se fija: solo se descarga de los hosts permitidos, el documento tiene que
hablar de sí mismo y de un cliente público, sus ``redirect_uris`` pasan por la
allowlist del DCR y el servidor lo anuncia solo cuando está encendido.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from mcp.shared.auth import InvalidRedirectUriError
from pydantic import AnyUrl
from starlette.testclient import TestClient

from mcp_server.auth import cimd
from mcp_server.auth.google import ClienteGoogleReal
from mcp_server.auth.proveedor import REINTENTO_CIMD, TTL_CIMD, ProveedorTenderFlow
from shared.outbound_http import PinnedHttpsResponse
from tests.test_mcp_proveedor_oauth import AlmacenEnMemoria, Mundo, Reloj

pytestmark = pytest.mark.anyio

URL = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
#: Los dos documentos tal como los publica Claude (leídos el 2026-12-30).
CLAUDE: dict[str, Any] = {
    "client_id": URL,
    "client_name": "Claude",
    "client_uri": "https://claude.ai",
    "redirect_uris": [CALLBACK],
    "grant_types": [
        "authorization_code",
        "refresh_token",
        "urn:ietf:params:oauth:grant-type:jwt-bearer",
    ],
    "response_types": ["code"],
    "token_endpoint_auth_method": "none",
}
URL_CODE = "https://claude.ai/oauth/claude-code-client-metadata"
CLAUDE_CODE: dict[str, Any] = {
    "client_id": URL_CODE,
    "client_name": "Claude Code",
    "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
    "application_type": "native",
    "token_endpoint_auth_method": "none",
}


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _encendido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_CIMD_HOSTS", " Claude.ai ,")
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA", raising=False)
    monkeypatch.delenv("MCP_CLIENTES_ENABLED", raising=False)


# -- la URL ------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/oauth/doc",
        "https://claude.ai.evil.example/doc",
        "https://claude.ai@evil.example/doc",
        "https://user:pw@claude.ai/doc",  # pragma: allowlist secret
        "https://claude.ai:8443/doc",
        "http://claude.ai/doc",
        "https://claude.ai",
        "https://claude.ai/",
        "https://claude.ai/a/../b",
        "https://claude.ai/a/./b",
        "https://claude.ai/doc?x=1",
        "https://claude.ai/doc#x",
        "https://claude.ai/doc\n",
        "https://CLAUDE.ai/doc",
    ],
)
def test_url_no_admitida(url: str) -> None:
    assert not cimd.url_admitida(url)


def test_sin_hosts_no_se_admite_ninguna(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cimd.url_admitida(URL)
    monkeypatch.delenv("MCP_CIMD_HOSTS")
    assert not cimd.url_admitida(URL)


# -- el documento ------------------------------------------------------------


class _Cruda:
    def __init__(self, status: int, cuerpo: bytes) -> None:
        self.status, self._cuerpo = status, cuerpo
        self.headers = {"Content-Type": "application/json"}

    def stream(self, amt: int, decode_content: bool = True) -> Any:
        yield from (self._cuerpo[i : i + amt] for i in range(0, len(self._cuerpo), amt))

    def release_conn(self) -> None: ...

    def close(self) -> None: ...


def _servir(monkeypatch: pytest.MonkeyPatch, cuerpo: bytes, status: int = 200) -> list[Any]:
    pedidas: list[Any] = []

    def _pedir(metodo: str, url: str, **kw: Any) -> PinnedHttpsResponse:
        pedidas.append((metodo, url, kw["allowed_hosts"]))
        cruda: Any = _Cruda(status, cuerpo)
        return PinnedHttpsResponse(cruda, cruda)

    monkeypatch.setattr(cimd, "pinned_https_request", _pedir)
    return pedidas


def test_lee_el_documento_de_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    pedidas = _servir(monkeypatch, json.dumps(CLAUDE).encode())
    assert cimd.leer_documento(URL) == {
        "client_id": URL,
        "client_name": "Claude",
        "redirect_uris": [CALLBACK],
        "token_endpoint_auth_method": "none",
    }
    assert pedidas == [("GET", URL, frozenset({"claude.ai"}))]


@pytest.mark.parametrize(
    "cambio",
    [
        {"client_id": "https://claude.ai/oauth/otro"},
        {"client_id": None},
        {"token_endpoint_auth_method": "client_secret_post"},
        {"token_endpoint_auth_method": "private_key_jwt"},
        {"client_secret": "x"},  # pragma: allowlist secret
        {"redirect_uris": []},
        {"redirect_uris": CALLBACK},
        {"redirect_uris": ["no es una url"]},
        {"redirect_uris": [7]},
        {"client_name": ["Claude"]},
        {"relleno": "x" * cimd.MAX_BYTES_DOCUMENTO},
    ],
)
def test_documento_rechazado(monkeypatch: pytest.MonkeyPatch, cambio: dict[str, Any]) -> None:
    _servir(monkeypatch, json.dumps({**CLAUDE, **cambio}).encode())
    assert cimd.leer_documento(URL) is None


@pytest.mark.parametrize(
    ("status", "cuerpo"),
    [
        (302, json.dumps(CLAUDE).encode()),
        (404, b"{}"),
        (200, b"<html>"),
        (200, b"[]"),
        (200, b"[" * 5000),
        (200, b"\xff"),
    ],
)
def test_respuesta_rechazada(monkeypatch: pytest.MonkeyPatch, status: int, cuerpo: bytes) -> None:
    _servir(monkeypatch, cuerpo, status)
    assert cimd.leer_documento(URL) is None


# -- el proveedor ------------------------------------------------------------


class Publicado:
    """Lo que hay publicado en cada URL; ``None`` = no responde. Cuenta las lecturas."""

    def __init__(self) -> None:
        self.documentos: dict[str, dict[str, Any] | None] = {URL: CLAUDE, URL_CODE: CLAUDE_CODE}
        self.leidas: list[str] = []

    def __call__(self, url: str) -> dict[str, object] | None:
        self.leidas.append(url)
        d = self.documentos.get(url)
        claves = ("client_id", "client_name", "redirect_uris", "token_endpoint_auth_method")
        return None if d is None else {k: d[k] for k in claves}


@pytest.fixture()
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture()
def publicado() -> Publicado:
    return Publicado()


@pytest.fixture()
def mundo() -> Mundo:
    return Mundo()


@pytest.fixture()
def almacen(reloj: Reloj) -> AlmacenEnMemoria:
    return AlmacenEnMemoria(reloj)


@pytest.fixture()
def proveedor(
    almacen: AlmacenEnMemoria, mundo: Mundo, reloj: Reloj, publicado: Callable[..., Any]
) -> ProveedorTenderFlow:
    return ProveedorTenderFlow(
        almacen,  # type: ignore[arg-type]  # el doble del otro fichero, tipado laxo
        ClienteGoogleReal(),
        reloj=reloj,
        limitar=mundo.limitar,
        leer_cimd=publicado,
    )


async def test_el_cliente_sale_de_su_documento_y_se_guarda(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, publicado: Publicado, reloj: Reloj
) -> None:
    cliente = await proveedor.get_client(URL)
    assert cliente is not None
    assert cliente.client_name == "Claude" and cliente.client_secret is None
    assert cliente.token_endpoint_auth_method == "none"
    # Sin ámbito, el SDK rechazaría en `/authorize` el que pide el cliente.
    assert cliente.validate_scope("tenderflow:leer") == ["tenderflow:leer"]
    assert URL in almacen.clientes  # la clave foránea de los tokens

    await proveedor.get_client(URL)
    assert publicado.leidas == [URL]
    reloj.avanzar(TTL_CIMD + 1)
    await proveedor.get_client(URL)
    assert publicado.leidas == [URL, URL]


async def test_si_el_documento_deja_de_responder_vale_la_copia(
    proveedor: ProveedorTenderFlow, publicado: Publicado, reloj: Reloj
) -> None:
    await proveedor.get_client(URL)
    publicado.documentos[URL] = None
    reloj.avanzar(TTL_CIMD + 1)
    assert await proveedor.get_client(URL) is not None


async def test_un_redirect_fuera_de_la_allowlist_no_entra(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, publicado: Publicado
) -> None:
    publicado.documentos[URL] = {**CLAUDE, "redirect_uris": [CALLBACK, "https://evil.example/cb"]}
    assert await proveedor.get_client(URL) is None
    assert almacen.clientes == {}


async def test_un_host_no_permitido_ni_se_descarga_ni_vale_su_copia(
    proveedor: ProveedorTenderFlow, publicado: Publicado, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await proveedor.get_client("https://evil.example/doc") is None
    assert publicado.leidas == []
    assert await proveedor.get_client(URL) is not None
    monkeypatch.setenv("MCP_CIMD_HOSTS", "otro.example")
    assert await proveedor.get_client(URL) is None


async def test_descargar_tiene_su_propio_cupo(
    proveedor: ProveedorTenderFlow, publicado: Publicado, mundo: Mundo
) -> None:
    mundo.negadas.add("mcp:oauth:cimd")
    assert await proveedor.get_client(URL) is None
    assert publicado.leidas == []
    assert not any(clave.startswith("mcp:oauth:registro") for clave, _, _ in mundo.limites)


async def test_un_documento_caido_no_se_descarga_en_cada_uso(
    proveedor: ProveedorTenderFlow, publicado: Publicado, reloj: Reloj
) -> None:
    publicado.documentos[URL] = None
    for _ in range(3):
        assert await proveedor.get_client(URL) is None
    assert publicado.leidas == [URL]
    publicado.documentos[URL] = CLAUDE
    reloj.avanzar(REINTENTO_CIMD + 1)
    assert await proveedor.get_client(URL) is not None


async def test_claude_code_puede_escuchar_en_cualquier_puerto(
    proveedor: ProveedorTenderFlow,
) -> None:
    """Publica su loopback sin puerto (RFC 8252 §7.3): con la comparación exacta no entraba."""
    cliente = await proveedor.get_client(URL_CODE)
    assert cliente is not None
    for bueno in ("http://localhost:33418/callback", "http://127.0.0.1:5000/callback"):
        assert cliente.validate_redirect_uri(AnyUrl(bueno)) == AnyUrl(bueno)
    for malo in (
        "http://localhost:33418/otra",
        "http://localhost:33418/callback?x=1",
        "http://localhost@evil.example:80/callback",
        "http://evil.example/callback",
        "https://localhost:33418/callback",
    ):
        with pytest.raises(InvalidRedirectUriError):
            cliente.validate_redirect_uri(AnyUrl(malo))


# -- los metadatos -----------------------------------------------------------


@pytest.mark.parametrize("encendido", [True, False])
def test_se_anuncia_solo_si_esta_encendido(
    monkeypatch: pytest.MonkeyPatch, encendido: bool
) -> None:
    from mcp_server.servidor import crear_app

    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example")
    ruta = "/.well-known/oauth-authorization-server"
    monkeypatch.setenv("MCP_CIMD_HOSTS", "")
    # Sin `with`: el ciclo de vida (purga, pools) no hace falta para leer metadatos.
    sin_cimd = TestClient(crear_app(), base_url="https://mcp.example").get(ruta).json()
    assert "client_id_metadata_document_supported" not in sin_cimd
    if encendido:
        monkeypatch.setenv("MCP_CIMD_HOSTS", "claude.ai")
        con_cimd = TestClient(crear_app(), base_url="https://mcp.example").get(ruta).json()
        assert con_cimd == {**sin_cimd, "client_id_metadata_document_supported": True}


def test_el_consentimiento_ensena_el_dominio_del_documento() -> None:
    from mcp_server.auth.proveedor import ConsentimientoPendiente
    from mcp_server.servidor import _pagina_consentimiento

    pagina = _pagina_consentimiento(
        ConsentimientoPendiente(
            token="t",
            email="ana@empresa.example",
            client_id=URL,
            client_name="Claude",
            redirect_uri=CALLBACK,
            scopes=("tenderflow:leer",),
            requiere_totp=False,
        )
    )
    assert "<strong>Claude (claude.ai)</strong>" in bytes(pagina.body).decode()
