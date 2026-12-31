"""Proveedor OAuth 2.1 del MCP interno (``mcp_server/auth``), sin Postgres ni Google.

Los dobles y los pasos del login están en ``tests/mcp_comun.py``; el mismo flujo contra
Postgres, en ``tests/test_mcp_proveedor_oauth_integration.py``.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import inspect
import json
import re
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_protocol_members

import httpx2 as httpx
import pytest
from mcp.server.auth.provider import (
    AuthorizeError,
    IdentityAssertionParams,
    RegistrationError,
    TokenError,
)
from mcp.server.auth.routes import create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions
from pydantic import AnyHttpUrl, SecretStr
from starlette.applications import Starlette

import db.mcp_oauth as db_oauth
from config import settings
from db.mcp_oauth import hash_token
from mcp_server.auth import proveedor as modulo
from mcp_server.auth.google import ClienteGoogleReal, IdentidadGoogle
from mcp_server.auth.proveedor import (
    AlmacenOAuth,
    AlmacenOAuthPostgres,
    ConsentimientoPendiente,
    ErrorConsentimiento,
    ProveedorOutvey,
)
from mcp_server.perfiles import url_mcp_cliente
from shared.auth_core import generate_oauth_state
from tests.mcp_comun import (
    ESTADO,
    REDIRECT,
    RESOURCE,
    Flujo,
    GoogleFalso,
    Mundo,
    cliente_nuevo,
    peticion,
    query,
    registrar,
)

pytestmark = pytest.mark.anyio

CHATGPT = "https://chatgpt.com/connector/oauth/abc123"


@pytest.fixture()
def mundo() -> Mundo:
    m = Mundo(
        GoogleFalso(
            ana="Ana@Empresa.ES",
            luis="luis@empresa.es",
            baja="baja@empresa.es",
            ajena="ajena@empresa.es",
        )
    )
    m.alta(1, "ana@empresa.es")
    m.alta(2, "luis@empresa.es", admin=False)
    m.alta(3, "baja@empresa.es", activo=False)
    m.alta(4, "ajena@empresa.es")
    m.permitidos.discard("ajena@empresa.es")  # admin, pero fuera de la allowlist
    return m


@pytest.fixture()
def proveedor(mundo: Mundo) -> ProveedorOutvey:
    return mundo.proveedor()


@pytest.fixture()
async def flujo(proveedor: ProveedorOutvey, mundo: Mundo) -> Flujo:
    cliente = await registrar(proveedor)
    mundo.limites.clear()
    return Flujo(proveedor, cliente)


@pytest.fixture(autouse=True)
def _sin_redirects_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """La allowlist de DCR no depende del entorno de quien corre los tests."""
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA", raising=False)


@contextlib.contextmanager
def _desde_la_ip(ip: str | None) -> Iterator[None]:
    """La IP del cliente de la «petición» (lo hace el middleware del servidor)."""
    marca = modulo.ip_cliente.set(ip)
    try:
        yield
    finally:
        modulo.ip_cliente.reset(marca)


# Registro dinámico (DCR)


@pytest.mark.parametrize(
    "redirect",
    [
        # Un https cualquiera abriría el *confused deputy*: un cliente registrado
        # por un atacante recibiría el código de un admin.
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
    proveedor: ProveedorOutvey, mundo: Mundo, redirect: str
) -> None:
    with pytest.raises(RegistrationError) as e:
        await proveedor.register_client(cliente_nuevo(REDIRECT, redirect))
    assert e.value.error == "invalid_redirect_uri"
    assert REDIRECT in (e.value.error_description or "")
    assert "localhost" in (e.value.error_description or "")
    assert mundo.almacen.clientes == {}


async def test_registro_rechaza_sin_redirect_uris(proveedor: ProveedorOutvey) -> None:
    with pytest.raises(RegistrationError):
        await proveedor.register_client(cliente_nuevo(redirect_uris=None))


async def test_registro_acepta_los_callbacks_de_claude_y_loopback(
    proveedor: ProveedorOutvey, mundo: Mundo
) -> None:
    uris = [
        REDIRECT,
        "https://claude.com/api/mcp/auth_callback",
        "http://localhost:6274/oauth/callback",
        "http://127.0.0.1:33418/",
        "http://localhost/cb",
    ]
    leido = await registrar(proveedor, redirect_uris=uris)
    assert mundo.almacen.clientes["cliente-1"]["redirect_uris"] == uris
    assert [str(u) for u in leido.redirect_uris or []] == uris
    assert leido.scope == "mcp" and leido.token_endpoint_auth_method == "none"
    assert await proveedor.get_client("no-existe") is None


async def test_registro_acepta_un_redirect_extra_solo_si_esta_configurado(
    proveedor: ProveedorOutvey, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(RegistrationError):
        await proveedor.register_client(cliente_nuevo(CHATGPT))
    monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", f" {CHATGPT} , https://otro.example/cb ,")
    await registrar(proveedor, redirect_uris=[CHATGPT])
    with pytest.raises(RegistrationError):  # exacta: ni un sufijo más
        await proveedor.register_client(cliente_nuevo(CHATGPT + "x", client_id="cliente-2"))


_LOOPBACKS = [f"http://localhost:{6000 + n}/cb" for n in range(6)]


@pytest.mark.parametrize(
    "campos",
    [
        pytest.param({"client_name": "x" * 201}, id="client_name_201"),
        pytest.param({"client_name": "x" * 100_000}, id="client_name_100000"),
        pytest.param({"redirect_uris": _LOOPBACKS}, id="seis_redirects"),
        pytest.param(
            {"redirect_uris": ["http://localhost:6000/" + "a" * 500]}, id="redirect_largo"
        ),
        pytest.param({"contacts": [f"c{n}@empresa.es" for n in range(11)]}, id="once_contactos"),
        pytest.param({"contacts": ["c" * 501]}, id="contacto_largo"),
        pytest.param({"client_uri": "https://claude.ai/" + "a" * 500}, id="client_uri_largo"),
        pytest.param({"software_id": "s" * 501}, id="software_id_largo"),
        pytest.param(
            {
                "jwks": {
                    "keys": [{"kid": str(n), "x": "k" * 490, "y": "k" * 490} for n in range(10)]
                }
            },
            id="jwks_que_pasa_de_8KB",
        ),
    ],
)
async def test_registro_rechaza_metadatos_desmedidos(
    proveedor: ProveedorOutvey, mundo: Mundo, campos: dict[str, object]
) -> None:
    """El DCR es abierto y escribe en la base de producción: todo campo tiene tope."""
    with pytest.raises(RegistrationError) as e:
        await proveedor.register_client(cliente_nuevo(**campos))
    assert e.value.error == "invalid_client_metadata"
    assert mundo.almacen.clientes == {}


async def test_registro_admite_los_topes_justos(proveedor: ProveedorOutvey) -> None:
    await registrar(
        proveedor,
        client_name="x" * 200,
        redirect_uris=_LOOPBACKS[:5],
        contacts=[f"c{n}@empresa.es" for n in range(10)],
        software_id="s" * 500,
    )


_REGISTRO = ("mcp:oauth:registro", 30, 3600)


@pytest.mark.parametrize(
    ("ip", "cubos"),
    [
        (None, [_REGISTRO]),
        ("203.0.113.9", [("mcp:oauth:registro:ip:203.0.113.9", 10, 3600), _REGISTRO]),
    ],
    ids=["global", "por_ip"],
)
async def test_registro_con_rate_limit_y_el_de_la_ip_antes_que_el_global(
    proveedor: ProveedorOutvey, mundo: Mundo, ip: str | None, cubos: list[Any]
) -> None:
    """Una sola IP no puede agotar el cupo de todos: su cubo se mira primero."""
    with _desde_la_ip(ip):
        await registrar(proveedor)
        assert mundo.limites == cubos
        mundo.limites.clear()
        mundo.negadas = {cubos[0][0]}
        with pytest.raises(RegistrationError) as e:
            await proveedor.register_client(cliente_nuevo(client_id="cliente-2"))
    assert "inténtalo más tarde" in (e.value.error_description or "")
    assert mundo.limites == cubos[:1]
    assert set(mundo.almacen.clientes) == {"cliente-1"}


async def test_cliente_con_redirect_ya_no_admitido_no_existe(
    proveedor: ProveedorOutvey, mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``get_client`` vuelve a pasar la allowlist a lo ya registrado."""
    mundo.almacen.guardar_cliente(
        "viejo", None, ["https://evil.example/cb"], {"client_id": "viejo", "redirect_uris": []}
    )
    assert await proveedor.get_client("viejo") is None
    monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", CHATGPT)
    await registrar(proveedor, "extra", redirect_uris=[REDIRECT, CHATGPT])
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA")
    assert await proveedor.get_client("extra") is None


