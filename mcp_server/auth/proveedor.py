"""Servidor de autorización OAuth 2.1 del MCP interno (``mcp.server.auth``).

El MCP es su propio Authorization Server, como exige la especificación MCP
para los conectores de claude.ai, y delega la identidad en Google. Solo un
administrador activo de Outvey con acceso OAuth permitido obtiene tokens de
administración.

Con ``MCP_CLIENTES_ENABLED`` emite además tokens de **cliente**
(:mod:`mcp_server.perfiles`): para cualquier cuenta activa y permitida, atados a
la organización que la persona elige en el consentimiento. El perfil se decide en
``/authorize`` y se copia de fila en fila; ni el canje ni el refresh lo aceptan
de la petición.

Cómo lo maneja el SDK (``mcp==2.3.0``)
--------------------------------------
- ``/register`` (DCR) → :meth:`ProveedorOutvey.register_client`. Con
  ``MCP_CIMD_HOSTS``, un cliente puede en su lugar identificarse con la URL de su
  documento (:mod:`mcp_server.auth.cimd`), que resuelve ``get_client``.
- ``/authorize`` → :meth:`~ProveedorOutvey.authorize`: guarda la petición
  (``pendiente``, 10 min) y manda a Google. Google vuelve a nuestro callback,
  que llama a :meth:`~ProveedorOutvey.iniciar_consentimiento`, muestra la
  pantalla de consentimiento (+ TOTP si la cuenta lo tiene) y al confirmar
  llama a :meth:`~ProveedorOutvey.confirmar_consentimiento` (ambas rutas
  las monta el servidor).
- ``/token`` con ``authorization_code``: el SDK llama a
  ``load_authorization_code``, comprueba él mismo caducidad, cliente,
  ``redirect_uri`` y PKCE, y luego ``exchange_authorization_code``.
- ``/token`` con ``refresh_token``: ``load_refresh_token`` (aquí se detecta
  la reutilización) y ``exchange_refresh_token``.
- Cada petición a ``/mcp``: ``load_access_token``, que vuelve a mirar si el
  usuario sigue siendo admin (caché de 60 s). En las de cliente mira, sin caché,
  la cuenta y su pertenencia activa a la organización del token.
- ``/revoke``: ``load_access_token``/``load_refresh_token`` y ``revoke_token``.

Tokens opacos (``secrets.token_urlsafe(32)``); solo su ``sha256`` llega a la base
(``db/mcp_oauth.py``). Ningún valor de token se audita ni se registra.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import re
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal, ParamSpec, Protocol, TypeVar, cast
from urllib.parse import urlsplit

import anyio.to_thread
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    IdentityAssertionParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from config import settings
from config.settings import mcp_clientes_enabled, mcp_redirect_uris_extra
from db import mcp_oauth
from db.audit import log_event, registrar_mcp
from db.mcp_oauth import FilaCliente, FilaToken, TipoToken, TokenNuevo
from db.rate_limits import clear_mfa_attempts, is_mfa_locked_out, record_failed_mfa
from db.totp import get_totp_secret, has_confirmed_totp, use_recovery_code, use_totp_code
from db.users import (
    UsuarioActivo,
    get_active_user_by_email_ci,
    get_active_user_by_id,
)
from mcp_server.auth import cimd
from mcp_server.auth.google import ClienteGoogle
from mcp_server.perfiles import (
    SCOPE,
    SCOPE_CLIENTE,
    AccesoMcp,
    CodigoMcp,
    Concesion,
    Perfil,
    RefrescoMcp,
    concesion_de_datos,
    perfil_pedido,
    url_mcp_cliente,
    url_publica,
)
from observability.logging import get_logger
from services.access_grants import acceso_oauth_permitido
from services.organizations import es_miembro_activo, list_organizations
from services.rate_limiting import get_rate_limiter
from shared.audit_events import ORG_MCP_CLIENT_CONNECTED
from shared.auth_core import generate_oauth_state, oauth_state_nonce, verify_oauth_state

log = get_logger(__name__)

P = ParamSpec("P")
T = TypeVar("T")

#: Vidas (segundos), de las Global Constraints.
TTL_PENDIENTE = 600
#: Vida de la pantalla de consentimiento/TOTP tras volver de Google.
TTL_CONSENTIMIENTO = 300
TTL_CODIGO = 60
TTL_ACCESS = 3600
TTL_REFRESH = 30 * 86400
#: Cuánto vale la última comprobación de «sigue siendo admin» de un usuario.
CACHE_ADMIN = 60
#: Cada cuánto se vuelve a leer el documento de un cliente que se identifica con una URL.
TTL_CIMD = 3600
#: Lo mismo si la última lectura falló o su documento no se admitió.
REINTENTO_CIMD = 300

#: Cookie que liga la pantalla de consentimiento/TOTP al navegador que volvió de Google.
COOKIE_CONSENTIMIENTO = "mcp_consent"
_FASE_CONSENTIMIENTO = "consentimiento"
_RE_CODIGO_MFA = re.compile(r"^(?:[0-9]{6}|[0-9a-fA-F]{16})$")


@dataclass(frozen=True)
class ConsentimientoPendiente:
    """Datos para renderizar la pantalla de consentimiento (y TOTP si la cuenta lo tiene)."""

    token: str
    email: str
    client_id: str
    client_name: str | None
    redirect_uri: str
    scopes: tuple[str, ...]
    requiere_totp: bool
    perfil: Perfil = "admin"
    #: Solo en el perfil de cliente: ``(id, nombre)`` de las organizaciones entre las
    #: que la persona elige a cuál le da acceso.
    organizaciones: tuple[tuple[int, str], ...] = ()


class ErrorConsentimiento(Exception):
    """Error al confirmar consentimiento o verificar TOTP (reintentable salvo 503)."""

    def __init__(
        self,
        mensaje: str,
        *,
        status_code: int = 400,
        consentimiento: ConsentimientoPendiente | None = None,
    ) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.status_code = status_code
        self.consentimiento = consentimiento


#: Topes de lo que el DCR abierto y ``/authorize`` escriben en la base (R18).
MAX_CHARS_CLIENT_NAME = 200
MAX_REDIRECT_URIS = 5
MAX_CHARS_CAMPO = 500
MAX_ELEMENTOS_LISTA = 10
MAX_CHARS_CLIENTE = 8 * 1024
MAX_CHARS_STATE = 500
MAX_SCOPES = 10
MAX_CHARS_PETICION = 4 * 1024
#: Rate limits ``(clave, máximo, ventana en s)`` globales.
LIMITE_REGISTRO = ("mcp:oauth:registro", 30, 3600)
LIMITE_CIMD = ("mcp:oauth:cimd", 30, 3600)
LIMITE_AUTORIZAR = ("mcp:oauth:autorizar", 600, 3600)
#: Por ``client_id``: la clave es ``f"{LIMITE_AUTORIZAR[0]}:{client_id}"``.
LIMITE_AUTORIZAR_CLIENTE = 60
#: Por IP del cliente, en la misma ventana: ``f"{LIMITE_REGISTRO[0]}:ip:{ip}"``. Se
#: cuentan **antes** que los globales, para que una sola IP no agote el cupo de
#: todos. Solo rigen si se conoce la IP (:data:`ip_cliente`).
LIMITE_REGISTRO_IP = 10
LIMITE_AUTORIZAR_IP = 30

#: IP del cliente de la petición HTTP en curso, o ``None`` si no se conoce. La
#: fija el middleware del servidor (``mcp_server.servidor``): el SDK llama a
#: ``register_client`` y ``authorize`` sin la petición, y la IP real solo la sabe
#: quien lee las cabeceras (``api.middleware`` no se puede importar: capas).
ip_cliente: ContextVar[str | None] = ContextVar("mcp_ip_cliente", default=None)

#: Cookie que liga el login de Google al navegador que pidió ``/authorize``.
COOKIE_LOGIN = "mcp_login"
#: Cajón que abre el middleware del servidor en ``/authorize``: ``authorize`` deja
#: en él el valor de la cookie (``"valor"``) y el middleware lo manda con la
#: redirección. Un contenedor mutable y no un ``set`` del ``ContextVar``: lo que
#: se asigna dentro de una tarea hija del SDK no vuelve a quien lo abrió.
ligadura_navegador: ContextVar[dict[str, str] | None] = ContextVar(
    "mcp_ligadura_navegador", default=None
)

_LOOPBACK = frozenset({"localhost", "127.0.0.1"})
#: Métodos de ``/token`` en los que el cliente presenta un secreto.
_CON_SECRETO = frozenset({"client_secret_post", "client_secret_basic"})
#: Callbacks documentados de Anthropic para conectores MCP (claude.ai / claude.com).
REDIRECTS_CLAUDE = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)
_FORMAS_ADMITIDAS = (
    "redirect_uris admitidos: "
    + ", ".join(REDIRECTS_CLAUDE)
    + ", http://localhost[:puerto]/… y http://127.0.0.1[:puerto]/…"
    + " y los configurados en MCP_REDIRECT_URIS_EXTRA."
)


# ---------------------------------------------------------------------------
# Almacén
# ---------------------------------------------------------------------------


class AlmacenOAuth(Protocol):
    """La persistencia que usa el proveedor: el contrato de ``db/mcp_oauth.py``.

    Mismos nombres y firmas; los tests lo cumplen con un almacén en memoria.
    """

    def guardar_cliente(
        self,
        client_id: str,
        client_name: str | None,
        redirect_uris: list[str],
        datos: Mapping[str, object],
    ) -> None: ...

    def obtener_cliente(self, client_id: str) -> FilaCliente | None: ...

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
    ) -> None: ...

    def obtener_token(self, token: str, kind: TipoToken) -> FilaToken | None: ...

    def buscar_token(self, token: str, kind: TipoToken) -> FilaToken | None: ...

    def consumir_token(
        self, token: str, kind: Literal["pendiente"]
    ) -> tuple[FilaToken | None, bool]: ...

    def consumir_y_emitir(
        self,
        token: str,
        kind: Literal["code", "refresh"],
        nuevos: Sequence[TokenNuevo],
        *,
        family_id: str | None = None,
    ) -> tuple[FilaToken | None, bool]: ...

    def revocar_familia(self, family_id: str) -> int: ...

    def revocar_de_usuario(self, user_id: int) -> int: ...

    def revocar_token(self, token: str) -> None: ...


class AlmacenOAuthPostgres:
    """:class:`AlmacenOAuth` sobre Postgres: las funciones de ``db/mcp_oauth.py`` tal cual."""

    guardar_cliente = staticmethod(mcp_oauth.guardar_cliente)
    obtener_cliente = staticmethod(mcp_oauth.obtener_cliente)
    guardar_token = staticmethod(mcp_oauth.guardar_token)
    obtener_token = staticmethod(mcp_oauth.obtener_token)
    buscar_token = staticmethod(mcp_oauth.buscar_token)
    consumir_token = staticmethod(mcp_oauth.consumir_token)
    consumir_y_emitir = staticmethod(mcp_oauth.consumir_y_emitir)
    revocar_familia = staticmethod(mcp_oauth.revocar_familia)
    revocar_de_usuario = staticmethod(mcp_oauth.revocar_de_usuario)
    revocar_token = staticmethod(mcp_oauth.revocar_token)


# ---------------------------------------------------------------------------
# Auditoría y validaciones
# ---------------------------------------------------------------------------


def auditar_oauth(accion: str, user_id: int | None, detalle: Mapping[str, object]) -> bool:
    """Escribe ``accion`` en la cadena del MCP (``mcp_audit_log``); ``False`` si no pudo.

    No lanza: quien no puede seguir sin rastro mira lo que devuelve
    (``mcp_server.envoltura.herramienta``).

    Es la **única** llamada a ``registrar_mcp``: la auditoría OAuth de este
    módulo y la de las llamadas a tools pasan por aquí.

    ``detalle`` nunca lleva el valor de un token: solo cliente, familia, motivo
    y, en un login denegado, el correo que lo intentó.
    """
    # El primer argumento posicional de `registrar_mcp` es la clave opaca que
    # persigue el ratchet de identidad de `scripts/` (D18). Aquí vale `"user:{id}"` (o
    # `"anon"`), derivada del id y NO del correo, así que no amplía esa deuda; va
    # en posición para no nombrar el parámetro en un fichero nuevo.
    clave = f"user:{user_id}" if user_id is not None else "anon"
    try:
        registrar_mcp(clave, accion, json.dumps(dict(detalle), ensure_ascii=False), user_id=user_id)
    except Exception:
        log.exception("mcp_auditoria_no_escrita", accion=accion, user_id=user_id)
        return False
    return True


def _auditar_conexion_real(user_id: int, organization_id: int, cliente: str | None) -> None:
    """La conexión en el rastro **de la organización**, donde la ve quien la administra."""
    log_event(
        event_type=ORG_MCP_CLIENT_CONNECTED,
        actor=str(user_id),
        user_id=user_id,
        resource=f"org:{organization_id}",
        detail={"cliente": cliente},
    )


def _organizaciones_de(user_id: int) -> list[tuple[int, str]]:
    return [(o.id, o.name) for o in list_organizations(user_id)]


def secreto_de_cliente(client_id: str) -> str:
    """``client_secret`` de un cliente del DCR: ``HMAC-SHA256(SIGNING_KEY, client_id)``.

    El SDK compara el secreto en claro en ``/token``, así que no puede guardarse
    hasheado; derivarlo evita guardarlo: un volcado de ``mcp_oauth_clients`` no
    trae ninguno. Rotar ``SIGNING_KEY`` invalida los secretos de todos los
    clientes, que tienen que volver a añadirse.
    """
    clave = settings.SIGNING_KEY.get_secret_value().encode()
    return hmac.new(clave, f"mcp-client-secret:{client_id}".encode(), hashlib.sha256).hexdigest()


def ligadura_de_login(nonce: str) -> str:
    """Valor de la cookie :data:`COOKIE_LOGIN`: ``HMAC-SHA256(SIGNING_KEY, nonce)``.

    Sin estado: el callback de Google la recalcula desde el ``state``. Quien
    reciba la URL de Google de otro (un enlace pasado por un tercero) y complete
    el login no trae la cookie, porque el navegador que la recibió no es el suyo:
    el callback lo rechaza y el código nunca llega a emitirse.
    """
    clave = settings.SIGNING_KEY.get_secret_value().encode()
    return hmac.new(clave, f"mcp-login:{nonce}".encode(), hashlib.sha256).hexdigest()


def ligadura_de_consentimiento(token: str) -> str:
    """Valor de la cookie :data:`COOKIE_CONSENTIMIENTO`: ``HMAC-SHA256(SIGNING_KEY, token)``.

    Liga el formulario ``POST /oauth/consentimiento`` al navegador que recibió
    la página tras el callback de Google (protección CSRF y contra reenvío de
    enlaces).
    """
    clave = settings.SIGNING_KEY.get_secret_value().encode()
    return hmac.new(clave, f"mcp-consent:{token}".encode(), hashlib.sha256).hexdigest()


def vuelta_al_cliente(destino: str, **respuesta: str | None) -> str:
    """La redirección al cliente. Toda vuelta identifica al servidor que contesta.

    Es el ``iss`` de la RFC 9207, con el valor de ``issuer`` en los metadatos.
    """
    return construct_redirect_uri(destino, **respuesta, iss=url_publica())


def _es_loopback(uri: str) -> bool:
    """``http://localhost`` o ``http://127.0.0.1``, con cualquier puerto y ruta, sin fragmento.

    Compara el host ya parseado: ``http://localhost@evil.com/`` o
    ``http://localhost.evil.com/`` no pasan.
    """
    try:
        partes = urlsplit(uri)
        host = partes.hostname
        partes.port  # noqa: B018 — un puerto inválido lanza ValueError
    except ValueError:
        return False
    if partes.fragment:
        return False
    return partes.scheme.lower() == "http" and host in _LOOPBACK


def redirect_uri_admitido(uri: str) -> bool:
    """¿Admite el DCR este ``redirect_uri``? Allowlist cerrada (ruling R11).

    Exactos: los callbacks de Claude (:data:`REDIRECTS_CLAUDE`) y los de
    ``MCP_REDIRECT_URIS_EXTRA``. Además, el loopback (:func:`_es_loopback`)
    para Claude Code y MCP Inspector, que escuchan en un puerto local.

    Un https cualquiera no basta: el registro es abierto y Google solo enseña el
    selector de cuenta de la app de Outvey, ya consentida. Un atacante que
    registrase ``https://evil.example/cb`` y le pasara a un admin un enlace a
    ``/authorize`` con su client_id y su PKCE recibiría el código del admin y lo
    canjearía (*confused deputy*, que las buenas prácticas de seguridad de MCP
    exigen impedir). Como el SDK exige en ``/authorize`` que el redirect coincida
    exactamente con uno registrado, limitar lo registrable cierra el ataque.
    """
    return uri in REDIRECTS_CLAUDE or uri in mcp_redirect_uris_extra() or _es_loopback(uri)


def _limitar_real(clave: str, maximo: int, ventana: int) -> bool:
    """``services.rate_limiting``: ``True`` si cabe (falla cerrado si el backend cae)."""
    return get_rate_limiter().check(clave, max_calls=maximo, window_seconds=ventana)


def _exceso(valor: object, campo: str, tope: int = MAX_CHARS_CAMPO) -> str | None:
    """El primer tope que ``valor`` supera (texto, listas, objetos anidados), o ``None``."""
    if isinstance(valor, str):
        return f"{campo}: más de {tope} caracteres" if len(valor) > tope else None
    if isinstance(valor, list | tuple):
        maximo = MAX_REDIRECT_URIS if campo == "redirect_uris" else MAX_ELEMENTOS_LISTA
        if len(valor) > maximo:
            return f"{campo}: más de {maximo} elementos"
        return next((e for v in valor if (e := _exceso(v, campo)) is not None), None)
    if isinstance(valor, Mapping):
        for clave, v in valor.items():
            if (e := _exceso(str(clave), f"{campo}.{clave}")) or (e := _exceso(v, campo)):
                return e
    return None


def _exceso_de_cliente(datos: Mapping[str, object]) -> str | None:
    """Topes del registro: ``client_name``, ``redirect_uris``, cada campo y el total."""
    for campo, valor in datos.items():
        tope = MAX_CHARS_CLIENT_NAME if campo == "client_name" else MAX_CHARS_CAMPO
        if (e := _exceso(valor, campo, tope)) is not None:
            return e
    if len(json.dumps(dict(datos), ensure_ascii=False)) > MAX_CHARS_CLIENTE:
        return f"el registro ocupa más de {MAX_CHARS_CLIENTE} caracteres"
    return None


async def _en_hilo(f: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> T:
    """Llamada síncrona (BD, auditoría) fuera del bucle de eventos."""
    return await anyio.to_thread.run_sync(functools.partial(f, *args, **kwargs))


def _str_o_none(valor: object) -> str | None:
    return None if valor is None else str(valor)


def _concesion_de(credencial: AuthorizationCode | RefreshToken) -> Concesion:
    """La concesión del ``code``/``refresh`` que cargó este proveedor; de otro no se canjea nada."""
    if not isinstance(credencial, CodigoMcp | RefrescoMcp):
        raise TokenError("invalid_grant", "credencial inválida o ya usada")
    return credencial.concesion


# ---------------------------------------------------------------------------
# Proveedor
# ---------------------------------------------------------------------------


class ProveedorOutvey(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    """Proveedor OAuth del MCP: DCR, login con Google y tokens opacos rotativos."""

    def __init__(
        self,
        almacen: AlmacenOAuth,
        google: ClienteGoogle,
        *,
        usuarios: Callable[[str], UsuarioActivo | None] = get_active_user_by_email_ci,
        usuario_por_id: Callable[[int], UsuarioActivo | None] = get_active_user_by_id,
        acceso_permitido: Callable[[str], bool] = acceso_oauth_permitido,
        totp_requerido: Callable[[int], bool] = has_confirmed_totp,
        totp_secreto: Callable[[int], Mapping[str, object] | None] = get_totp_secret,
        totp_verificar: Callable[[int, str, str], bool] = use_totp_code,
        totp_recovery: Callable[[int, str], bool] = use_recovery_code,
        mfa_bloqueado: Callable[..., tuple[bool, float]] = is_mfa_locked_out,
        mfa_apuntar_fallo: Callable[..., int] = record_failed_mfa,
        mfa_limpiar_fallos: Callable[[int], None] = clear_mfa_attempts,
        reloj: Callable[[], float] = time.time,
        auditar: Callable[[str, int | None, Mapping[str, object]], object] = auditar_oauth,
        limitar: Callable[[str, int, int], bool] = _limitar_real,
        clientes_habilitados: Callable[[], bool] = mcp_clientes_enabled,
        organizaciones: Callable[[int], Sequence[tuple[int, str]]] = _organizaciones_de,
        es_miembro: Callable[[int, int], bool] = es_miembro_activo,
        auditar_conexion: Callable[[int, int, str | None], None] = _auditar_conexion_real,
        leer_cimd: Callable[[str], dict[str, object] | None] = cimd.leer_documento,
    ) -> None:
        self._almacen = almacen
        self._google = google
        self._usuarios = usuarios
        self._usuario_por_id = usuario_por_id
        self._acceso_permitido = acceso_permitido
        self._totp_requerido = totp_requerido
        self._totp_secreto = totp_secreto
        self._totp_verificar = totp_verificar
        self._totp_recovery = totp_recovery
        self._mfa_bloqueado = mfa_bloqueado
        self._mfa_apuntar_fallo = mfa_apuntar_fallo
        self._mfa_limpiar_fallos = mfa_limpiar_fallos
        self._reloj = reloj
        self._auditar_sync = auditar
        self._limitar = limitar
        self._clientes_habilitados = clientes_habilitados
        self._organizaciones = organizaciones
        self._es_miembro = es_miembro
        self._auditar_conexion = auditar_conexion
        self._leer_cimd = leer_cimd
        #: URL → a partir de cuándo se vuelve a leer su documento.
        self._cimd_proxima: dict[str, float] = {}
        #: user_id → (válido hasta, sigue siendo admin).
        self._cache_admin: dict[int, tuple[float, bool]] = {}

    # -- utilidades -------------------------------------------------------

    def _caduca(self, segundos: int) -> datetime:
        return datetime.fromtimestamp(self._reloj() + segundos, UTC)

    async def _auditar(
        self, accion: str, user_id: int | None, detalle: Mapping[str, object]
    ) -> None:
        await _en_hilo(self._auditar_sync, accion, user_id, detalle)

    def _admite(
        self,
        fila: UsuarioActivo | None,
        *,
        comprobar_acceso: bool = True,
        perfil: Perfil = "admin",
    ) -> tuple[int | None, str]:
        """La regla de acceso sobre una fila de ``users``: ``(user_id, motivo)``."""
        if fila is None or fila.get("deactivated_at") is not None:
            return None, "sin_usuario_activo"
        if perfil == "admin" and fila.get("is_admin") != 1:
            return None, "no_admin"
        if comprobar_acceso and not self._acceso_permitido(str(fila.get("email") or "")):
            return None, "fuera_de_allowlist"
        return int(fila["id"]), ""

    def _resolver_admin(
        self, email: str, sub: str, perfil: Perfil = "admin"
    ) -> tuple[int | None, str, bool]:
        """El ``usuario_activo_admin`` del login: ``(users.id, "", requiere_totp)`` o ``(None, motivo, False)``.

        Síncrona: allowlist, cuenta activa (correo sin distinguir mayúsculas) e
        ``is_admin`` (que el perfil ``cliente`` no exige); además, la regla de vinculación de proveedor (ADR-037: una
        cuenta ligada a otro proveedor o a otro ``sub`` de Google no se entrega).
        Si la cuenta tiene TOTP confirmado se marca ``requiere_totp=True`` para
        exigirlo en la pantalla de consentimiento en vez de bloquear al admin.
        """
        if not self._acceso_permitido(email):
            return None, "fuera_de_allowlist", False
        fila = self._usuarios(email)
        # Reutilizar la comprobación de allowlist cuando la fila tiene el mismo
        # correo (insensible a mayúsculas): evita consultar `access_grants` dos
        # veces en Postgres durante el mismo login.
        mismo_email = (
            fila is not None
            and str(fila.get("email") or "").strip().lower() == email.strip().lower()
        )
        user_id, motivo = self._admite(fila, comprobar_acceso=not mismo_email, perfil=perfil)
        if user_id is None or fila is None:
            return None, motivo, False
        if fila.get("oauth_provider") not in (None, "", "google") or fila.get("oauth_sub") not in (
            None,
            "",
            sub,
        ):
            return None, "cuenta_de_otro_proveedor", False
        return user_id, "", bool(self._totp_requerido(user_id))

    async def _usuario_sigue_admin(self, user_id: int, *, usar_cache: bool = True) -> bool:
        """Re-comprobación por petición (``is_admin``, ``deactivated_at``, allowlist), cacheada 60 s."""
        ahora = self._reloj()
        if usar_cache:
            cacheado = self._cache_admin.get(user_id)
            if cacheado is not None and cacheado[0] > ahora:
                return cacheado[1]

        def _comprobar() -> bool:
            return self._admite(self._usuario_por_id(user_id))[0] is not None

        sigue = await _en_hilo(_comprobar)
        self._cache_admin[user_id] = (ahora + CACHE_ADMIN, sigue)
        return sigue

    def _cliente_vigente(self, user_id: int, organization_id: int | None) -> bool:
        """¿Vale ahora mismo un token de cliente de esa persona sobre esa organización?

        Síncrona y sin caché: apagar el ajuste, desactivar la cuenta, quitarle el
        acceso, sacarla de la organización o borrar la organización cortan en la
        petición siguiente.
        """
        return (
            self._clientes_habilitados()
            and organization_id is not None
            and self._admite(self._usuario_por_id(user_id), perfil="cliente")[0] is not None
            and self._es_miembro(user_id, organization_id)
        )

    async def _sigue_autorizado(
        self, user_id: int, concesion: Concesion | None, *, usar_cache: bool = True
    ) -> bool:
        if concesion is None:
            return False
        if concesion.perfil == "cliente":
            return await _en_hilo(self._cliente_vigente, user_id, concesion.organization_id)
        return await self._usuario_sigue_admin(user_id, usar_cache=usar_cache)

    def _nuevos(
        self,
        client_id: str,
        user_id: int,
        scopes_access: list[str],
        scopes_refresh: list[str],
        resource: str | None,
        concesion: Concesion,
    ) -> tuple[str, str, list[TokenNuevo]]:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        datos = {"resource": resource, **concesion.como_datos()}
        nuevos = [
            TokenNuevo(
                token=access,
                kind="access",
                client_id=client_id,
                user_id=user_id,
                scopes=scopes_access,
                expires_at=self._caduca(TTL_ACCESS),
                datos=datos,
            ),
            TokenNuevo(
                token=refresh,
                kind="refresh",
                client_id=client_id,
                user_id=user_id,
                scopes=scopes_refresh,
                expires_at=self._caduca(TTL_REFRESH),
                datos=datos,
            ),
        ]
        return access, refresh, nuevos

    async def _tratar_reutilizacion(
        self, token: str, kind: Literal["code", "refresh"], client_id: str
    ) -> None:
        """Un ``code``/``refresh`` ya consumido vuelve: se revoca su familia y se audita.

        El canje sin tokens nuevos de :meth:`AlmacenOAuth.consumir_y_emitir` es
        el que revoca, en su misma transacción; no se emite nada.
        """
        fila, reutilizado = await _en_hilo(self._almacen.consumir_y_emitir, token, kind, [])
        if fila is not None and reutilizado:
            await self._auditar_reutilizacion(kind, fila, client_id)

    async def _auditar_reutilizacion(
        self, kind: Literal["code", "refresh"], fila: FilaToken, client_id: str
    ) -> None:
        accion = "mcp.codigo_reutilizado" if kind == "code" else "mcp.refresh_reutilizado"
        await self._auditar(
            accion,
            fila["user_id"],
            {"client_id": client_id, "family_id": _str_o_none(fila["family_id"])},
        )

    @staticmethod
    def _respuesta(access: str, refresh: str, scopes: list[str]) -> OAuthToken:
        return OAuthToken(
            access_token=access,  # token_type: "Bearer" por defecto
            expires_in=TTL_ACCESS,
            refresh_token=refresh,
            scope=" ".join(scopes) or None,
        )

    # -- clientes ---------------------------------------------------------

    async def _cabe(self, clave: str, maximo: int, ventana: int) -> bool:
        return await _en_hilo(self._limitar, clave, maximo, ventana)

    async def _cabe_por_ip(self, prefijo: str, maximo: int, ventana: int) -> bool:
        """Cuota por IP del cliente; sin IP conocida no limita (rigen solo los globales)."""
        ip = ip_cliente.get()
        return ip is None or await self._cabe(f"{prefijo}:ip:{ip}", maximo, ventana)

    async def permitir_ruta_oauth(
        self, prefijo: str, max_ip: int, max_global: int, ventana: int
    ) -> bool:
        """Cuota por IP y global para las rutas HTML de OAuth (callback y consentimiento)."""
        return await self._cabe_por_ip(prefijo, max_ip, ventana) and await self._cabe(
            prefijo, max_global, ventana
        )

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """El cliente registrado, si **todos** sus ``redirect_uris`` siguen en la allowlist.

        La allowlist puede encoger (``MCP_REDIRECT_URIS_EXTRA``) o el cliente
        venir de antes de que existiera: se vuelve a comprobar en cada uso.

        Un ``client_id`` que es una URL no se registra: se lee su documento (CIMD).
        """
        if cimd.es_url(client_id):
            if not cimd.url_admitida(client_id):
                return None
            await self._refrescar_cimd(client_id)
        fila = await _en_hilo(self._almacen.obtener_cliente, client_id)
        if fila is None:
            return None
        uris = [str(u) for u in fila["redirect_uris"] or []]
        if not uris or not all(redirect_uri_admitido(u) for u in uris):
            log.warning("mcp_oauth_cliente_fuera_de_allowlist", client_id=client_id)
            return None
        datos = dict(fila["datos"])
        # Sin la clave, el secreto no se guardó: se deriva (ver `register_client`).
        # Los clientes registrados antes la conservan, con su secreto aleatorio.
        if "client_secret" not in datos and datos.get("token_endpoint_auth_method") in _CON_SECRETO:
            datos["client_secret"] = secreto_de_cliente(client_id)
        if cimd.es_url(client_id):
            # Lo que el DCR da a quien no pide ámbito: `/authorize` fija luego el suyo.
            datos["scope"] = f"{SCOPE} {SCOPE_CLIENTE}" if self._clientes_habilitados() else SCOPE
            return cimd.ClienteCimd.model_validate(datos)
        return OAuthClientInformationFull.model_validate(datos)

    async def _refrescar_cimd(self, url: str) -> None:
        """Vuelve a leer el documento de ``url`` si ya toca (:data:`TTL_CIMD`).

        La copia guardada es la que se usa: la exige la clave foránea de los tokens y
        mantiene las conexiones vivas si el documento deja de responder. Descargar
        tiene un cupo, porque también lo provoca quien no se ha autenticado; es propio
        para que un documento caído no deje sin registro a los clientes de DCR.
        """
        ahora = self._reloj()
        if self._cimd_proxima.get(url, 0) > ahora or not await self._cabe_registro(LIMITE_CIMD):
            return
        self._cimd_proxima[url] = ahora + REINTENTO_CIMD
        datos = await _en_hilo(self._leer_cimd, url)
        if datos is None:
            return
        uris = cast("list[str]", datos["redirect_uris"])
        if (exceso := _exceso_de_cliente(datos)) or not all(map(redirect_uri_admitido, uris)):
            log.warning("mcp_cimd_cliente_rechazado", client_id=url, exceso=exceso)
            return
        nombre = _str_o_none(datos["client_name"])
        await _en_hilo(self._almacen.guardar_cliente, url, nombre, uris, datos)
        self._cimd_proxima[url] = ahora + TTL_CIMD

    async def _cabe_registro(self, limite: tuple[str, int, int] = LIMITE_REGISTRO) -> bool:
        clave, _, ventana = limite
        return await self._cabe_por_ip(clave, LIMITE_REGISTRO_IP, ventana) and await self._cabe(
            *limite
        )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if not await self._cabe_registro():
            raise RegistrationError(
                "invalid_client_metadata",
                "Demasiados registros de clientes en la última hora; inténtalo más tarde.",
            )
        if client_info.client_secret is not None and client_info.client_id is not None:
            # El SDK devuelve al cliente este mismo objeto tras llamarnos: el
            # secreto que recibe es el derivado, y en la base no queda ninguno.
            client_info.client_secret = secreto_de_cliente(client_info.client_id)
        datos = client_info.model_dump(mode="json")
        datos.pop("client_secret", None)
        if (exceso := _exceso_de_cliente(datos)) is not None:
            raise RegistrationError("invalid_client_metadata", f"Registro desmedido: {exceso}.")
        uris = [str(u) for u in client_info.redirect_uris or []]
        if not uris:
            raise RegistrationError("invalid_redirect_uri", "Hace falta al menos un redirect_uri.")
        for uri in uris:
            if not redirect_uri_admitido(uri):
                raise RegistrationError("invalid_redirect_uri", _FORMAS_ADMITIDAS)
        await _en_hilo(
            self._almacen.guardar_cliente,
            client_info.client_id,
            client_info.client_name,
            uris,
            datos,
        )

    # -- /authorize y vuelta de Google -----------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        clave, maximo, ventana = LIMITE_AUTORIZAR
        if not (
            await self._cabe_por_ip(clave, LIMITE_AUTORIZAR_IP, ventana)
            and await self._cabe(clave, maximo, ventana)
            # Un `client_id` de CIMD es el mismo para todo el que usa esa aplicación.
            and (
                cimd.es_url(client.client_id)
                or await self._cabe(
                    f"{clave}:{client.client_id}", LIMITE_AUTORIZAR_CLIENTE, ventana
                )
            )
        ):
            raise AuthorizeError(
                "temporarily_unavailable",
                "Demasiadas peticiones de autorización; inténtalo más tarde.",
            )
        scopes = params.scopes
        if scopes is None:
            scopes = client.scope.split() if client.scope else []
        perfil = perfil_pedido(params.resource)
        if perfil is None:
            raise AuthorizeError(
                "invalid_target", "`resource` tiene que ser la URL de este servidor MCP."
            )
        if perfil == "cliente":
            if not self._clientes_habilitados():
                raise AuthorizeError(
                    "access_denied", "Conectar un asistente no está disponible en este servidor."
                )
            # Lo que se concede lo fija el servidor, no lo que se pidió.
            scopes = [SCOPE_CLIENTE]
        else:
            scopes = [s for s in scopes if s != SCOPE_CLIENTE]
        datos = {**params.model_dump(mode="json"), "perfil": perfil}
        if params.state is not None and len(params.state) > MAX_CHARS_STATE:
            raise AuthorizeError("invalid_request", f"state de más de {MAX_CHARS_STATE} caracteres")
        if len(scopes) > MAX_SCOPES:
            raise AuthorizeError("invalid_request", f"más de {MAX_SCOPES} scopes")
        if len(json.dumps(datos, ensure_ascii=False)) > MAX_CHARS_PETICION:
            raise AuthorizeError(
                "invalid_request", f"petición de más de {MAX_CHARS_PETICION} caracteres"
            )
        state = generate_oauth_state()
        nonce = oauth_state_nonce(state)
        if nonce is None:  # pragma: no cover — generate_oauth_state siempre lo trae
            raise AuthorizeError("server_error", "state sin nonce")
        await _en_hilo(
            self._almacen.guardar_token,
            nonce,
            kind="pendiente",
            client_id=client.client_id,
            user_id=None,
            family_id=None,
            scopes=scopes,
            datos=datos,
            expires_at=self._caduca(TTL_PENDIENTE),
        )
        destino = self._google.url_autorizacion(state)
        # Lo último: con ``valor`` puesto, el middleware da por hecha la ida a Google.
        cajon = ligadura_navegador.get()
        if cajon is not None:
            cajon["valor"] = ligadura_de_login(nonce)
        return destino

    async def iniciar_consentimiento(
        self, state: str, code: str | None, error: str | None
    ) -> ConsentimientoPendiente | str:
        """Callback de Google: verifica identidad y abre la pantalla de consentimiento.

        Con el ``state`` inválido, caducado o ya usado no hay a quién volver:
        :class:`AuthorizeError` (``invalid_request``). Si Google deniega o la
        cuenta no es un admin admitido, devuelve directamente la URL de vuelta
        al cliente con ``error=access_denied`` (``str``). Si es un admin válido,
        guarda un token de consentimiento (5 min, en ``mcp_oauth_tokens`` con
        ``kind="pendiente"``) y devuelve :class:`ConsentimientoPendiente` para
        confirmar cliente, ``redirect_uri`` y TOTP (si la cuenta lo tiene).
        """
        # `verify_oauth_state` consulta el almacén de nonces (Redis): fuera del loop.
        if not await _en_hilo(verify_oauth_state, state):
            raise AuthorizeError("invalid_request", "state inválido o caducado")
        nonce = oauth_state_nonce(state)
        if nonce is None:  # pragma: no cover — verify_oauth_state ya exige la forma
            raise AuthorizeError("invalid_request", "state inválido o caducado")
        pendiente, _ = await _en_hilo(self._almacen.consumir_token, nonce, "pendiente")
        if pendiente is None:
            raise AuthorizeError("invalid_request", "petición de autorización caducada o ya usada")
        datos_pendiente: Mapping[str, object] = pendiente["datos"] or {}
        if (
            pendiente.get("user_id") is not None
            or datos_pendiente.get("fase") == _FASE_CONSENTIMIENTO
        ):
            raise AuthorizeError("invalid_request", "petición de autorización no válida")

        params = AuthorizationParams.model_validate(datos_pendiente)
        destino = str(params.redirect_uri)
        client_id = str(pendiente["client_id"])
        perfil: Perfil = "cliente" if datos_pendiente.get("perfil") == "cliente" else "admin"

        async def _denegar(motivo: str, email: str | None = None) -> str:
            detalle: dict[str, object] = {"motivo": motivo, "client_id": client_id}
            if email is not None:
                detalle["email"] = email
            await self._auditar("mcp.login_denegado", None, detalle)
            return vuelta_al_cliente(destino, error="access_denied", state=params.state)

        if error is not None or not code:
            return await _denegar("google")
        identidad = await self._google.identidad(code, nonce)
        if identidad is None:
            return await _denegar("google")
        user_id, motivo, requiere_totp = await _en_hilo(
            self._resolver_admin, identidad.email, identidad.sub, perfil
        )
        if user_id is None:
            return await _denegar(motivo, identidad.email.strip().lower())
        organizaciones: tuple[tuple[int, str], ...] = ()
        if perfil == "cliente":
            if not self._clientes_habilitados():
                return await _denegar("clientes_apagado")
            organizaciones = tuple(await _en_hilo(self._organizaciones, user_id))
            if not organizaciones:
                return await _denegar("sin_organizacion")

        cliente = await _en_hilo(self._almacen.obtener_cliente, client_id)
        client_name = (
            str(cliente["client_name"]) if cliente and cliente.get("client_name") else None
        )
        email_norm = identidad.email.strip().lower()
        scopes = list(pendiente["scopes"])
        token_consentimiento = secrets.token_urlsafe(32)
        await _en_hilo(
            self._almacen.guardar_token,
            token_consentimiento,
            kind="pendiente",
            client_id=client_id,
            user_id=user_id,
            family_id=None,
            scopes=scopes,
            datos={
                "fase": _FASE_CONSENTIMIENTO,
                "email": email_norm,
                "client_name": client_name,
                "requiere_totp": requiere_totp,
                "params": params.model_dump(mode="json"),
                "perfil": perfil,
            },
            expires_at=self._caduca(TTL_CONSENTIMIENTO),
        )
        return ConsentimientoPendiente(
            token=token_consentimiento,
            email=email_norm,
            client_id=client_id,
            client_name=client_name,
            redirect_uri=destino,
            scopes=tuple(scopes),
            requiere_totp=requiere_totp,
            perfil=perfil,
            organizaciones=organizaciones,
        )

    def _verificar_totp_sync(self, user_id: int, codigo_bruto: str | None) -> str:
        """Verifica TOTP o recovery code con el mismo lockout que la API web.

        Devuelve ``"ok"``, ``"bloqueado"``, ``"sin_clave"`` o ``"invalido"``.
        """
        ventana = float(settings.MFA_FAILURE_WINDOW_SECONDS)
        max_fallos = int(settings.MFA_MAX_FAILURES)
        bloqueado, _ = self._mfa_bloqueado(user_id, max_attempts=max_fallos, window_seconds=ventana)
        if bloqueado:
            return "bloqueado"
        self._mfa_apuntar_fallo(user_id, window_seconds=ventana)
        bloqueado_tras, _ = self._mfa_bloqueado(
            user_id, max_attempts=max_fallos + 1, window_seconds=ventana
        )
        if bloqueado_tras:
            return "bloqueado"
        codigo = (codigo_bruto or "").strip().lower()
        if not _RE_CODIGO_MFA.fullmatch(codigo):
            return "invalido"
        registro = self._totp_secreto(user_id)
        if registro is None or not registro.get("confirmed"):
            # El usuario tenía TOTP confirmado al abrir el consentimiento, pero
            # el secreto no se pudo descifrar (p. ej. falta TOTP_ENCRYPTION_KEY):
            # falla cerrado, nunca omite el segundo factor.
            log.error("mcp_totp_no_descifrable", user_id=user_id)
            return "sin_clave"
        valido = bool(
            codigo.isdecimal() and self._totp_verificar(user_id, str(registro["secret"]), codigo)
        )
        if not valido and len(codigo) == 16:
            valido = bool(self._totp_recovery(user_id, codigo))
        if not valido:
            return "invalido"
        self._mfa_limpiar_fallos(user_id)
        return "ok"

    async def confirmar_consentimiento(
        self,
        token: str,
        *,
        aprobar: bool,
        codigo_totp: str | None = None,
        organization_id: int | None = None,
    ) -> str:
        """Procesa el formulario de consentimiento (+ TOTP si aplica) y devuelve la redirección.

        ``organization_id`` es la elegida en el perfil de cliente: llega del
        formulario, así que se comprueba que la persona pertenece a ella.
        """
        fila = await _en_hilo(self._almacen.obtener_token, token, "pendiente")
        datos: Mapping[str, object] = (fila["datos"] if fila is not None else None) or {}
        if (
            fila is None
            or (user_id := fila["user_id"]) is None
            or datos.get("fase") != _FASE_CONSENTIMIENTO
        ):
            raise AuthorizeError("invalid_request", "petición de autorización caducada o ya usada")

        client_id = str(fila["client_id"])
        params = AuthorizationParams.model_validate(datos["params"])
        destino = str(params.redirect_uri)
        requiere_totp = bool(datos.get("requiere_totp"))
        perfil: Perfil = "cliente" if datos.get("perfil") == "cliente" else "admin"
        organizaciones: tuple[tuple[int, str], ...] = ()
        if perfil == "cliente":
            organizaciones = tuple(await _en_hilo(self._organizaciones, user_id))
        consentimiento = ConsentimientoPendiente(
            token=token,
            email=str(datos.get("email") or ""),
            client_id=client_id,
            client_name=str(datos["client_name"]) if datos.get("client_name") else None,
            redirect_uri=destino,
            scopes=tuple(fila["scopes"]),
            requiere_totp=requiere_totp,
            perfil=perfil,
            organizaciones=organizaciones,
        )

        if not aprobar:
            consumida, _ = await _en_hilo(self._almacen.consumir_token, token, "pendiente")
            if consumida is None:
                raise AuthorizeError(
                    "invalid_request", "petición de autorización caducada o ya usada"
                )
            await self._auditar("mcp.consentimiento_denegado", user_id, {"client_id": client_id})
            return vuelta_al_cliente(destino, error="access_denied", state=params.state)

        concesion = Concesion()
        if perfil == "cliente":
            # Antes del TOTP: elegir mal la organización no gasta un intento.
            if organization_id not in {id_ for id_, _ in organizaciones}:
                if organization_id is not None:
                    await self._auditar(
                        "mcp.login_denegado",
                        user_id,
                        {"motivo": "organizacion_ajena", "client_id": client_id},
                    )
                raise ErrorConsentimiento(
                    "Elige la organización a la que quieres dar acceso.",
                    status_code=400,
                    consentimiento=consentimiento,
                )
            concesion = Concesion("cliente", organization_id)

        if requiere_totp:
            estado_mfa = await _en_hilo(self._verificar_totp_sync, user_id, codigo_totp)
            if estado_mfa == "bloqueado":
                await self._auditar(
                    "mcp.totp_fallido", user_id, {"client_id": client_id, "motivo": "bloqueado"}
                )
                raise ErrorConsentimiento(
                    "Demasiados intentos fallidos de verificación. Espera unos minutos e inténtalo de nuevo.",
                    status_code=429,
                    consentimiento=consentimiento,
                )
            if estado_mfa == "sin_clave":
                await self._auditar(
                    "mcp.totp_fallido", user_id, {"client_id": client_id, "motivo": "sin_clave"}
                )
                raise ErrorConsentimiento(
                    "No se pudo verificar el segundo factor en este servidor. Contacta con un administrador.",
                    status_code=503,
                    consentimiento=None,
                )
            if estado_mfa != "ok":
                await self._auditar(
                    "mcp.totp_fallido",
                    user_id,
                    {"client_id": client_id, "motivo": "codigo_invalido"},
                )
                raise ErrorConsentimiento(
                    "Código de verificación no válido o ya usado. Introduce el siguiente código de 6 dígitos o un código de recuperación.",
                    status_code=400,
                    consentimiento=consentimiento,
                )

        consumida, _ = await _en_hilo(self._almacen.consumir_token, token, "pendiente")
        if consumida is None:
            raise AuthorizeError("invalid_request", "petición de autorización caducada o ya usada")

        if not await self._sigue_autorizado(user_id, concesion, usar_cache=False):
            await self._auditar(
                "mcp.login_denegado",
                user_id,
                {"motivo": "sin_permiso", "client_id": client_id},
            )
            return vuelta_al_cliente(destino, error="access_denied", state=params.state)

        codigo = secrets.token_urlsafe(32)
        await _en_hilo(
            self._almacen.guardar_token,
            codigo,
            kind="code",
            client_id=client_id,
            user_id=user_id,
            family_id=None,
            scopes=list(fila["scopes"]),
            datos={
                "code_challenge": params.code_challenge,
                "redirect_uri": destino,
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                # El token de cliente vale para el servidor de clientes y ningún otro.
                "resource": url_mcp_cliente() if perfil == "cliente" else params.resource,
                **concesion.como_datos(),
            },
            expires_at=self._caduca(TTL_CODIGO),
        )
        await self._auditar(
            "mcp.login_ok",
            user_id,
            {"client_id": client_id, "totp": requiere_totp, **concesion.como_auditoria()},
        )
        return vuelta_al_cliente(destino, code=codigo, state=params.state)

    # -- código de autorización ------------------------------------------

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        fila = await _en_hilo(self._almacen.buscar_token, authorization_code, "code")
        if fila is None or fila["client_id"] != client.client_id:
            return None
        if fila["revoked_at"] is not None:
            # Código ya canjeado: el SDK respondería invalid_grant sin llegar al
            # canje, así que la reutilización se trata aquí (RFC 6749 §4.1.2:
            # se revoca lo emitido con él).
            await self._tratar_reutilizacion(authorization_code, "code", client.client_id)
            return None
        if fila["expires_at"].timestamp() <= self._reloj():
            return None
        datos = fila["datos"] or {}
        concesion = concesion_de_datos(datos)
        if concesion is None:
            return None
        return CodigoMcp.model_validate(
            {
                "concesion": concesion,
                "code": authorization_code,
                "scopes": fila["scopes"],
                "expires_at": fila["expires_at"].timestamp(),
                "client_id": fila["client_id"],
                "code_challenge": datos["code_challenge"],
                "redirect_uri": datos["redirect_uri"],
                "redirect_uri_provided_explicitly": datos["redirect_uri_provided_explicitly"],
                "resource": datos.get("resource"),
                "subject": str(fila["user_id"]),
            }
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        user_id = int(authorization_code.subject or 0)
        concesion = _concesion_de(authorization_code)
        if not await self._sigue_autorizado(user_id, concesion, usar_cache=False):
            # Mismo texto que un código inválido: no se revela el motivo.
            raise TokenError("invalid_grant", "código de autorización inválido o ya usado")
        scopes = list(authorization_code.scopes)
        concesion = replace(
            concesion, conectado_en=datetime.fromtimestamp(self._reloj(), UTC).isoformat()
        )
        access, refresh, nuevos = self._nuevos(
            client.client_id, user_id, scopes, scopes, authorization_code.resource, concesion
        )
        fila, reutilizado = await _en_hilo(
            self._almacen.consumir_y_emitir, authorization_code.code, "code", nuevos
        )
        if fila is None or reutilizado:
            if fila is not None:
                # Otro canje del mismo código ganó; consumir_y_emitir ya revocó
                # lo que emitió.
                await self._auditar_reutilizacion("code", fila, client.client_id)
            raise TokenError("invalid_grant", "código de autorización inválido o ya usado")
        await self._auditar(
            "mcp.token_emitido",
            user_id,
            {
                "client_id": client.client_id,
                "family_id": _str_o_none(fila["family_id"]),
                **concesion.como_auditoria(),
            },
        )
        if concesion.organization_id is not None:
            await _en_hilo(
                self._auditar_conexion, user_id, concesion.organization_id, client.client_name
            )
        return self._respuesta(access, refresh, scopes)

    # -- refresh -----------------------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        fila = await _en_hilo(self._almacen.buscar_token, refresh_token, "refresh")
        if fila is None or fila["client_id"] != client.client_id:
            return None
        if fila["revoked_at"] is not None:
            await self._tratar_reutilizacion(refresh_token, "refresh", client.client_id)
            return None
        if fila["expires_at"].timestamp() <= self._reloj():
            return None
        # Nulo solo en `pendiente` (CHECK de v150); si llegara, se deniega.
        user_id = fila["user_id"]
        datos = fila["datos"] or {}
        concesion = concesion_de_datos(datos)
        if (
            user_id is None
            or concesion is None
            # `/mcp` rechazaría el access que saliera de él y el cliente volvería a
            # refrescar: denegarlo aquí es lo que le hace pedir login.
            or perfil_pedido(datos.get("resource")) != concesion.perfil
            or not await self._sigue_autorizado(user_id, concesion)
        ):
            return None
        return RefrescoMcp(
            concesion=concesion,
            token=refresh_token,
            client_id=fila["client_id"],
            scopes=list(fila["scopes"]),
            expires_at=int(fila["expires_at"].timestamp()),
            resource=datos.get("resource"),
            subject=str(user_id),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        user_id = int(refresh_token.subject or 0)
        concesion = _concesion_de(refresh_token)
        if concesion.perfil == "cliente":
            # Un ámbito, el suyo: el SDK ya rechaza pedir más; aquí no se lee.
            scopes = [SCOPE_CLIENTE]
        access, refresh, nuevos = self._nuevos(
            client.client_id,
            user_id,
            list(scopes),
            list(refresh_token.scopes),
            refresh_token.resource,
            concesion,
        )
        fila, reutilizado = await _en_hilo(
            self._almacen.consumir_y_emitir, refresh_token.token, "refresh", nuevos
        )
        if fila is None or reutilizado:
            if fila is not None:
                # Perdió la carrera con otro canje del mismo refresh: la familia
                # ya está revocada (lo hizo consumir_y_emitir).
                await self._auditar_reutilizacion("refresh", fila, client.client_id)
            raise TokenError("invalid_grant", "refresh token inválido o ya usado")
        await self._auditar(
            "mcp.token_rotado",
            user_id,
            {
                "client_id": client.client_id,
                "family_id": _str_o_none(fila["family_id"]),
                **concesion.como_auditoria(),
            },
        )
        return self._respuesta(access, refresh, list(scopes))

    # -- access y revocación ---------------------------------------------

    async def load_access_token(self, token: str) -> AccessToken | None:
        fila = await _en_hilo(self._almacen.obtener_token, token, "access")
        if fila is None:
            return None
        user_id = fila["user_id"]
        datos = fila["datos"] or {}
        concesion = concesion_de_datos(datos)
        if (
            user_id is None
            or concesion is None
            or not await self._sigue_autorizado(user_id, concesion)
        ):
            return None
        return AccesoMcp(
            concesion=concesion,
            token=token,
            client_id=fila["client_id"],
            scopes=list(fila["scopes"]),
            expires_at=int(fila["expires_at"].timestamp()),
            resource=datos.get("resource"),
            subject=str(user_id),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind: TipoToken = "refresh" if isinstance(token, RefreshToken) else "access"
        fila = await _en_hilo(self._almacen.buscar_token, token.token, kind)
        if fila is None:
            return
        familia = fila["family_id"]
        if familia is not None:
            await _en_hilo(self._almacen.revocar_familia, familia)
        else:
            await _en_hilo(self._almacen.revocar_token, token.token)
        await self._auditar(
            "mcp.token_revocado",
            fila["user_id"],
            {"client_id": token.client_id, "family_id": _str_o_none(familia)},
        )

    async def exchange_identity_assertion(
        self, client: OAuthClientInformationFull, params: IdentityAssertionParams
    ) -> OAuthToken:
        raise TokenError("unsupported_grant_type", "El grant jwt-bearer no está soportado.")
