"""Proveedor OAuth 2.1 del MCP interno (``mcp_server/auth``), sin Postgres ni Google.

Qué se fija
-----------
- DCR solo acepta ``redirect_uris`` https o de loopback (``localhost`` /
  ``127.0.0.1``) en http.
- ``/authorize`` guarda la petición y manda a Google con un ``state`` firmado;
  el callback la consume una vez y solo emite código a un admin activo con
  acceso OAuth permitido. Cualquier otro vuelve al cliente con
  ``error=access_denied`` y su ``state`` original.
- Código de 60 s y un solo uso; access de 1 h; refresh de 30 días con rotación;
  reutilizar un refresh revoca la familia (también el access vigente).
- El access token cae en cuanto el usuario deja de ser admin (caché de 60 s).
- La auditoría registra lo que pasó sin un solo valor de token.

``AlmacenEnMemoria`` reproduce la semántica de ``db/mcp_oauth.py`` (familias,
revocación por reutilización) con el reloj inyectado para la caducidad. El
mismo flujo contra Postgres está en ``tests/test_mcp_proveedor_oauth_integration.py``,
y al final de este fichero pasa por los handlers reales del SDK.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

import httpx2 as httpx
import pytest
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationParams,
    AuthorizeError,
    IdentityAssertionParams,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl

from db.mcp_oauth import TipoToken, TokenNuevo, hash_token
from mcp_server.auth.google import ClienteGoogleReal, IdentidadGoogle
from mcp_server.auth.proveedor import AlmacenOAuth, ProveedorTenderFlow

pytestmark = pytest.mark.anyio

REDIRECT = "https://claude.ai/api/mcp/auth_callback"
RESOURCE = "https://mcp.tenderflow.example/mcp"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


# ---------------------------------------------------------------------------
# Dobles
# ---------------------------------------------------------------------------


class Reloj:
    """Reloj inyectable: arranca en la hora real (el SDK compara con ``time.time``)."""

    def __init__(self) -> None:
        self.ahora = time.time()

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


class AlmacenEnMemoria:
    """Mismo contrato que ``db/mcp_oauth.py``; la caducidad se mide con el reloj inyectado."""

    def __init__(self, reloj: Callable[[], float]) -> None:
        self._reloj = reloj
        self.clientes: dict[str, dict[str, Any]] = {}
        self.tokens: dict[str, dict[str, Any]] = {}  # por sha256: nunca el token en claro

    def _ahora(self) -> datetime:
        return datetime.fromtimestamp(self._reloj(), UTC)

    def _vigente(self, fila: Mapping[str, Any]) -> bool:
        return fila["revoked_at"] is None and fila["expires_at"] > self._ahora()

    def _de(self, token: str, kind: TipoToken) -> dict[str, Any] | None:
        fila = self.tokens.get(hash_token(token))
        return fila if fila is not None and fila["kind"] == kind else None

    def guardar_cliente(
        self,
        client_id: str,
        client_name: str | None,
        redirect_uris: list[str],
        datos: Mapping[str, object],
    ) -> None:
        self.clientes[client_id] = {
            "client_id": client_id,
            "client_name": client_name,
            "redirect_uris": list(redirect_uris),
            "datos": json.loads(json.dumps(dict(datos))),
        }

    def obtener_cliente(self, client_id: str) -> dict[str, Any] | None:
        fila = self.clientes.get(client_id)
        return None if fila is None else dict(fila)

    def guardar_token(
        self,
        token: str,
        *,
        kind: TipoToken,
        client_id: str,
        user_id: int | None,
        family_id: str | None,
        scopes: list[str],
        datos: Mapping[str, object] | None,
        expires_at: datetime,
    ) -> None:
        assert expires_at.tzinfo is not None
        assert client_id in self.clientes  # la FK de verdad
        self.tokens[hash_token(token)] = {
            "token_hash": hash_token(token),
            "kind": kind,
            "client_id": client_id,
            "user_id": user_id,
            "family_id": family_id,
            "scopes": list(scopes),
            "datos": None if datos is None else json.loads(json.dumps(dict(datos))),
            "expires_at": expires_at,
            "revoked_at": None,
        }

    def obtener_token(self, token: str, kind: TipoToken) -> dict[str, Any] | None:
        fila = self._de(token, kind)
        return dict(fila) if fila is not None and self._vigente(fila) else None

    def buscar_token(self, token: str, kind: TipoToken) -> dict[str, Any] | None:
        fila = self._de(token, kind)
        return None if fila is None else dict(fila)

    def consumir_token(
        self, token: str, kind: Literal["pendiente"]
    ) -> tuple[dict[str, Any] | None, bool]:
        fila = self._de(token, kind)
        if fila is not None and self._vigente(fila):
            fila["revoked_at"] = self._ahora()
            return dict(fila), False
        return None, fila is not None and fila["revoked_at"] is not None

    def consumir_y_emitir(
        self,
        token: str,
        kind: Literal["code", "refresh"],
        nuevos: Sequence[TokenNuevo],
        *,
        family_id: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        if family_id is not None and kind != "code":
            raise ValueError("family_id solo se admite al canjear un code")
        fila = self._de(token, kind)
        if fila is None:
            return None, False
        if self._vigente(fila):
            fila["revoked_at"] = self._ahora()
            fila["family_id"] = family_id or fila["family_id"] or uuid.uuid4().hex
            for n in nuevos:
                self.guardar_token(
                    n.token,
                    kind=n.kind,
                    client_id=n.client_id,
                    user_id=n.user_id,
                    family_id=fila["family_id"],
                    scopes=n.scopes,
                    datos=n.datos,
                    expires_at=n.expires_at,
                )
            return dict(fila), False
        if fila["revoked_at"] is None:
            return None, False  # caducado sin consumir
        if fila["family_id"] is not None:
            self.revocar_familia(fila["family_id"])
        return dict(fila), True

    def revocar_familia(self, family_id: str) -> int:
        vivos = [
            f
            for f in self.tokens.values()
            if f["family_id"] == family_id and f["revoked_at"] is None
        ]
        for f in vivos:
            f["revoked_at"] = self._ahora()
        return len(vivos)

    def revocar_de_usuario(self, user_id: int) -> int:
        vivos = [
            f for f in self.tokens.values() if f["user_id"] == user_id and f["revoked_at"] is None
        ]
        for f in vivos:
            f["revoked_at"] = self._ahora()
        return len(vivos)

    def revocar_token(self, token: str) -> None:
        fila = self.tokens.get(hash_token(token))
        if fila is not None and fila["revoked_at"] is None:
            fila["revoked_at"] = self._ahora()


@dataclass
class GoogleFalso:
    """Google de pega: cada ``code`` conocido es una identidad verificada."""

    identidades: dict[str, IdentidadGoogle] = field(default_factory=dict)
    nonces: list[str] = field(default_factory=list)

    def url_autorizacion(self, state: str) -> str:
        return f"https://google.test/auth?state={state}"

    async def identidad(self, code: str, nonce: str) -> IdentidadGoogle | None:
        self.nonces.append(nonce)
        return self.identidades.get(code)


@dataclass
class Mundo:
    """Usuarios, allowlist y auditoría que ve el proveedor."""

    usuarios: dict[int, dict[str, Any]] = field(default_factory=dict)
    permitidos: set[str] = field(default_factory=set)
    auditoria: list[tuple[str, int | None, dict[str, object]]] = field(default_factory=list)
    #: Rate limit: llamadas vistas ``(clave, máximo, ventana)`` y claves que se niegan.
    limites: list[tuple[str, int, int]] = field(default_factory=list)
    negadas: set[str] = field(default_factory=set)
    #: Usuarios con un TOTP confirmado en TenderFlow.
    con_totp: set[int] = field(default_factory=set)
    #: Secretos TOTP válidos por usuario (``None`` simula fallo de descifrado).
    secretos_totp: dict[int, dict[str, Any] | None] = field(default_factory=dict)
    #: Códigos de recuperación disponibles por usuario.
    recovery_codes: dict[int, set[str]] = field(default_factory=dict)
    #: Contador de fallos MFA por usuario.
    fallos_mfa: dict[int, int] = field(default_factory=dict)

    def alta(self, user_id: int, email: str, *, admin: bool = True, activo: bool = True) -> None:
        self.usuarios[user_id] = {
            "id": user_id,
            "email": email,
            "is_admin": 1 if admin else 0,
            "deactivated_at": None if activo else datetime(2026, 1, 1, tzinfo=UTC),
        }
        self.permitidos.add(email.lower())

    def por_email(self, email: str) -> dict[str, Any] | None:
        for u in self.usuarios.values():
            if u["email"].lower() == email.lower() and u["deactivated_at"] is None:
                return dict(u)
        return None

    def por_id(self, user_id: int) -> dict[str, Any] | None:
        u = self.usuarios.get(user_id)
        return dict(u) if u is not None and u["deactivated_at"] is None else None

    def permitido(self, email: str) -> bool:
        return email.strip().lower() in self.permitidos

    def totp(self, user_id: int) -> bool:
        return user_id in self.con_totp

    def secreto_totp(self, user_id: int) -> dict[str, Any] | None:
        if user_id in self.secretos_totp:
            return self.secretos_totp[user_id]
        if user_id in self.con_totp:
            return {"secret": "SECRETO-VALIDO", "confirmed": True}  # pragma: allowlist secret
        return None

    def verificar_totp(self, user_id: int, secret: str, code: str) -> bool:
        return secret == "SECRETO-VALIDO" and code == "123456"  # pragma: allowlist secret

    def usar_recovery(self, user_id: int, code: str) -> bool:
        codigos = self.recovery_codes.get(user_id)
        if codigos and code in codigos:
            codigos.remove(code)
            return True
        return False

    def mfa_bloqueado(
        self, user_id: int, *, max_attempts: int = 5, window_seconds: float = 300.0
    ) -> tuple[bool, float]:
        n = self.fallos_mfa.get(user_id, 0)
        return (n >= max_attempts, 60.0 if n >= max_attempts else 0.0)

    def mfa_apuntar_fallo(self, user_id: int, *, window_seconds: float = 300.0) -> int:
        self.fallos_mfa[user_id] = self.fallos_mfa.get(user_id, 0) + 1
        return self.fallos_mfa[user_id]

    def mfa_limpiar_fallos(self, user_id: int) -> None:
        self.fallos_mfa.pop(user_id, None)

    def auditar(self, accion: str, user_id: int | None, detalle: Mapping[str, object]) -> None:
        self.auditoria.append((accion, user_id, dict(detalle)))

    def acciones(self) -> list[str]:
        return [a for a, _, _ in self.auditoria]

    def limitar(self, clave: str, maximo: int, ventana: int) -> bool:
        self.limites.append((clave, maximo, ventana))
        return clave not in self.negadas


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture()
def almacen(reloj: Reloj) -> AlmacenEnMemoria:
    return AlmacenEnMemoria(reloj)


@pytest.fixture()
def google() -> GoogleFalso:
    return GoogleFalso(
        {
            "g-ana": IdentidadGoogle(email="Ana@Empresa.ES", sub="1"),
            "g-luis": IdentidadGoogle(email="luis@empresa.es", sub="2"),
            "g-baja": IdentidadGoogle(email="baja@empresa.es", sub="3"),
            "g-ajena": IdentidadGoogle(email="ajena@empresa.es", sub="4"),
        }
    )


@pytest.fixture()
def mundo() -> Mundo:
    m = Mundo()
    m.alta(1, "ana@empresa.es")
    m.alta(2, "luis@empresa.es", admin=False)
    m.alta(3, "baja@empresa.es", activo=False)
    m.alta(4, "ajena@empresa.es")
    m.permitidos.discard("ajena@empresa.es")  # admin, pero fuera de la allowlist
    return m


@pytest.fixture()
def proveedor(
    almacen: AlmacenEnMemoria, google: GoogleFalso, mundo: Mundo, reloj: Reloj
) -> ProveedorTenderFlow:
    a: AlmacenOAuth = almacen  # el doble cumple el Protocol
    return ProveedorTenderFlow(
        a,
        google,
        usuarios=mundo.por_email,
        usuario_por_id=mundo.por_id,
        acceso_permitido=mundo.permitido,
        totp_requerido=mundo.totp,
        totp_secreto=mundo.secreto_totp,
        totp_verificar=mundo.verificar_totp,
        totp_recovery=mundo.usar_recovery,
        mfa_bloqueado=mundo.mfa_bloqueado,
        mfa_apuntar_fallo=mundo.mfa_apuntar_fallo,
        mfa_limpiar_fallos=mundo.mfa_limpiar_fallos,
        reloj=reloj,
        auditar=mundo.auditar,
        limitar=mundo.limitar,
    )


def _info(*redirects: str, client_id: str = "cliente-1") -> OAuthClientInformationFull:
    return OAuthClientInformationFull(
        client_id=client_id,
        client_name="Claude",
        redirect_uris=[AnyUrl(r) for r in redirects],
        token_endpoint_auth_method="none",
        scope="mcp",
    )


@pytest.fixture()
async def cliente(proveedor: ProveedorTenderFlow) -> OAuthClientInformationFull:
    await proveedor.register_client(_info(REDIRECT))
    registrado = await proveedor.get_client("cliente-1")
    assert registrado is not None
    return registrado


def _params(state: str | None = "estado-del-cliente") -> AuthorizationParams:
    return AuthorizationParams(
        state=state,
        scopes=["mcp"],
        code_challenge="desafio-pkce",
        redirect_uri=AnyUrl(REDIRECT),
        redirect_uri_provided_explicitly=True,
        resource=RESOURCE,
    )


def _query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


async def _login(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    codigo_google: str | None,
    *,
    error: str | None = None,
    aprobar: bool = True,
    codigo_totp: str | None = None,
) -> dict[str, str]:
    from mcp_server.auth.proveedor import ConsentimientoPendiente

    url_google = await proveedor.authorize(cliente, _params())
    state = _query(url_google)["state"]
    paso = await proveedor.iniciar_consentimiento(state, codigo_google, error)
    if isinstance(paso, ConsentimientoPendiente):
        vuelta = await proveedor.confirmar_consentimiento(
            paso.token, aprobar=aprobar, codigo_totp=codigo_totp
        )
    else:
        vuelta = paso
    assert vuelta.startswith(REDIRECT + "?")
    return _query(vuelta)


@pytest.fixture()
async def cliente_con_codigo(
    proveedor: ProveedorTenderFlow, cliente: OAuthClientInformationFull
) -> tuple[OAuthClientInformationFull, str]:
    q = await _login(proveedor, cliente, "g-ana")
    return cliente, q["code"]


@pytest.fixture()
async def tokens(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
) -> tuple[OAuthClientInformationFull, OAuthToken]:
    cliente, code = cliente_con_codigo
    cargado = await proveedor.load_authorization_code(cliente, code)
    assert cargado is not None
    return cliente, await proveedor.exchange_authorization_code(cliente, cargado)


async def _rotar(
    proveedor: ProveedorTenderFlow, cliente: OAuthClientInformationFull, refresh: str
) -> OAuthToken:
    cargado = await proveedor.load_refresh_token(cliente, refresh)
    assert cargado is not None
    return await proveedor.exchange_refresh_token(cliente, cargado, cargado.scopes)


# ---------------------------------------------------------------------------
# Registro dinámico (DCR)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _sin_redirects_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """La allowlist de DCR no depende del entorno de quien corre los tests."""
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA", raising=False)


@pytest.mark.parametrize(
    "redirect",
    [
        # R11: un https cualquiera abría el *confused deputy* (un cliente
        # registrado por un atacante recibía el código de un admin).
        "https://evil.example/cb",
        "https://claude.ai/api/mcp/otra_ruta",
        "https://claude.ai.evil.example/api/mcp/auth_callback",
        "https://claude.ai/api/mcp/auth_callback?x=1",
        "http://claude.ai/api/mcp/auth_callback",
        "http://evil.com/cb",
        "http://localhost.evil.com/cb",
        "http://127.0.0.1.evil.com/cb",
        "http://localhost@evil.com/cb",
        "https://localhost:6274/cb",
        "cursor://callback",
        "javascript:alert(1)",
        "http://localhost:6274/cb#fragmento",
    ],
)
async def test_registro_rechaza_redirect_fuera_de_la_allowlist(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, redirect: str
) -> None:
    with pytest.raises(RegistrationError) as e:
        await proveedor.register_client(_info(REDIRECT, redirect))
    assert e.value.error == "invalid_redirect_uri"
    assert "https://claude.ai/api/mcp/auth_callback" in (e.value.error_description or "")
    assert "localhost" in (e.value.error_description or "")
    assert almacen.clientes == {}


async def test_registro_rechaza_sin_redirect_uris(proveedor: ProveedorTenderFlow) -> None:
    info = OAuthClientInformationFull(client_id="c", redirect_uris=None)
    with pytest.raises(RegistrationError):
        await proveedor.register_client(info)


async def test_registro_acepta_los_callbacks_de_claude_y_loopback(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria
) -> None:
    uris = (
        REDIRECT,
        "https://claude.com/api/mcp/auth_callback",
        "http://localhost:6274/oauth/callback",
        "http://127.0.0.1:33418/",
        "http://localhost/cb",
    )
    await proveedor.register_client(_info(*uris))
    assert almacen.clientes["cliente-1"]["redirect_uris"] == list(uris)
    leido = await proveedor.get_client("cliente-1")
    assert leido is not None
    assert [str(u) for u in leido.redirect_uris or []] == list(uris)
    assert leido.scope == "mcp" and leido.token_endpoint_auth_method == "none"
    assert await proveedor.get_client("no-existe") is None


async def test_registro_acepta_un_redirect_extra_solo_si_esta_configurado(
    proveedor: ProveedorTenderFlow, monkeypatch: pytest.MonkeyPatch
) -> None:
    chatgpt = "https://chatgpt.com/connector/oauth/abc123"
    with pytest.raises(RegistrationError):
        await proveedor.register_client(_info(chatgpt))
    monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", f" {chatgpt} , https://otro.example/cb ,")
    await proveedor.register_client(_info(chatgpt))
    assert await proveedor.get_client("cliente-1") is not None
    with pytest.raises(RegistrationError):  # exacta: ni un sufijo más
        await proveedor.register_client(_info(chatgpt + "x", client_id="cliente-2"))


def _metadatos(**campos: object) -> OAuthClientInformationFull:
    base: dict[str, object] = {
        "client_id": "cliente-1",
        "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "none",
    }
    return OAuthClientInformationFull.model_validate(base | campos)


_LOOPBACKS = [f"http://localhost:{6000 + n}/cb" for n in range(6)]


@pytest.mark.parametrize(
    "campos",
    [
        {"client_name": "x" * 201},
        {"client_name": "x" * 100_000},
        {"redirect_uris": _LOOPBACKS},
        {"redirect_uris": ["http://localhost:6000/" + "a" * 500]},
        {"contacts": [f"c{n}@empresa.es" for n in range(11)]},
        {"contacts": ["c" * 501]},
        {"client_uri": "https://claude.ai/" + "a" * 500},
        {"software_id": "s" * 501},
        {"jwks": {"keys": [{"kid": str(n), "x": "k" * 490, "y": "k" * 490} for n in range(10)]}},
    ],
    ids=[
        "client_name_201",
        "client_name_100000",
        "seis_redirects",
        "redirect_largo",
        "once_contactos",
        "contacto_largo",
        "client_uri_largo",
        "software_id_largo",
        "jwks_que_pasa_de_8KB",
    ],
)
async def test_registro_rechaza_metadatos_desmedidos(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, campos: dict[str, object]
) -> None:
    """R18: el DCR es abierto y escribe en la base de producción: todo campo tiene tope."""
    with pytest.raises(RegistrationError) as e:
        await proveedor.register_client(_metadatos(**campos))
    assert e.value.error == "invalid_client_metadata"
    assert almacen.clientes == {}


async def test_registro_admite_los_topes_justos(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria
) -> None:
    await proveedor.register_client(
        _metadatos(
            client_name="x" * 200,
            redirect_uris=_LOOPBACKS[:5],
            contacts=[f"c{n}@empresa.es" for n in range(10)],
            software_id="s" * 500,
        )
    )
    assert "cliente-1" in almacen.clientes


async def test_registro_con_rate_limit_global(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, mundo: Mundo
) -> None:
    await proveedor.register_client(_info(REDIRECT))
    assert mundo.limites == [("mcp:oauth:registro", 30, 3600)]
    mundo.negadas.add("mcp:oauth:registro")
    with pytest.raises(RegistrationError) as e:
        await proveedor.register_client(_info(REDIRECT, client_id="cliente-2"))
    assert "inténtalo más tarde" in (e.value.error_description or "")
    assert set(almacen.clientes) == {"cliente-1"}


@contextlib.contextmanager
def _desde_la_ip(ip: str) -> Iterator[None]:
    """La IP del cliente de la «petición» (lo hace el middleware del servidor)."""
    from mcp_server.auth.proveedor import ip_cliente

    marca = ip_cliente.set(ip)
    try:
        yield
    finally:
        ip_cliente.reset(marca)


async def test_registro_con_rate_limit_por_ip_antes_que_el_global(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, mundo: Mundo
) -> None:
    """Una sola IP no puede agotar el cupo de todos: su cubo se mira primero."""
    with _desde_la_ip("203.0.113.9"):
        await proveedor.register_client(_info(REDIRECT))
    assert mundo.limites == [
        ("mcp:oauth:registro:ip:203.0.113.9", 10, 3600),
        ("mcp:oauth:registro", 30, 3600),
    ]
    mundo.limites.clear()
    mundo.negadas.add("mcp:oauth:registro:ip:203.0.113.9")
    with _desde_la_ip("203.0.113.9"), pytest.raises(RegistrationError) as e:
        await proveedor.register_client(_info(REDIRECT, client_id="cliente-2"))
    assert "inténtalo más tarde" in (e.value.error_description or "")
    # Denegado por IP: el cubo global no se toca.
    assert mundo.limites == [("mcp:oauth:registro:ip:203.0.113.9", 10, 3600)]
    assert set(almacen.clientes) == {"cliente-1"}


async def test_authorize_con_rate_limit_por_ip_antes_que_global_y_cliente(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    mundo.limites.clear()
    with _desde_la_ip("2001:db8:1:2::/64"):
        await proveedor.authorize(cliente, _params())
    assert mundo.limites == [
        ("mcp:oauth:autorizar:ip:2001:db8:1:2::/64", 30, 3600),
        ("mcp:oauth:autorizar", 600, 3600),
        ("mcp:oauth:autorizar:cliente-1", 60, 3600),
    ]
    mundo.limites.clear()
    mundo.negadas = {"mcp:oauth:autorizar:ip:2001:db8:1:2::/64"}
    with _desde_la_ip("2001:db8:1:2::/64"), pytest.raises(AuthorizeError) as e:
        await proveedor.authorize(cliente, _params())
    assert e.value.error == "temporarily_unavailable"
    assert len(mundo.limites) == 1  # ni el global ni el del cliente
    assert len(almacen.tokens) == 1


async def test_cliente_con_redirect_ya_no_admitido_no_existe(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R18 (e): ``get_client`` vuelve a pasar la allowlist a lo ya registrado."""
    almacen.guardar_cliente(
        "viejo", None, ["https://evil.example/cb"], {"client_id": "viejo", "redirect_uris": []}
    )
    assert await proveedor.get_client("viejo") is None
    chatgpt = "https://chatgpt.com/connector/oauth/abc123"
    monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", chatgpt)
    await proveedor.register_client(_info(REDIRECT, chatgpt, client_id="extra"))
    assert await proveedor.get_client("extra") is not None
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA")
    assert await proveedor.get_client("extra") is None