# /authorize y callback de Google


async def test_authorize_redirige_a_google_con_state(flujo: Flujo, mundo: Mundo) -> None:
    url = await flujo.proveedor.authorize(flujo.cliente, peticion())
    assert url.startswith("https://google.test/auth?")
    state = query(url)["state"]
    assert state != ESTADO  # el state hacia Google es nuestro y firmado
    (pendiente,) = mundo.almacen.tokens.values()
    assert pendiente["kind"] == "pendiente" and pendiente["user_id"] is None
    assert pendiente["token_hash"] == hash_token(state.split(":")[0])
    assert pendiente["datos"]["state"] == ESTADO
    assert pendiente["datos"]["code_challenge"] == "desafio-pkce"
    assert pendiente["expires_at"].timestamp() == pytest.approx(mundo.reloj() + 600)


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
    flujo: Flujo, mundo: Mundo, campos: dict[str, object]
) -> None:
    """Cada ``/authorize`` guarda una fila ``pendiente``: con tope."""
    with pytest.raises(AuthorizeError) as e:
        await flujo.ir_a_google(**campos)
    assert e.value.error == "invalid_request"
    assert mundo.almacen.tokens == {}


_AUTORIZAR = [
    ("mcp:oauth:autorizar", 600, 3600),
    ("mcp:oauth:autorizar:cliente-1", 60, 3600),
]
_AUTORIZAR_IP = ("mcp:oauth:autorizar:ip:2001:db8:1:2::/64", 30, 3600)


