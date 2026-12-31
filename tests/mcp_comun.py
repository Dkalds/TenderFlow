"""El login OAuth del MCP en los tests: dobles de lo que rodea al proveedor y los pasos del cliente.

``AlmacenEnMemoria`` reproduce la semántica de ``db/mcp_oauth.py`` (familias, revocación por
reutilización) con el reloj inyectado para la caducidad.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp.server.auth.provider import AccessToken, AuthorizationCode, AuthorizationParams
from mcp.server.auth.provider import RefreshToken as TokenDeRefresco
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from db.mcp_oauth import TokenNuevo, hash_token
from mcp_server.auth.google import IdentidadGoogle
from mcp_server.auth.proveedor import ConsentimientoPendiente, ProveedorOutvey

REDIRECT = "https://claude.ai/api/mcp/auth_callback"
#: ``/mcp`` de un servidor sin ``MCP_PUBLIC_URL``, que es como corren estos tests.
RESOURCE = "http://localhost:8080/mcp"
ESTADO = "estado-del-cliente"


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


class Reloj:
    """Reloj inyectable: arranca en la hora real (el SDK compara con ``time.time``)."""

    def __init__(self) -> None:
        self.ahora = time.time()

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


class AlmacenEnMemoria:
    def __init__(self, reloj: Callable[[], float]) -> None:
        self._reloj = reloj
        self.clientes: dict[str, dict[str, Any]] = {}
        self.tokens: dict[str, dict[str, Any]] = {}  # por sha256: nunca el token en claro

    def _ahora(self) -> datetime:
        return datetime.fromtimestamp(self._reloj(), UTC)

    def _vigente(self, fila: Mapping[str, Any]) -> bool:
        return fila["revoked_at"] is None and fila["expires_at"] > self._ahora()

    def _de(self, token: str, kind: str) -> dict[str, Any] | None:
        fila = self.tokens.get(hash_token(token))
        return fila if fila is not None and fila["kind"] == kind else None

    def guardar_cliente(
        self, client_id: str, client_name: str | None, redirect_uris: list[str], datos: Any
    ) -> None:
        self.clientes[client_id] = {
            "client_id": client_id,
            "client_name": client_name,
            "redirect_uris": list(redirect_uris),
            "datos": json.loads(json.dumps(datos)),
        }

    def obtener_cliente(self, client_id: str) -> dict[str, Any] | None:
        return self.clientes.get(client_id)

    def guardar_token(self, token: str, *, datos: Any, **fila: Any) -> None:
        assert fila["expires_at"].tzinfo is not None
        assert fila["client_id"] in self.clientes  # la FK de verdad
        self.tokens[hash_token(token)] = {
            **fila,
            "token_hash": hash_token(token),
            "datos": json.loads(json.dumps(datos)),
            "revoked_at": None,
        }

    def obtener_token(self, token: str, kind: str) -> dict[str, Any] | None:
        fila = self._de(token, kind)
        return dict(fila) if fila is not None and self._vigente(fila) else None

    def buscar_token(self, token: str, kind: str) -> dict[str, Any] | None:
        fila = self._de(token, kind)
        return None if fila is None else dict(fila)

    def consumir_token(self, token: str, kind: str) -> tuple[dict[str, Any] | None, bool]:
        fila = self._de(token, kind)
        if fila is not None and self._vigente(fila):
            fila["revoked_at"] = self._ahora()
            return dict(fila), False
        return None, fila is not None and fila["revoked_at"] is not None

    def consumir_y_emitir(
        self, token: str, kind: str, nuevos: Sequence[TokenNuevo], *, family_id: str | None = None
    ) -> tuple[dict[str, Any] | None, bool]:
        if family_id is not None and kind != "code":
            raise ValueError("family_id solo se admite al canjear un code")
        fila = self._de(token, kind)
        if fila is None:
            return None, False
        if self._vigente(fila):
            fila["revoked_at"] = self._ahora()
            fila["family_id"] = family_id or fila["family_id"] or uuid.uuid4().hex
            for nuevo in nuevos:
                self.guardar_token(**asdict(nuevo), family_id=fila["family_id"])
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

    def revocar_token(self, token: str) -> None:
        fila = self.tokens.get(hash_token(token))
        if fila is not None and fila["revoked_at"] is None:
            fila["revoked_at"] = self._ahora()


class GoogleFalso:
    """Google de pega: ``GoogleFalso(ana="ana@empresa.es")`` conoce el código ``g-ana``."""

    def __init__(self, **correos: str) -> None:
        self.identidades = {
            f"g-{quien}": IdentidadGoogle(email=correo, sub=str(sub))
            for sub, (quien, correo) in enumerate(correos.items(), 1)
        }
        self.nonces: list[str] = []

    def url_autorizacion(self, state: str) -> str:
        return f"https://google.test/auth?state={state}"

    async def identidad(self, code: str, nonce: str) -> IdentidadGoogle | None:
        self.nonces.append(nonce)
        return self.identidades.get(code)


@dataclass
class Mundo:
    """Todo lo que ve el proveedor: reloj, almacén, Google, usuarios, allowlist y auditoría."""

    google: GoogleFalso
    reloj: Reloj = field(default_factory=Reloj)
    almacen: AlmacenEnMemoria = field(init=False)
    usuarios: dict[int, dict[str, Any]] = field(default_factory=dict)
    permitidos: set[str] = field(default_factory=set)
    auditoria: list[tuple[str, int | None, dict[str, Any]]] = field(default_factory=list)
    #: Rate limit: llamadas vistas ``(clave, máximo, ventana)`` y claves que se niegan.
    limites: list[tuple[str, int, int]] = field(default_factory=list)
    negadas: set[str] = field(default_factory=set)
    #: Usuarios con un TOTP confirmado; su secreto a ``None`` simula un fallo de descifrado.
    con_totp: set[int] = field(default_factory=set)
    secreto: str | None = "SECRETO-VALIDO"  # pragma: allowlist secret
    recovery_codes: dict[int, set[str]] = field(default_factory=dict)
    fallos_mfa: dict[int, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.almacen = AlmacenEnMemoria(self.reloj)

    def proveedor(self, **extra: Any) -> ProveedorOutvey:
        return ProveedorOutvey(
            self.almacen,
            self.google,
            usuarios=self.por_email,
            usuario_por_id=self.por_id,
            acceso_permitido=lambda email: email.strip().lower() in self.permitidos,
            totp_requerido=lambda user_id: user_id in self.con_totp,
            totp_secreto=self.secreto_totp,
            totp_verificar=lambda _uid, secreto, code: (secreto, code) == (self.secreto, "123456"),
            totp_recovery=self.usar_recovery,
            mfa_bloqueado=lambda user_id, *, max_attempts, **_: (
                self.fallos_mfa.get(user_id, 0) >= max_attempts,
                60.0,
            ),
            mfa_apuntar_fallo=self.mfa_apuntar_fallo,
            mfa_limpiar_fallos=lambda user_id: self.fallos_mfa.pop(user_id, None),
            reloj=self.reloj,
            auditar=lambda accion, uid, detalle: self.auditoria.append((accion, uid, {**detalle})),
            limitar=self.limitar,
            **extra,
        )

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

    def secreto_totp(self, user_id: int) -> dict[str, Any] | None:
        if user_id in self.con_totp and self.secreto is not None:
            return {"secret": self.secreto, "confirmed": True}
        return None

    def usar_recovery(self, user_id: int, code: str) -> bool:
        codigos = self.recovery_codes.get(user_id, set())
        valido = code in codigos
        codigos.discard(code)
        return valido

    def mfa_apuntar_fallo(self, user_id: int, **_: Any) -> int:
        self.fallos_mfa[user_id] = self.fallos_mfa.get(user_id, 0) + 1
        return self.fallos_mfa[user_id]

    def limitar(self, clave: str, maximo: int, ventana: int) -> bool:
        self.limites.append((clave, maximo, ventana))
        return clave not in self.negadas

    def acciones(self) -> list[str]:
        return [accion for accion, _, _ in self.auditoria]


def peticion(**campos: Any) -> AuthorizationParams:
    """Lo que el SDK pasa a ``authorize`` tras validar la URL."""
    base = {
        "state": ESTADO,
        "scopes": ["mcp"],
        "code_challenge": "desafio-pkce",
        "redirect_uri": REDIRECT,
        "redirect_uri_provided_explicitly": True,
        "resource": RESOURCE,
    }
    return AuthorizationParams.model_validate(base | campos)


def cliente_nuevo(
    *redirects: str, client_id: str = "cliente-1", **campos: Any
) -> OAuthClientInformationFull:
    base = {
        "client_id": client_id,
        "client_name": "Claude",
        "redirect_uris": redirects or (REDIRECT,),
        "token_endpoint_auth_method": "none",
        "scope": "mcp",
    }
    return OAuthClientInformationFull.model_validate(base | campos)


async def registrar(
    proveedor: ProveedorOutvey, client_id: str = "cliente-1", **campos: Any
) -> OAuthClientInformationFull:
    await proveedor.register_client(cliente_nuevo(client_id=client_id, **campos))
    cliente = await proveedor.get_client(client_id)
    assert cliente is not None
    return cliente


@dataclass
class Flujo:
    """Un cliente ya registrado recorriendo el login contra ``proveedor``."""

    proveedor: ProveedorOutvey
    cliente: OAuthClientInformationFull

    async def ir_a_google(self, **campos: Any) -> str:
        """``/authorize``: el ``state`` con el que Google devolverá a la persona."""
        return query(await self.proveedor.authorize(self.cliente, peticion(**campos)))["state"]

    async def volver_de_google(
        self, codigo: str | None, error: str | None = None, **campos: Any
    ) -> ConsentimientoPendiente | str:
        state = await self.ir_a_google(**campos)
        return await self.proveedor.iniciar_consentimiento(state, codigo, error)

    async def consentimiento(self, codigo: str, **campos: Any) -> ConsentimientoPendiente:
        """La pantalla de consentimiento; falla si el login se denegó antes."""
        paso = await self.volver_de_google(codigo, **campos)
        assert isinstance(paso, ConsentimientoPendiente), paso
        return paso

    async def login(
        self, codigo: str | None, error: str | None = None, *, aprobar: bool = True
    ) -> dict[str, str]:
        """El login entero: lo que le llega al cliente en su ``redirect_uri``."""
        vuelta = await self.volver_de_google(codigo, error)
        if isinstance(vuelta, ConsentimientoPendiente):
            vuelta = await self.proveedor.confirmar_consentimiento(vuelta.token, aprobar=aprobar)
        assert vuelta.startswith(REDIRECT + "?")
        respuesta = query(vuelta)
        # Toda vuelta dice qué servidor la firma (RFC 9207), también la que trae un error.
        assert respuesta.pop("iss") == RESOURCE.removesuffix("/mcp")
        return respuesta

    async def cargar_codigo(self, codigo: str) -> AuthorizationCode:
        cargado = await self.proveedor.load_authorization_code(self.cliente, codigo)
        assert cargado is not None
        return cargado

    async def canjear(self, codigo: AuthorizationCode | str) -> OAuthToken:
        if isinstance(codigo, str):
            codigo = await self.cargar_codigo(codigo)
        tokens = await self.proveedor.exchange_authorization_code(self.cliente, codigo)
        assert tokens.refresh_token is not None
        return tokens

    async def tokens(self) -> OAuthToken:
        return await self.canjear((await self.login("g-ana"))["code"])

    async def acceso(self, tokens: OAuthToken) -> AccessToken | None:
        return await self.proveedor.load_access_token(tokens.access_token)

    async def refresco(self, tokens: OAuthToken) -> TokenDeRefresco | None:
        return await self.proveedor.load_refresh_token(self.cliente, tokens.refresh_token)

    async def rotar(self, tokens: OAuthToken, scopes: list[str] | None = None) -> OAuthToken:
        cargado = await self.refresco(tokens)
        assert cargado is not None
        nuevos = await self.proveedor.exchange_refresh_token(
            self.cliente, cargado, scopes or cargado.scopes
        )
        assert nuevos.refresh_token is not None
        return nuevos