# ---------------------------------------------------------------------------
# /authorize y callback de Google
# ---------------------------------------------------------------------------


async def test_authorize_redirige_a_google_con_state(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    reloj: Reloj,
) -> None:
    url = await proveedor.authorize(cliente, _params())
    assert url.startswith("https://google.test/auth?")
    state = _query(url)["state"]
    assert state != "estado-del-cliente"  # el state hacia Google es nuestro y firmado
    (pendiente,) = almacen.tokens.values()
    assert pendiente["kind"] == "pendiente" and pendiente["user_id"] is None
    assert pendiente["token_hash"] == hash_token(state.split(":")[0])
    assert pendiente["datos"]["state"] == "estado-del-cliente"
    assert pendiente["datos"]["code_challenge"] == "desafio-pkce"
    assert pendiente["expires_at"].timestamp() == pytest.approx(reloj() + 600)


def _params_con(**campos: object) -> AuthorizationParams:
    return AuthorizationParams.model_validate(_params().model_dump() | campos)


@pytest.mark.parametrize(
    "campos",
    [
        {"state": "s" * 501},
        {"scopes": [f"s{n}" for n in range(11)]},
        {"code_challenge": "c" * 4_000},
    ],
    ids=["state_largo", "once_scopes", "peticion_de_mas_de_4KB"],
)
async def test_authorize_rechaza_peticiones_desmedidas(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    campos: dict[str, object],
) -> None:
    """R18 (b): cada ``/authorize`` guarda una fila ``pendiente``: con tope."""
    with pytest.raises(AuthorizeError) as e:
        await proveedor.authorize(cliente, _params_con(**campos))
    assert e.value.error == "invalid_request"
    assert almacen.tokens == {}