@pytest.mark.parametrize(
    ("ip", "cubos", "agotado"),
    [
        (None, _AUTORIZAR, 0),
        (None, _AUTORIZAR, 1),
        ("2001:db8:1:2::/64", [_AUTORIZAR_IP, *_AUTORIZAR], 0),
    ],
    ids=["global", "por_cliente", "por_ip"],
)
async def test_authorize_con_rate_limit_por_ip_global_y_por_cliente(
    flujo: Flujo, mundo: Mundo, ip: str | None, cubos: list[Any], agotado: int
) -> None:
    with _desde_la_ip(ip):
        await flujo.ir_a_google()
        assert mundo.limites == cubos
        mundo.limites.clear()
        mundo.negadas = {cubos[agotado][0]}
        with pytest.raises(AuthorizeError) as e:
            await flujo.ir_a_google()
    assert e.value.error == "temporarily_unavailable"
    assert mundo.limites == cubos[: agotado + 1]  # los cubos siguientes no se tocan
    assert len(mundo.almacen.tokens) == 1


@pytest.mark.parametrize(
    "ligada",
    [{}, {"oauth_provider": "google", "oauth_sub": "1"}],
    ids=["sin_proveedor_ligado", "ligada_a_este_google"],
)
async def test_login_admin_vuelve_con_codigo_y_state(
    flujo: Flujo, mundo: Mundo, ligada: dict[str, str]
) -> None:
    """Google dice «Ana@Empresa.ES» y la cuenta es «ana@empresa.es»: es la misma."""
    mundo.usuarios[1].update(ligada)
    q = await flujo.login("g-ana")
    assert set(q) == {"code", "state"} and q["state"] == ESTADO
    assert len(q["code"]) >= 43  # token_urlsafe(32): 256 bits
    codigo = mundo.almacen.tokens[hash_token(q["code"])]
    assert codigo["kind"] == "code" and codigo["user_id"] == 1
    (nonce,) = mundo.google.nonces
    assert len(nonce) == 32
    assert mundo.acciones() == ["mcp.login_ok"]


_DE_MICROSOFT = {"oauth_provider": "microsoft", "oauth_sub": "1"}
_DE_OTRO_GOOGLE = {"oauth_provider": "google", "oauth_sub": "999"}


@pytest.mark.parametrize(
    ("codigo", "error", "cuenta", "motivo"),
    [
        ("g-luis", None, {}, "no_admin"),
        ("g-baja", None, {}, "sin_usuario_activo"),
        ("g-ajena", None, {}, "fuera_de_allowlist"),
        ("g-desconocido", None, {}, "google"),
        (None, "access_denied", {}, "google"),
        # ADR-037: el mismo correo en otro proveedor, o con otro `sub`, no es la misma persona.
        ("g-ana", None, _DE_MICROSOFT, "cuenta_de_otro_proveedor"),
        ("g-ana", None, _DE_OTRO_GOOGLE, "cuenta_de_otro_proveedor"),
    ],
)
async def test_login_denegado_vuelve_con_access_denied(
    flujo: Flujo,
    mundo: Mundo,
    codigo: str | None,
    error: str | None,
    cuenta: dict[str, str],
    motivo: str,
) -> None:
    mundo.usuarios[1].update(cuenta)
    assert await flujo.login(codigo, error) == {"error": "access_denied", "state": ESTADO}
    assert [f["kind"] for f in mundo.almacen.tokens.values()] == ["pendiente"]  # ningún código
    accion, _, detalle = mundo.auditoria[-1]
    assert (accion, detalle["motivo"]) == ("mcp.login_denegado", motivo)


async def test_consentimiento_cancelado_vuelve_con_access_denied(
    flujo: Flujo, mundo: Mundo
) -> None:
    q = await flujo.login("g-ana", aprobar=False)
    assert q == {"error": "access_denied", "state": ESTADO}
    assert "code" not in [f["kind"] for f in mundo.almacen.tokens.values()]
    assert mundo.acciones() == ["mcp.consentimiento_denegado"]


async def _aprobar(flujo: Flujo, paso: ConsentimientoPendiente, codigo_totp: str) -> str:
    return await flujo.proveedor.confirmar_consentimiento(
        paso.token, aprobar=True, codigo_totp=codigo_totp
    )


async def test_login_con_totp_confirmado_exige_y_verifica_segundo_factor(
    flujo: Flujo, mundo: Mundo
) -> None:
    mundo.con_totp.add(1)
    paso = await flujo.consentimiento("g-ana")
    assert paso.requiere_totp is True and paso.client_name == "Claude"

    # Código inválido: 400 reintentable sin consumir el token de consentimiento.
    with pytest.raises(ErrorConsentimiento) as exc:
        await _aprobar(flujo, paso, "000000")
    assert exc.value.status_code == 400 and exc.value.consentimiento is not None
    assert mundo.fallos_mfa[1] == 1

    assert "code" in query(await _aprobar(flujo, paso, "123456"))
    assert 1 not in mundo.fallos_mfa
    accion, _, detalle = mundo.auditoria[-1]
    assert accion == "mcp.login_ok" and detalle["totp"] is True


async def test_login_con_totp_acepta_recovery_code_y_bloquea_tras_fallos(
    flujo: Flujo, mundo: Mundo
) -> None:
    mundo.con_totp.add(1)
    mundo.recovery_codes[1] = {"0123456789abcdef"}
    paso = await flujo.consentimiento("g-ana")
    assert "code" in query(await _aprobar(flujo, paso, "0123456789abcdef"))
    assert mundo.recovery_codes[1] == set()

    paso = await flujo.consentimiento("g-ana")
    mundo.fallos_mfa[1] = 5
    with pytest.raises(ErrorConsentimiento) as exc:
        await _aprobar(flujo, paso, "123456")
    assert exc.value.status_code == 429

    # Si el secreto no se puede descifrar (falta TOTP_ENCRYPTION_KEY), falla cerrado.
    mundo.fallos_mfa.clear()
    mundo.secreto = None
    with pytest.raises(ErrorConsentimiento) as exc:
        await _aprobar(flujo, paso, "123456")
    assert exc.value.status_code == 503 and exc.value.consentimiento is None


@pytest.mark.parametrize("state", ["", "abc", "0" * 32 + ":123:firma", "a:b:c"])
async def test_state_falsificado_lanza_authorize_error(
    proveedor: ProveedorOutvey, state: str
) -> None:
    with pytest.raises(AuthorizeError) as e:
        await proveedor.iniciar_consentimiento(state, "g-ana", None)
    assert e.value.error == "invalid_request"


async def test_state_valido_sin_peticion_pendiente_o_ya_usado_lanza_authorize_error(
    flujo: Flujo, mundo: Mundo
) -> None:
    async def callback(state: str) -> None:
        await flujo.proveedor.iniciar_consentimiento(state, "g-ana", None)

    with pytest.raises(AuthorizeError):  # firmado, pero nadie pasó por /authorize
        await callback(generate_oauth_state())

    state = await flujo.ir_a_google()
    await callback(state)
    with pytest.raises(AuthorizeError):  # el mismo callback dos veces
        await callback(state)

    state = await flujo.ir_a_google()
    mundo.reloj.avanzar(601)  # la petición pendiente vive 10 min
    with pytest.raises(AuthorizeError):
        await callback(state)


# Código de autorización


async def test_load_authorization_code_reconstruye_la_peticion(flujo: Flujo, mundo: Mundo) -> None:
    code = (await flujo.login("g-ana"))["code"]
    cargado = await flujo.cargar_codigo(code)
    assert cargado.code == code and cargado.client_id == "cliente-1"
    assert cargado.code_challenge == "desafio-pkce"
    assert str(cargado.redirect_uri) == REDIRECT
    assert cargado.redirect_uri_provided_explicitly is True
    assert cargado.resource == RESOURCE
    assert cargado.scopes == ["mcp"]
    assert cargado.subject == "1"
    assert cargado.expires_at == pytest.approx(mundo.reloj() + 60)

    otro = await registrar(flujo.proveedor, "cliente-2")
    assert await flujo.proveedor.load_authorization_code(otro, code) is None


async def test_codigo_de_un_solo_uso(flujo: Flujo, mundo: Mundo) -> None:
    code = (await flujo.login("g-ana"))["code"]
    cargado = await flujo.cargar_codigo(code)
    primero = await flujo.canjear(cargado)
    assert primero.token_type == "Bearer" and primero.expires_in == 3600
    assert primero.scope == "mcp"
    assert await flujo.proveedor.load_authorization_code(flujo.cliente, code) is None
    with pytest.raises(TokenError) as e:  # dos canjes en vuelo con el mismo código cargado
        await flujo.canjear(cargado)
    assert e.value.error == "invalid_grant"
    # Reutilizar el código revoca lo que emitió.
    assert await flujo.acceso(primero) is None
    assert "mcp.codigo_reutilizado" in mundo.acciones()