async def test_authorize_con_rate_limit_global_y_por_cliente(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    mundo.limites.clear()
    await proveedor.authorize(cliente, _params())
    assert mundo.limites == [
        ("mcp:oauth:autorizar", 600, 3600),
        ("mcp:oauth:autorizar:cliente-1", 60, 3600),
    ]
    for negada in ("mcp:oauth:autorizar", "mcp:oauth:autorizar:cliente-1"):
        mundo.negadas = {negada}
        with pytest.raises(AuthorizeError) as e:
            await proveedor.authorize(cliente, _params())
        assert e.value.error == "temporarily_unavailable"
    assert len(almacen.tokens) == 1


async def test_login_admin_vuelve_con_codigo_y_state(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    google: GoogleFalso,
    mundo: Mundo,
) -> None:
    q = await _login(proveedor, cliente, "g-ana")
    assert set(q) == {"code", "state"}
    assert q["state"] == "estado-del-cliente"
    assert len(q["code"]) >= 43  # token_urlsafe(32): 256 bits
    assert len(google.nonces) == 1 and len(google.nonces[0]) == 32
    assert mundo.acciones() == ["mcp.login_ok"]


async def _afirma_denegado(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
    codigo_google: str | None,
    motivo: str,
    *,
    error: str | None = None,
) -> None:
    q = await _login(proveedor, cliente, codigo_google, error=error)
    assert q == {"error": "access_denied", "state": "estado-del-cliente"}
    assert [f["kind"] for f in almacen.tokens.values()] == ["pendiente"]  # ningún código
    accion, _, detalle = mundo.auditoria[-1]
    assert accion == "mcp.login_denegado"
    assert detalle["motivo"] == motivo


async def test_login_no_admin_vuelve_con_access_denied(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    await _afirma_denegado(proveedor, cliente, almacen, mundo, "g-luis", "no_admin")


async def test_login_desactivado_vuelve_con_access_denied(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    await _afirma_denegado(proveedor, cliente, almacen, mundo, "g-baja", "sin_usuario_activo")


async def test_login_fuera_de_allowlist_vuelve_con_access_denied(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    await _afirma_denegado(proveedor, cliente, almacen, mundo, "g-ajena", "fuera_de_allowlist")


async def test_consentimiento_cancelado_vuelve_con_access_denied(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    q = await _login(proveedor, cliente, "g-ana", aprobar=False)
    assert q == {"error": "access_denied", "state": "estado-del-cliente"}
    assert "code" not in [f["kind"] for f in almacen.tokens.values()]
    assert mundo.acciones() == ["mcp.consentimiento_denegado"]


async def test_login_con_totp_confirmado_exige_y_verifica_segundo_factor(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    mundo: Mundo,
) -> None:
    """Una cuenta con TOTP puede conectar tras verificar 2FA o recovery code, con lockout."""
    from mcp_server.auth.proveedor import ConsentimientoPendiente, ErrorConsentimiento

    mundo.con_totp.add(1)
    url = await proveedor.authorize(cliente, _params())
    paso = await proveedor.iniciar_consentimiento(_query(url)["state"], "g-ana", None)
    assert isinstance(paso, ConsentimientoPendiente)
    assert paso.requiere_totp is True and paso.client_name == "Claude"

    # Sin código o código inválido: 400 reintentable sin consumir el token de consentimiento.
    with pytest.raises(ErrorConsentimiento) as exc:
        await proveedor.confirmar_consentimiento(paso.token, aprobar=True, codigo_totp="000000")
    assert exc.value.status_code == 400 and exc.value.consentimiento is not None
    assert mundo.fallos_mfa[1] == 1

    # Código TOTP válido limpia los fallos y emite el código OAuth.
    vuelta = await proveedor.confirmar_consentimiento(
        paso.token, aprobar=True, codigo_totp="123456"
    )
    assert "code" in _query(vuelta)
    assert 1 not in mundo.fallos_mfa
    assert mundo.auditoria[-1][0] == "mcp.login_ok"
    assert mundo.auditoria[-1][2]["totp"] is True


async def test_login_con_totp_acepta_recovery_code_y_bloquea_tras_fallos(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    mundo: Mundo,
) -> None:
    from mcp_server.auth.proveedor import ConsentimientoPendiente, ErrorConsentimiento

    mundo.con_totp.add(1)
    mundo.recovery_codes[1] = {"0123456789abcdef"}

    url = await proveedor.authorize(cliente, _params())
    paso = await proveedor.iniciar_consentimiento(_query(url)["state"], "g-ana", None)
    assert isinstance(paso, ConsentimientoPendiente)
    vuelta = await proveedor.confirmar_consentimiento(
        paso.token, aprobar=True, codigo_totp="0123456789abcdef"
    )
    assert "code" in _query(vuelta)
    assert mundo.recovery_codes[1] == set()

    # Con bloqueo MFA activo devuelve 429 y no emite código.
    url2 = await proveedor.authorize(cliente, _params())
    paso2 = await proveedor.iniciar_consentimiento(_query(url2)["state"], "g-ana", None)
    assert isinstance(paso2, ConsentimientoPendiente)
    mundo.fallos_mfa[1] = 5
    with pytest.raises(ErrorConsentimiento) as exc:
        await proveedor.confirmar_consentimiento(paso2.token, aprobar=True, codigo_totp="123456")
    assert exc.value.status_code == 429

    # Si el secreto TOTP no se puede descifrar (p. ej. falta TOTP_ENCRYPTION_KEY): fail-closed 503.
    mundo.fallos_mfa.clear()
    mundo.secretos_totp[1] = None
    with pytest.raises(ErrorConsentimiento) as exc503:
        await proveedor.confirmar_consentimiento(paso2.token, aprobar=True, codigo_totp="123456")
    assert exc503.value.status_code == 503 and exc503.value.consentimiento is None


@pytest.mark.parametrize(
    ("proveedor_oauth", "sub"),
    [("microsoft", "1"), ("google", "999")],
    ids=["cuenta_de_microsoft", "otro_sub_de_google"],
)
async def test_login_con_cuenta_de_otro_proveedor_o_sub_se_deniega(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
    proveedor_oauth: str,
    sub: str,
) -> None:
    """ADR-037: el mismo correo en otro proveedor, o con otro ``sub``, no es la misma persona."""
    mundo.usuarios[1]["oauth_provider"] = proveedor_oauth
    mundo.usuarios[1]["oauth_sub"] = sub
    await _afirma_denegado(proveedor, cliente, almacen, mundo, "g-ana", "cuenta_de_otro_proveedor")


async def test_login_de_cuenta_sin_proveedor_ligado_entra(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
) -> None:
    # Sin `oauth_provider` (cuenta de contraseña que aún no entró por OAuth): como hasta ahora.
    assert "code" in await _login(proveedor, cliente, "g-ana")


async def test_login_con_la_cuenta_ligada_a_este_mismo_google_entra(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    mundo: Mundo,
) -> None:
    mundo.usuarios[1]["oauth_provider"] = "google"
    mundo.usuarios[1]["oauth_sub"] = "1"  # el `sub` de «Ana» en `GoogleFalso`
    assert "code" in await _login(proveedor, cliente, "g-ana")


async def test_login_sin_identidad_o_con_error_de_google_vuelve_con_access_denied(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    await _afirma_denegado(proveedor, cliente, almacen, mundo, "g-desconocido", "google")
    almacen.tokens.clear()
    await _afirma_denegado(
        proveedor, cliente, almacen, mundo, None, "google", error="access_denied"
    )


async def test_login_email_con_mayusculas_casa(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
) -> None:
    q = await _login(proveedor, cliente, "g-ana")  # Google dice «Ana@Empresa.ES»
    codigo = almacen.tokens[hash_token(q["code"])]
    assert codigo["kind"] == "code" and codigo["user_id"] == 1


async def test_state_falsificado_lanza_authorize_error(proveedor: ProveedorTenderFlow) -> None:
    for state in ("", "abc", "0" * 32 + ":123:firma", "a:b:c"):
        with pytest.raises(AuthorizeError) as e:
            await proveedor.iniciar_consentimiento(state, "g-ana", None)
        assert e.value.error == "invalid_request"


async def test_state_valido_sin_peticion_pendiente_o_ya_usado_lanza_authorize_error(
    proveedor: ProveedorTenderFlow, cliente: OAuthClientInformationFull, reloj: Reloj
) -> None:
    from shared.auth_core import generate_oauth_state

    with pytest.raises(AuthorizeError):  # firmado, pero nadie pasó por /authorize
        await proveedor.iniciar_consentimiento(generate_oauth_state(), "g-ana", None)

    url = await proveedor.authorize(cliente, _params())
    state = _query(url)["state"]
    await proveedor.iniciar_consentimiento(state, "g-ana", None)
    with pytest.raises(AuthorizeError):  # el mismo callback dos veces
        await proveedor.iniciar_consentimiento(state, "g-ana", None)

    url = await proveedor.authorize(cliente, _params())
    reloj.avanzar(601)  # la petición pendiente vive 10 min
    with pytest.raises(AuthorizeError):
        await proveedor.iniciar_consentimiento(_query(url)["state"], "g-ana", None)


# ---------------------------------------------------------------------------
# Código de autorización
# ---------------------------------------------------------------------------


async def test_load_authorization_code_reconstruye_la_peticion(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
    reloj: Reloj,
) -> None:
    cliente, code = cliente_con_codigo
    cargado = await proveedor.load_authorization_code(cliente, code)
    assert cargado is not None
    assert cargado.code == code and cargado.client_id == "cliente-1"
    assert cargado.code_challenge == "desafio-pkce"
    assert str(cargado.redirect_uri) == REDIRECT
    assert cargado.redirect_uri_provided_explicitly is True
    assert cargado.resource == RESOURCE
    assert cargado.scopes == ["mcp"]
    assert cargado.subject == "1"
    assert cargado.expires_at == pytest.approx(reloj() + 60)


async def test_codigo_de_otro_cliente_no_existe(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
) -> None:
    _, code = cliente_con_codigo
    await proveedor.register_client(_info(REDIRECT, client_id="cliente-2"))
    otro = await proveedor.get_client("cliente-2")
    assert otro is not None
    assert await proveedor.load_authorization_code(otro, code) is None


async def test_codigo_de_un_solo_uso(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
    mundo: Mundo,
) -> None:
    cliente, code = cliente_con_codigo
    cargado = await proveedor.load_authorization_code(cliente, code)
    assert cargado is not None
    primero = await proveedor.exchange_authorization_code(cliente, cargado)
    assert primero.token_type == "Bearer" and primero.expires_in == 3600
    assert primero.refresh_token and primero.scope == "mcp"
    assert await proveedor.load_authorization_code(cliente, code) is None
    with pytest.raises(TokenError) as e:  # dos canjes en vuelo con el mismo código cargado
        await proveedor.exchange_authorization_code(cliente, cargado)
    assert e.value.error == "invalid_grant"
    # Reutilizar el código revoca lo que emitió.
    assert await proveedor.load_access_token(primero.access_token) is None
    assert "mcp.codigo_reutilizado" in mundo.acciones()


async def test_codigo_caduca_a_los_60s(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
    reloj: Reloj,
) -> None:
    cliente, code = cliente_con_codigo
    reloj.avanzar(59)
    cargado = await proveedor.load_authorization_code(cliente, code)
    assert cargado is not None
    reloj.avanzar(2)
    assert await proveedor.load_authorization_code(cliente, code) is None
    with pytest.raises(TokenError) as e:
        await proveedor.exchange_authorization_code(cliente, cargado)
    assert e.value.error == "invalid_grant"


async def test_el_canje_vuelve_a_mirar_si_sigue_siendo_admin(
    proveedor: ProveedorTenderFlow,
    cliente_con_codigo: tuple[OAuthClientInformationFull, str],
    mundo: Mundo,
) -> None:
    cliente, code = cliente_con_codigo
    cargado = await proveedor.load_authorization_code(cliente, code)
    assert cargado is not None
    mundo.usuarios[1]["is_admin"] = 0
    with pytest.raises(TokenError) as e:
        await proveedor.exchange_authorization_code(cliente, cargado)
    assert e.value.error == "invalid_grant"


# ---------------------------------------------------------------------------
# Access y refresh
# ---------------------------------------------------------------------------


async def test_access_token_valido(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    reloj: Reloj,
) -> None:
    _, t = tokens
    access = await proveedor.load_access_token(t.access_token)
    assert isinstance(access, AccessToken)
    assert access.client_id == "cliente-1" and access.subject == "1"
    assert access.scopes == ["mcp"] and access.resource == RESOURCE
    assert access.expires_at == int(reloj() + 3600)
    assert await proveedor.load_access_token("inventado") is None
    assert t.refresh_token is not None
    assert await proveedor.load_access_token(t.refresh_token) is None  # un refresh no es access


async def test_refresh_rota_y_el_viejo_no_vale(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    almacen: AlmacenEnMemoria,
    reloj: Reloj,
    mundo: Mundo,
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    cargado = await proveedor.load_refresh_token(cliente, t.refresh_token)
    assert isinstance(cargado, RefreshToken)
    assert cargado.subject == "1" and cargado.resource == RESOURCE
    assert cargado.expires_at == int(reloj() + 30 * 86400)
    nuevo = await proveedor.exchange_refresh_token(cliente, cargado, ["mcp"])
    assert nuevo.refresh_token and nuevo.refresh_token != t.refresh_token
    assert nuevo.access_token != t.access_token
    assert await proveedor.load_access_token(nuevo.access_token) is not None
    viejo = almacen.tokens[hash_token(t.refresh_token)]
    assert viejo["revoked_at"] is not None
    assert almacen.tokens[hash_token(nuevo.refresh_token)]["family_id"] == viejo["family_id"]
    assert "mcp.token_rotado" in mundo.acciones()
    # El viejo ya no se canjea (y presentarlo es una reutilización).
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None
    with pytest.raises(TokenError) as e:  # dos canjes en vuelo con el mismo refresh cargado
        await proveedor.exchange_refresh_token(cliente, cargado, ["mcp"])
    assert e.value.error == "invalid_grant"


async def test_refresh_reutilizado_revoca_familia(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    mundo: Mundo,
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    rotado = await _rotar(proveedor, cliente, t.refresh_token)
    assert rotado.refresh_token is not None
    assert await proveedor.load_access_token(rotado.access_token) is not None

    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None  # reutilización
    assert await proveedor.load_access_token(rotado.access_token) is None
    assert await proveedor.load_access_token(t.access_token) is None
    assert await proveedor.load_refresh_token(cliente, rotado.refresh_token) is None
    assert "mcp.refresh_reutilizado" in mundo.acciones()


async def test_refresh_de_otro_cliente_o_desconocido_no_existe(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    await proveedor.register_client(_info(REDIRECT, client_id="cliente-2"))
    otro = await proveedor.get_client("cliente-2")
    assert otro is not None
    assert await proveedor.load_refresh_token(otro, t.refresh_token) is None
    assert await proveedor.load_refresh_token(cliente, "inventado") is None
    assert await proveedor.load_refresh_token(cliente, t.access_token) is None
    # Nada de eso tocó la familia legítima.
    assert await proveedor.load_access_token(t.access_token) is not None
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is not None


async def test_refresh_caduca_a_los_30_dias(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    reloj: Reloj,
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    reloj.avanzar(30 * 86400 + 1)
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None


async def test_refresh_no_se_concede_a_quien_dejo_de_ser_admin(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    mundo: Mundo,
    reloj: Reloj,
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    mundo.usuarios[1]["is_admin"] = 0
    reloj.avanzar(61)
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None


async def test_access_token_cae_al_perder_admin(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    mundo: Mundo,
    reloj: Reloj,
) -> None:
    _, t = tokens
    assert await proveedor.load_access_token(t.access_token) is not None
    mundo.usuarios[1]["is_admin"] = 0
    reloj.avanzar(30)
    assert await proveedor.load_access_token(t.access_token) is not None  # caché de 60 s
    reloj.avanzar(31)
    assert await proveedor.load_access_token(t.access_token) is None


@pytest.mark.parametrize("perdida", ["desactivado", "fuera_de_allowlist"])
async def test_access_token_cae_al_desactivar_o_salir_de_la_allowlist(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    mundo: Mundo,
    reloj: Reloj,
    perdida: str,
) -> None:
    _, t = tokens
    assert await proveedor.load_access_token(t.access_token) is not None
    if perdida == "desactivado":
        mundo.usuarios[1]["deactivated_at"] = datetime(2026, 10, 1, tzinfo=UTC)
    else:
        mundo.permitidos.discard("ana@empresa.es")
    reloj.avanzar(61)
    assert await proveedor.load_access_token(t.access_token) is None


async def test_access_token_caduca_en_1h(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    reloj: Reloj,
) -> None:
    _, t = tokens
    reloj.avanzar(3599)
    assert await proveedor.load_access_token(t.access_token) is not None
    reloj.avanzar(2)
    assert await proveedor.load_access_token(t.access_token) is None


async def test_revocar_un_token_revoca_su_familia(
    proveedor: ProveedorTenderFlow,
    tokens: tuple[OAuthClientInformationFull, OAuthToken],
    mundo: Mundo,
) -> None:
    cliente, t = tokens
    assert t.refresh_token is not None
    access = await proveedor.load_access_token(t.access_token)
    assert access is not None
    await proveedor.revoke_token(access)
    assert await proveedor.load_access_token(t.access_token) is None
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None
    assert "mcp.token_revocado" in mundo.acciones()


async def test_identity_assertion_no_soportado(
    proveedor: ProveedorTenderFlow, cliente: OAuthClientInformationFull
) -> None:
    with pytest.raises(TokenError) as e:
        await proveedor.exchange_identity_assertion(
            cliente, IdentityAssertionParams(assertion="x.y.z")
        )
    assert e.value.error == "unsupported_grant_type"


async def test_audita_login_denegado_y_reutilizacion(
    proveedor: ProveedorTenderFlow,
    cliente: OAuthClientInformationFull,
    almacen: AlmacenEnMemoria,
    mundo: Mundo,
) -> None:
    await _login(proveedor, cliente, "g-luis")
    q = await _login(proveedor, cliente, "g-ana")
    cargado = await proveedor.load_authorization_code(cliente, q["code"])
    assert cargado is not None
    t = await proveedor.exchange_authorization_code(cliente, cargado)
    assert t.refresh_token is not None
    rotado = await _rotar(proveedor, cliente, t.refresh_token)
    assert await proveedor.load_refresh_token(cliente, t.refresh_token) is None

    assert mundo.acciones() == [
        "mcp.login_denegado",
        "mcp.login_ok",
        "mcp.token_emitido",
        "mcp.token_rotado",
        "mcp.refresh_reutilizado",
    ]
    denegado = mundo.auditoria[0]
    assert denegado[1] is None
    assert denegado[2]["motivo"] == "no_admin" and denegado[2]["email"] == "luis@empresa.es"
    assert {uid for _, uid, _ in mundo.auditoria[1:]} == {1}
    familia = almacen.tokens[hash_token(t.refresh_token)]["family_id"]
    assert mundo.auditoria[-1][2]["family_id"] == familia

    vista = json.dumps(mundo.auditoria, default=str)
    assert rotado.refresh_token is not None
    secretos = [q["code"], t.access_token, t.refresh_token, rotado.access_token]
    secretos += [rotado.refresh_token, *(f["token_hash"] for f in almacen.tokens.values())]
    for secreto in secretos:
        assert secreto not in vista


# ---------------------------------------------------------------------------
# auditar_oauth y el adaptador de Postgres
# ---------------------------------------------------------------------------


def test_auditar_oauth_escribe_en_la_cadena_del_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_server.auth import proveedor as modulo

    llamadas: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(modulo, "registrar_mcp", lambda *a, **k: llamadas.append((a, k)))
    assert modulo.auditar_oauth("mcp.login_ok", 7, {"client_id": "c", "ñ": "sí"}) is True
    modulo.auditar_oauth("mcp.login_denegado", None, {"motivo": "no_admin"})
    assert llamadas[0] == (
        ("user:7", "mcp.login_ok", '{"client_id": "c", "ñ": "sí"}'),
        {"user_id": 7},
    )
    assert llamadas[1][0][0] == "anon" and llamadas[1][1] == {"user_id": None}


def test_auditar_oauth_dice_que_no_pudo_en_vez_de_lanzar(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_server.auth import proveedor as modulo

    def _cae(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit chain head/state does not match mcp_audit_log")

    monkeypatch.setattr(modulo, "registrar_mcp", _cae)
    assert modulo.auditar_oauth("mcp.login_ok", 7, {}) is False


def test_auditar_oauth_es_la_unica_llamada_a_registrar_mcp() -> None:
    """R12: la clave `"user:{id}"` se construye en un solo sitio, que la Task 8 reutiliza."""
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[1] / "mcp_server"
    llamadas = {
        f.relative_to(raiz).as_posix(): sum(
            f.read_text(encoding="utf-8").count(n) for n in ("registrar_mcp(", "log_action(")
        )
        for f in raiz.rglob("*.py")
    }
    assert {k: v for k, v in llamadas.items() if v} == {"auth/proveedor.py": 1}


def test_almacen_postgres_delega_en_db_mcp_oauth() -> None:
    import inspect

    import db.mcp_oauth as db_oauth
    from mcp_server.auth.proveedor import AlmacenOAuthPostgres

    metodos = [
        "guardar_cliente",
        "obtener_cliente",
        "guardar_token",
        "obtener_token",
        "buscar_token",
        "consumir_token",
        "consumir_y_emitir",
        "revocar_familia",
        "revocar_de_usuario",
        "revocar_token",
    ]

    def _firma(f: Any, *, sin_self: bool = False) -> list[tuple[str, Any, Any]]:
        params = list(inspect.signature(f).parameters.values())[1 if sin_self else 0 :]
        return [(p.name, p.kind, p.default) for p in params]

    almacen: AlmacenOAuth = AlmacenOAuthPostgres()  # mypy: cumple el Protocol
    for nombre in metodos:
        original = _firma(getattr(db_oauth, nombre))
        assert _firma(getattr(AlmacenOAuth, nombre), sin_self=True) == original, nombre
        assert _firma(getattr(almacen, nombre)) == original, nombre
        assert getattr(almacen, nombre) is getattr(db_oauth, nombre), nombre


# ---------------------------------------------------------------------------
# ClienteGoogleReal (red simulada con httpx.MockTransport)
# ---------------------------------------------------------------------------


@pytest.fixture()
def google_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "id-google.apps.example")
    monkeypatch.setenv(
        "MCP_GOOGLE_REDIRECT_URI", "https://mcp.tenderflow.example/oauth/google/callback"
    )


def test_url_de_google(google_config: None) -> None:
    from shared.auth_core import generate_oauth_state

    state = generate_oauth_state()
    url = ClienteGoogleReal().url_autorizacion(state)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    q = _query(url)
    assert q == {
        "client_id": "id-google.apps.example",
        "redirect_uri": "https://mcp.tenderflow.example/oauth/google/callback",
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": state.split(":")[0],
        "prompt": "select_account",
        "access_type": "online",
    }


def _cliente_google(
    respuesta: httpx.Response, claims: dict[str, object] | None, vistos: list[Any]
) -> ClienteGoogleReal:
    def _manejar(peticion: httpx.Request) -> httpx.Response:
        vistos.append(dict(parse_qs(peticion.content.decode())))
        vistos.append(str(peticion.url))
        return respuesta

    def _verificar(jwt: str, *, audience: str, expected_nonce: str | None = None) -> Any:
        vistos.append((jwt, audience, expected_nonce))
        return claims

    return ClienteGoogleReal(transport=httpx.MockTransport(_manejar), verificar=_verificar)


async def test_identidad_de_google(google_config: None) -> None:
    vistos: list[Any] = []
    claims: dict[str, object] = {"email": " Ana@Empresa.ES ", "sub": "42", "email_verified": True}
    g = _cliente_google(httpx.Response(200, json={"id_token": "jwt"}), claims, vistos)
    assert await g.identidad("codigo", "n" * 32) == IdentidadGoogle("Ana@Empresa.ES", "42")
    form, url, verificado = vistos
    assert url == "https://oauth2.googleapis.com/token"
    assert form["code"] == ["codigo"] and form["grant_type"] == ["authorization_code"]
    assert form["redirect_uri"] == ["https://mcp.tenderflow.example/oauth/google/callback"]
    assert verificado == ("jwt", "id-google.apps.example", "n" * 32)


@pytest.mark.parametrize(
    ("respuesta", "claims"),
    [
        (httpx.Response(400, json={"error": "invalid_grant"}), {"email": "a@b.es", "sub": "1"}),
        (httpx.Response(200, json={}), {"email": "a@b.es", "sub": "1"}),
        (httpx.Response(200, json=["id_token", "jwt"]), {"email": "a@b.es", "sub": "1"}),
        (httpx.Response(200, text="no es json"), {"email": "a@b.es", "sub": "1"}),
        (httpx.Response(200, json={"id_token": "jwt"}), None),
        (
            httpx.Response(200, json={"id_token": "jwt"}),
            {"email": "a@b.es", "sub": "1", "email_verified": False},
        ),
        (
            httpx.Response(200, json={"id_token": "jwt"}),
            {"email": "x@evil.com@b.es", "sub": "1", "email_verified": True},
        ),
        (httpx.Response(200, json={"id_token": "jwt"}), {"sub": "1", "email_verified": True}),
    ],
)
async def test_identidad_de_google_rechaza(
    google_config: None, respuesta: httpx.Response, claims: dict[str, object] | None
) -> None:
    g = _cliente_google(respuesta, claims, [])
    assert await g.identidad("codigo", "n" * 32) is None


async def test_identidad_de_google_sin_red(google_config: None) -> None:
    def _caida(_peticion: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red")

    g = ClienteGoogleReal(transport=httpx.MockTransport(_caida))
    assert await g.identidad("codigo", "n" * 32) is None


# ---------------------------------------------------------------------------
# Extremo a extremo por los handlers reales del SDK
# ---------------------------------------------------------------------------


def _pkce() -> tuple[str, str]:
    verifier = "v" * 64
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


async def _codigo_por_el_sdk(
    http: httpx.AsyncClient, proveedor: ProveedorTenderFlow, client_id: str, challenge: str
) -> str:
    """``GET /authorize`` del SDK y el callback de Google; devuelve el código emitido."""
    r = await http.get(
        "/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "estado-del-cliente",
            "resource": RESOURCE,
        },
    )
    assert r.status_code == 302, r.text
    from mcp_server.auth.proveedor import ConsentimientoPendiente

    state = _query(r.headers["location"])["state"]
    paso = await proveedor.iniciar_consentimiento(state, "g-ana", None)
    assert isinstance(paso, ConsentimientoPendiente)
    q = _query(await proveedor.confirmar_consentimiento(paso.token, aprobar=True))
    assert q["state"] == "estado-del-cliente"
    return q["code"]


async def test_flujo_completo_por_los_handlers_del_sdk(
    proveedor: ProveedorTenderFlow, mundo: Mundo
) -> None:
    """``/register`` → ``/authorize`` → callback → ``/token`` (código y refresh) con el SDK."""
    from mcp.server.auth.routes import create_auth_routes
    from mcp.server.auth.settings import ClientRegistrationOptions
    from pydantic import AnyHttpUrl
    from starlette.applications import Starlette

    rutas = create_auth_routes(
        proveedor,
        AnyHttpUrl("https://mcp.tenderflow.example"),
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=["mcp"], default_scopes=["mcp"]
        ),
    )
    transporte = httpx.ASGITransport(app=Starlette(routes=rutas))
    async with httpx.AsyncClient(
        transport=transporte, base_url="https://mcp.tenderflow.example"
    ) as http:
        r = await http.post(
            "/register",
            json={
                "redirect_uris": ["https://evil.example/cb"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"
        r = await http.post(
            "/register",
            json={
                "redirect_uris": [REDIRECT],
                "token_endpoint_auth_method": "none",
                "client_name": "x" * 100_000,
            },
        )
        assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata"
        r = await http.post(
            "/register", json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"}
        )
        assert r.status_code == 201, r.text
        client_id = r.json()["client_id"]
        verifier, challenge = _pkce()

        canje = {
            "grant_type": "authorization_code",
            "code": await _codigo_por_el_sdk(http, proveedor, client_id, challenge),
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": "otro-" + verifier,
        }
        r = await http.post("/token", data=canje)
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"  # PKCE
        canje["code_verifier"] = verifier
        r = await http.post("/token", data=canje)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["token_type"] == "Bearer" and t["expires_in"] == 3600 and t["scope"] == "mcp"
        r = await http.post("/token", data=canje)
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"  # un solo uso
        # Reutilizar el código revocó lo que emitió: se vuelve a empezar.
        assert await proveedor.load_access_token(t["access_token"]) is None

        canje["code"] = await _codigo_por_el_sdk(http, proveedor, client_id, challenge)
        t = (await http.post("/token", data=canje)).json()
        rotacion = {
            "grant_type": "refresh_token",
            "refresh_token": t["refresh_token"],
            "client_id": client_id,
        }
        r = await http.post("/token", data=rotacion)
        assert r.status_code == 200, r.text
        t2 = r.json()
        assert t2["refresh_token"] != t["refresh_token"]
        assert await proveedor.load_access_token(t2["access_token"]) is not None
        r = await http.post("/token", data=rotacion)  # el refresh viejo otra vez
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
        assert await proveedor.load_access_token(t2["access_token"]) is None
    assert mundo.acciones().count("mcp.refresh_reutilizado") == 1


async def test_authorize_por_el_sdk_manda_la_cookie_que_liga_el_login_al_navegador(
    proveedor: ProveedorTenderFlow,
) -> None:
    """``/authorize`` del SDK + middleware: la cookie sale con la redirección a Google (mcp-sql-7)."""
    from mcp.server.auth.routes import create_auth_routes
    from mcp.server.auth.settings import ClientRegistrationOptions
    from pydantic import AnyHttpUrl
    from starlette.applications import Starlette

    from mcp_server.auth.proveedor import COOKIE_LOGIN, ligadura_de_login
    from mcp_server.servidor import _CookieDeLogin

    rutas = create_auth_routes(
        proveedor,
        AnyHttpUrl("https://mcp.tenderflow.example"),
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=["mcp"], default_scopes=["mcp"]
        ),
    )
    app = Starlette(routes=rutas)
    app.add_middleware(_CookieDeLogin, segura=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.tenderflow.example"
    ) as http:
        r = await http.post(
            "/register", json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"}
        )
        client_id = r.json()["client_id"]
        params = {
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": _pkce()[1],
            "code_challenge_method": "S256",
            "state": "estado-del-cliente",
            "resource": RESOURCE,
        }
        r = await http.get("/authorize", params=params)
        assert r.status_code == 302 and r.headers["location"].startswith("https://google.test/")
        nonce = _query(r.headers["location"])["state"].split(":")[0]
        assert r.headers["set-cookie"].startswith(f"{COOKIE_LOGIN}={ligadura_de_login(nonce)};")
        # Una petición rechazada (cliente que no existe) no fija cookie alguna.
        r = await http.get("/authorize", params={**params, "client_id": "no-existe"})
        assert "set-cookie" not in r.headers


async def test_cliente_confidencial_sin_secreto_en_el_almacen(
    proveedor: ProveedorTenderFlow,
    almacen: AlmacenEnMemoria,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``/register`` con secreto: el almacén no lo guarda y ``/token`` lo comprueba igual."""
    from mcp.server.auth.routes import create_auth_routes
    from mcp.server.auth.settings import ClientRegistrationOptions
    from pydantic import AnyHttpUrl, SecretStr
    from starlette.applications import Starlette

    from config import settings
    from mcp_server.auth.proveedor import secreto_de_cliente

    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))
    rutas = create_auth_routes(
        proveedor,
        AnyHttpUrl("https://mcp.tenderflow.example"),
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=["mcp"], default_scopes=["mcp"]
        ),
    )
    transporte = httpx.ASGITransport(app=Starlette(routes=rutas))
    async with httpx.AsyncClient(
        transport=transporte, base_url="https://mcp.tenderflow.example"
    ) as http:
        r = await http.post(
            "/register",
            json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "client_secret_post"},
        )
        assert r.status_code == 201, r.text
        client_id, secreto = r.json()["client_id"], r.json()["client_secret"]
        assert secreto == secreto_de_cliente(client_id)
        assert secreto not in json.dumps(almacen.clientes)
        assert "client_secret" not in almacen.clientes[client_id]["datos"]

        verifier, challenge = _pkce()
        canje = {
            "grant_type": "authorization_code",
            "code": await _codigo_por_el_sdk(http, proveedor, client_id, challenge),
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "client_secret": "otro-" + secreto,  # pragma: allowlist secret
            "code_verifier": verifier,
        }
        r = await http.post("/token", data=canje)
        assert r.status_code == 401 and r.json()["error"] == "invalid_client"
        canje["client_secret"] = secreto
        r = await http.post("/token", data=canje)
        assert r.status_code == 200, r.text

    # Rotar SIGNING_KEY invalida el secreto derivado.
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("z" * 40))
    rotado = await proveedor.get_client(client_id)
    assert rotado is not None and rotado.client_secret != secreto


async def test_cliente_registrado_antes_conserva_su_secreto(
    proveedor: ProveedorTenderFlow, almacen: AlmacenEnMemoria
) -> None:
    """Un cliente con el secreto guardado (anterior al derivado) sigue autenticando con él."""
    datos = {
        "client_id": "viejo",
        "client_secret": "aleatorio-de-antes",  # pragma: allowlist secret
        "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "client_secret_post",
    }
    almacen.guardar_cliente("viejo", None, [REDIRECT], datos)
    leido = await proveedor.get_client("viejo")
    assert leido is not None
    assert leido.client_secret == datos["client_secret"]