async def test_codigo_caduca_a_los_60s(flujo: Flujo, mundo: Mundo) -> None:
    code = (await flujo.login("g-ana"))["code"]
    mundo.reloj.avanzar(59)
    cargado = await flujo.cargar_codigo(code)
    mundo.reloj.avanzar(2)
    assert await flujo.proveedor.load_authorization_code(flujo.cliente, code) is None
    with pytest.raises(TokenError) as e:
        await flujo.canjear(cargado)
    assert e.value.error == "invalid_grant"


async def test_el_canje_vuelve_a_mirar_si_sigue_siendo_admin(flujo: Flujo, mundo: Mundo) -> None:
    cargado = await flujo.cargar_codigo((await flujo.login("g-ana"))["code"])
    mundo.usuarios[1]["is_admin"] = 0
    with pytest.raises(TokenError) as e:
        await flujo.canjear(cargado)
    assert e.value.error == "invalid_grant"


# Access y refresh


async def test_access_token_valido(flujo: Flujo, mundo: Mundo) -> None:
    t = await flujo.tokens()
    access = await flujo.acceso(t)
    assert access is not None
    assert access.client_id == "cliente-1" and access.subject == "1"
    assert access.scopes == ["mcp"] and access.resource == RESOURCE
    assert access.expires_at == int(mundo.reloj() + 3600)
    assert await flujo.proveedor.load_access_token("inventado") is None
    # Un refresh no es un access.
    assert await flujo.proveedor.load_access_token(t.refresh_token) is None


async def test_refresh_rota_y_reutilizar_el_viejo_revoca_la_familia(
    flujo: Flujo, mundo: Mundo
) -> None:
    t = await flujo.tokens()
    cargado = await flujo.refresco(t)
    assert cargado is not None
    assert cargado.subject == "1" and cargado.resource == RESOURCE
    assert cargado.expires_at == int(mundo.reloj() + 30 * 86400)
    rotado = await flujo.rotar(t)
    assert rotado.refresh_token != t.refresh_token and rotado.access_token != t.access_token
    assert await flujo.acceso(rotado) is not None
    viejo, nuevo = (mundo.almacen.tokens[hash_token(x.refresh_token)] for x in (t, rotado))
    assert viejo["revoked_at"] is not None
    assert nuevo["family_id"] == viejo["family_id"]
    assert "mcp.token_rotado" in mundo.acciones()

    assert await flujo.refresco(t) is None  # reutilización
    assert await flujo.acceso(rotado) is None
    assert await flujo.acceso(t) is None
    assert await flujo.refresco(rotado) is None
    assert "mcp.refresh_reutilizado" in mundo.acciones()
    with pytest.raises(TokenError) as e:  # dos canjes en vuelo con el mismo refresh cargado
        await flujo.proveedor.exchange_refresh_token(flujo.cliente, cargado, ["mcp"])
    assert e.value.error == "invalid_grant"


async def test_refresh_de_otro_cliente_o_desconocido_no_existe(flujo: Flujo) -> None:
    t = await flujo.tokens()
    cargar = flujo.proveedor.load_refresh_token
    otro = await registrar(flujo.proveedor, "cliente-2")
    assert await cargar(otro, t.refresh_token) is None
    assert await cargar(flujo.cliente, "inventado") is None
    assert await cargar(flujo.cliente, t.access_token) is None
    # Nada de eso tocó la familia legítima.
    assert await flujo.acceso(t) is not None
    assert await flujo.refresco(t) is not None


@pytest.mark.parametrize(
    "resource",
    [None, "https://otro.example/mcp", url_mcp_cliente()],
    ids=["sin_resource", "otro_servidor", "otro_perfil"],
)
async def test_un_refresh_que_no_es_para_este_servidor_pide_entrar_de_nuevo(
    flujo: Flujo, mundo: Mundo, resource: str | None
) -> None:
    """Lo que saliera de él se rechazaría en ``/mcp``: el cliente no saldría de los 401."""
    t = await flujo.tokens()
    assert await flujo.refresco(t) is not None
    mundo.almacen.tokens[hash_token(t.refresh_token)]["datos"]["resource"] = resource
    assert await flujo.refresco(t) is None


async def test_el_access_caduca_en_1h_y_el_refresh_a_los_30_dias(
    flujo: Flujo, mundo: Mundo
) -> None:
    t = await flujo.tokens()
    mundo.reloj.avanzar(3599)
    assert await flujo.acceso(t) is not None
    mundo.reloj.avanzar(2)
    assert await flujo.acceso(t) is None
    mundo.reloj.avanzar(30 * 86400 - 3600)
    assert await flujo.refresco(t) is None


@pytest.mark.parametrize(
    "perder",
    [
        lambda m: m.usuarios[1].update(is_admin=0),
        lambda m: m.usuarios[1].update(deactivated_at=datetime(2026, 10, 1, tzinfo=UTC)),
        lambda m: m.permitidos.discard("ana@empresa.es"),
    ],
    ids=["deja_de_ser_admin", "desactivado", "fuera_de_allowlist"],
)
async def test_los_tokens_caen_al_perder_el_acceso(
    flujo: Flujo, mundo: Mundo, perder: Callable[[Mundo], None]
) -> None:
    t = await flujo.tokens()
    assert await flujo.acceso(t) is not None
    perder(mundo)
    mundo.reloj.avanzar(30)
    assert await flujo.acceso(t) is not None  # caché de 60 s
    mundo.reloj.avanzar(31)
    assert await flujo.acceso(t) is None
    assert await flujo.refresco(t) is None


async def test_revocar_un_token_revoca_su_familia(flujo: Flujo, mundo: Mundo) -> None:
    t = await flujo.tokens()
    access = await flujo.acceso(t)
    assert access is not None
    await flujo.proveedor.revoke_token(access)
    assert await flujo.acceso(t) is None
    assert await flujo.refresco(t) is None
    assert "mcp.token_revocado" in mundo.acciones()


async def test_identity_assertion_no_soportado(flujo: Flujo) -> None:
    with pytest.raises(TokenError) as e:
        await flujo.proveedor.exchange_identity_assertion(
            flujo.cliente, IdentityAssertionParams(assertion="x.y.z")
        )
    assert e.value.error == "unsupported_grant_type"


async def test_audita_login_denegado_y_reutilizacion(flujo: Flujo, mundo: Mundo) -> None:
    await flujo.login("g-luis")
    code = (await flujo.login("g-ana"))["code"]
    t = await flujo.canjear(code)
    rotado = await flujo.rotar(t)
    assert await flujo.refresco(t) is None

    assert mundo.acciones() == [
        "mcp.login_denegado",
        "mcp.login_ok",
        "mcp.token_emitido",
        "mcp.token_rotado",
        "mcp.refresh_reutilizado",
    ]
    _, uid, denegado = mundo.auditoria[0]
    assert uid is None
    assert denegado["motivo"] == "no_admin" and denegado["email"] == "luis@empresa.es"
    assert {uid for _, uid, _ in mundo.auditoria[1:]} == {1}
    familia = mundo.almacen.tokens[hash_token(t.refresh_token)]["family_id"]
    assert mundo.auditoria[-1][2]["family_id"] == familia

    vista = json.dumps(mundo.auditoria, default=str)
    secretos = [code, t.access_token, t.refresh_token, rotado.access_token, rotado.refresh_token]
    assert not [s for s in (*secretos, *mundo.almacen.tokens) if s in vista]


# auditar_oauth y el adaptador de Postgres


def test_auditar_oauth_escribe_en_la_cadena_del_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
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
    def _cae(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit chain head/state does not match mcp_audit_log")

    monkeypatch.setattr(modulo, "registrar_mcp", _cae)
    assert modulo.auditar_oauth("mcp.login_ok", 7, {}) is False


def test_auditar_oauth_es_la_unica_llamada_a_registrar_mcp() -> None:
    """La clave ``"user:{id}"`` de la auditoría se construye en un solo sitio."""
    raiz = Path(__file__).resolve().parents[1] / "mcp_server"
    llamadas = [
        f.relative_to(raiz).as_posix()
        for f in raiz.rglob("*.py")
        for _ in re.findall(r"(?:registrar_mcp|log_action)\(", f.read_text(encoding="utf-8"))
    ]
    assert llamadas == ["auth/proveedor.py"]


@pytest.mark.parametrize("nombre", sorted(get_protocol_members(AlmacenOAuth)))
def test_almacen_postgres_delega_en_db_mcp_oauth(nombre: str) -> None:
    def firma(f: Any) -> list[tuple[str, Any, Any]]:
        return [(p.name, p.kind, p.default) for p in inspect.signature(f).parameters.values()]

    original = getattr(db_oauth, nombre)
    assert getattr(AlmacenOAuthPostgres(), nombre) is original
    assert firma(getattr(AlmacenOAuth, nombre))[1:] == firma(original)  # sin `self`


# ClienteGoogleReal (red simulada con httpx.MockTransport)


@pytest.fixture()
def google_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "id-google.apps.example")
    monkeypatch.setenv(
        "MCP_GOOGLE_REDIRECT_URI", "https://mcp.outvey.example/oauth/google/callback"
    )


def test_url_de_google(google_config: None) -> None:
    state = generate_oauth_state()
    url = ClienteGoogleReal().url_autorizacion(state)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query(url) == {
        "client_id": "id-google.apps.example",
        "redirect_uri": "https://mcp.outvey.example/oauth/google/callback",
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": state.split(":")[0],
        "prompt": "select_account",
        "access_type": "online",
    }


async def test_identidad_de_google(google_config: None) -> None:
    peticiones: list[httpx.Request] = []
    verificados: list[Any] = []

    def _token(peticion: httpx.Request) -> httpx.Response:
        peticiones.append(peticion)
        return httpx.Response(200, json={"id_token": "jwt"})

    def _verificar(jwt: str, *, audience: str, expected_nonce: str | None = None) -> Any:
        verificados.append((jwt, audience, expected_nonce))
        return {"email": " Ana@Empresa.ES ", "sub": "42", "email_verified": True}

    g = ClienteGoogleReal(transport=httpx.MockTransport(_token), verificar=_verificar)
    assert await g.identidad("codigo", "n" * 32) == IdentidadGoogle("Ana@Empresa.ES", "42")
    (enviada,) = peticiones
    assert str(enviada.url) == "https://oauth2.googleapis.com/token"
    form = query("?" + enviada.content.decode())
    assert form["code"] == "codigo" and form["grant_type"] == "authorization_code"
    assert form["redirect_uri"] == "https://mcp.outvey.example/oauth/google/callback"
    assert verificados == [("jwt", "id-google.apps.example", "n" * 32)]


_CON_JWT = httpx.Response(200, json={"id_token": "jwt"})
_CLAIMS = {"email": "a@b.es", "sub": "1"}


@pytest.mark.parametrize(
    ("respuesta", "claims"),
    [
        (httpx.Response(400, json={"error": "invalid_grant"}), _CLAIMS),
        (httpx.Response(200, json={}), _CLAIMS),
        (httpx.Response(200, json=["id_token", "jwt"]), _CLAIMS),
        (httpx.Response(200, text="no es json"), _CLAIMS),
        (httpx.ConnectError("sin red"), _CLAIMS),
        (_CON_JWT, None),
        (_CON_JWT, {**_CLAIMS, "email_verified": False}),
        (_CON_JWT, {**_CLAIMS, "email": "x@evil.com@b.es", "email_verified": True}),
        (_CON_JWT, {"sub": "1", "email_verified": True}),
    ],
)
async def test_identidad_de_google_rechaza(
    google_config: None, respuesta: httpx.Response | Exception, claims: dict[str, object] | None
) -> None:
    def _token(_peticion: httpx.Request) -> httpx.Response:
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    g = ClienteGoogleReal(transport=httpx.MockTransport(_token), verificar=lambda *_, **__: claims)
    assert await g.identidad("codigo", "n" * 32) is None


# Extremo a extremo por los handlers reales del SDK

_VERIFICADOR = "v" * 64
_REGISTRO_PUBLICO = {"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"}


@contextlib.asynccontextmanager
async def _por_el_sdk(proveedor: ProveedorOutvey) -> AsyncIterator[httpx.AsyncClient]:
    """Las rutas OAuth del SDK, con el middleware que liga el login al navegador."""
    from mcp_server.servidor import _CookieDeLogin

    app = Starlette(
        routes=create_auth_routes(
            proveedor,
            AnyHttpUrl("https://mcp.outvey.example"),
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=["mcp"], default_scopes=["mcp"]
            ),
        )
    )
    app.add_middleware(_CookieDeLogin, segura=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.outvey.example"
    ) as http:
        yield http


async def _authorize(http: httpx.AsyncClient, client_id: str) -> httpx.Response:
    desafio = base64.urlsafe_b64encode(hashlib.sha256(_VERIFICADOR.encode()).digest())
    return await http.get(
        "/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": desafio.decode().rstrip("="),
            "code_challenge_method": "S256",
            "state": ESTADO,
            "resource": RESOURCE,
        },
    )


async def _canje(
    http: httpx.AsyncClient, proveedor: ProveedorOutvey, client_id: str
) -> dict[str, str]:
    """``/authorize`` del SDK y la vuelta de Google: el cuerpo con el que pedir ``/token``."""
    r = await _authorize(http, client_id)
    assert r.status_code == 302, r.text
    state = query(r.headers["location"])["state"]
    paso = await proveedor.iniciar_consentimiento(state, "g-ana", None)
    assert isinstance(paso, ConsentimientoPendiente)
    q = query(await proveedor.confirmar_consentimiento(paso.token, aprobar=True))
    assert q["state"] == ESTADO
    return {
        "grant_type": "authorization_code",
        "code": q["code"],
        "redirect_uri": REDIRECT,
        "client_id": client_id,
        "code_verifier": _VERIFICADOR,
    }


def _error(r: httpx.Response) -> tuple[int, str]:
    return r.status_code, r.json()["error"]


async def test_flujo_completo_por_los_handlers_del_sdk(
    proveedor: ProveedorOutvey, mundo: Mundo
) -> None:
    """``/register`` → ``/authorize`` → callback → ``/token`` (código y refresh) con el SDK."""
    async with _por_el_sdk(proveedor) as http:
        r = await http.post(
            "/register", json={**_REGISTRO_PUBLICO, "redirect_uris": ["https://evil.example/cb"]}
        )
        assert _error(r) == (400, "invalid_redirect_uri")
        r = await http.post("/register", json={**_REGISTRO_PUBLICO, "client_name": "x" * 100_000})
        assert _error(r) == (400, "invalid_client_metadata")
        r = await http.post("/register", json=_REGISTRO_PUBLICO)
        assert r.status_code == 201, r.text
        client_id = r.json()["client_id"]

        canje = await _canje(http, proveedor, client_id)
        r = await http.post("/token", data={**canje, "code_verifier": "otro-" + _VERIFICADOR})
        assert _error(r) == (400, "invalid_grant")  # PKCE
        r = await http.post("/token", data=canje)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["token_type"] == "Bearer" and t["expires_in"] == 3600 and t["scope"] == "mcp"
        r = await http.post("/token", data=canje)
        assert _error(r) == (400, "invalid_grant")  # un solo uso
        # Reutilizar el código revocó lo que emitió: se vuelve a empezar.
        assert await proveedor.load_access_token(t["access_token"]) is None

        t = (await http.post("/token", data=await _canje(http, proveedor, client_id))).json()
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
        assert _error(r) == (400, "invalid_grant")
        assert await proveedor.load_access_token(t2["access_token"]) is None
    assert mundo.acciones().count("mcp.refresh_reutilizado") == 1


async def test_authorize_por_el_sdk_manda_la_cookie_que_liga_el_login_al_navegador(
    proveedor: ProveedorOutvey,
) -> None:
    async with _por_el_sdk(proveedor) as http:
        client_id = (await http.post("/register", json=_REGISTRO_PUBLICO)).json()["client_id"]
        r = await _authorize(http, client_id)
        assert r.status_code == 302 and r.headers["location"].startswith("https://google.test/")
        ligadura = modulo.ligadura_de_login(query(r.headers["location"])["state"].split(":")[0])
        assert r.headers["set-cookie"].startswith(f"{modulo.COOKIE_LOGIN}={ligadura};")
        # Una petición rechazada (cliente que no existe) no fija cookie alguna.
        assert "set-cookie" not in (await _authorize(http, "no-existe")).headers


async def test_un_fallo_al_guardar_la_peticion_vuelve_al_cliente_con_su_error_y_el_iss(
    proveedor: ProveedorOutvey, mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _falla(*_: object, **__: object) -> None:
        raise RuntimeError("base caída")

    async with _por_el_sdk(proveedor) as http:
        client_id = (await http.post("/register", json=_REGISTRO_PUBLICO)).json()["client_id"]
        monkeypatch.setattr(mundo.almacen, "guardar_token", _falla)
        r = await _authorize(http, client_id)
    q = query(r.headers["location"])
    assert (q["error"], q["state"]) == ("server_error", ESTADO)
    assert q.get("iss") == RESOURCE.removesuffix("/mcp")
    assert "set-cookie" not in r.headers


async def test_cliente_confidencial_sin_secreto_en_el_almacen(
    proveedor: ProveedorOutvey, mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/register`` con secreto: el almacén no lo guarda y ``/token`` lo comprueba igual."""
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))
    async with _por_el_sdk(proveedor) as http:
        r = await http.post(
            "/register",
            json={**_REGISTRO_PUBLICO, "token_endpoint_auth_method": "client_secret_post"},
        )
        assert r.status_code == 201, r.text
        client_id, secreto = r.json()["client_id"], r.json()["client_secret"]
        assert secreto == modulo.secreto_de_cliente(client_id)
        assert secreto not in json.dumps(mundo.almacen.clientes)
        assert "client_secret" not in mundo.almacen.clientes[client_id]["datos"]

        canje = await _canje(http, proveedor, client_id)
        otro = {**canje, "client_secret": "otro-" + secreto}  # pragma: allowlist secret
        r = await http.post("/token", data=otro)
        assert _error(r) == (401, "invalid_client")
        r = await http.post("/token", data={**canje, "client_secret": secreto})
        assert r.status_code == 200, r.text

    # Rotar SIGNING_KEY invalida el secreto derivado.
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("z" * 40))
    rotado = await proveedor.get_client(client_id)
    assert rotado is not None and rotado.client_secret != secreto


async def test_cliente_registrado_antes_conserva_su_secreto(
    proveedor: ProveedorOutvey, mundo: Mundo
) -> None:
    """Un cliente con el secreto guardado (anterior al derivado) sigue autenticando con él."""
    datos = {
        "client_id": "viejo",
        "client_secret": "aleatorio-de-antes",  # pragma: allowlist secret
        "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "client_secret_post",
    }
    mundo.almacen.guardar_cliente("viejo", None, [REDIRECT], datos)
    leido = await proveedor.get_client("viejo")
    assert leido is not None
    assert leido.client_secret == datos["client_secret"]
