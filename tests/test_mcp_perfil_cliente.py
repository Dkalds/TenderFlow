"""Ataques al perfil de cliente del MCP, sin Postgres ni Google (CU-50).

Cada test es un intento de saltarse una frontera de
``docs/rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md``: alcanzar una
herramienta de administración, convertir un token de cliente en uno de
administración, elegir una organización ajena, o seguir dentro después de perder el
acceso. Los mismos por HTTP y con datos reales están en
``tests/test_mcp_perfil_cliente_integration.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from mcp.server.auth.provider import AuthorizationParams, AuthorizeError, TokenError
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl

from mcp_server import envoltura, servidor
from mcp_server.auth import proveedor as modulo_proveedor
from mcp_server.auth.google import IdentidadGoogle
from mcp_server.auth.proveedor import (
    ConsentimientoPendiente,
    ErrorConsentimiento,
    ProveedorTenderFlow,
)
from mcp_server.perfiles import (
    HERRAMIENTAS_POR_PERFIL,
    SCOPE,
    SCOPE_CLIENTE,
    AccesoMcp,
    Concesion,
    concesion_de_datos,
    identidad_actual,
    perfil_pedido,
    url_mcp_cliente,
)
from mcp_server.tools.organizacion import TOOLS_CLIENTE
from shared.tenant_context import current_organization, organizacion_de_la_credencial
from tests.test_mcp_proveedor_oauth import (
    REDIRECT,
    AlmacenEnMemoria,
    GoogleFalso,
    Mundo,
    Reloj,
    _query,
)

pytestmark = pytest.mark.anyio

SOLO_ADMIN = HERRAMIENTAS_POR_PERFIL["admin"] - HERRAMIENTAS_POR_PERFIL["cliente"]
ANA, LUIS = 1, 2
ACME, OTRA = 10, 20


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Escena:
    """Un proveedor con dos personas: Ana, administradora de TenderFlow, y Luis, que no."""

    proveedor: ProveedorTenderFlow
    almacen: AlmacenEnMemoria
    mundo: Mundo
    reloj: Reloj
    miembros: dict[int, dict[int, str]]
    encendido: list[bool]
    conexiones: list[tuple[int, int, str | None]] = field(default_factory=list)

    async def registrar(self, scope: str | None) -> OAuthClientInformationFull:
        await self.proveedor.register_client(
            OAuthClientInformationFull(
                client_id="c-1",
                client_name="Claude",
                redirect_uris=[AnyUrl(REDIRECT)],
                token_endpoint_auth_method="none",
                scope=scope,
            )
        )
        cliente = await self.proveedor.get_client("c-1")
        assert cliente is not None
        return cliente

    async def autorizar(
        self,
        persona: str,
        *,
        resource: str | None = None,
        scopes: list[str] | None = None,
        registrado: str | None = f"{SCOPE} {SCOPE_CLIENTE}",
    ) -> tuple[OAuthClientInformationFull, ConsentimientoPendiente | str]:
        cliente = await self.registrar(registrado)
        url = await self.proveedor.authorize(
            cliente,
            AuthorizationParams(
                state="s",
                scopes=scopes,
                code_challenge="desafio",
                redirect_uri=AnyUrl(REDIRECT),
                redirect_uri_provided_explicitly=True,
                resource=resource,
            ),
        )
        pendiente = await self.proveedor.iniciar_consentimiento(
            _query(url)["state"], f"g-{persona}", None
        )
        return cliente, pendiente

    async def conectar(
        self, persona: str = "luis", organizacion: int = ACME
    ) -> tuple[OAuthClientInformationFull, str, str]:
        """Todo el recorrido hasta tener los tokens: ``(cliente, access, refresh)``."""
        cliente, pendiente = await self.autorizar(persona, resource=url_mcp_cliente())
        assert isinstance(pendiente, ConsentimientoPendiente), pendiente
        vuelta = await self.proveedor.confirmar_consentimiento(
            pendiente.token, aprobar=True, organization_id=organizacion
        )
        codigo = await self.proveedor.load_authorization_code(cliente, _query(vuelta)["code"])
        assert codigo is not None
        tokens = await self.proveedor.exchange_authorization_code(cliente, codigo)
        assert tokens.refresh_token is not None
        assert tokens.scope == SCOPE_CLIENTE
        return cliente, tokens.access_token, tokens.refresh_token


@pytest.fixture()
def escena(monkeypatch: pytest.MonkeyPatch) -> Escena:
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example")
    reloj = Reloj()
    almacen = AlmacenEnMemoria(reloj)
    mundo = Mundo()
    mundo.alta(ANA, "ana@empresa.es")
    mundo.alta(LUIS, "luis@empresa.es", admin=False)
    miembros = {ANA: {ACME: "Acme"}, LUIS: {ACME: "Acme"}}
    encendido = [True]
    conexiones: list[tuple[int, int, str | None]] = []
    proveedor = ProveedorTenderFlow(
        almacen,
        GoogleFalso(
            {
                "g-ana": IdentidadGoogle(email="ana@empresa.es", sub="1"),
                "g-luis": IdentidadGoogle(email="luis@empresa.es", sub="2"),
            }
        ),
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
        clientes_habilitados=lambda: encendido[0],
        organizaciones=lambda uid: list(miembros.get(uid, {}).items()),
        es_miembro=lambda uid, org: org in miembros.get(uid, {}),
        auditar_conexion=lambda *a: conexiones.append(a),
    )
    return Escena(proveedor, almacen, mundo, reloj, miembros, encendido, conexiones)


# ---------------------------------------------------------------------------
# Quién decide el perfil
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("resource", "scopes", "esperado"),
    [
        ("https://mcp.example/equipo/mcp", [SCOPE], "cliente"),
        ("https://mcp.example/equipo/mcp/", [SCOPE, SCOPE_CLIENTE], "cliente"),
        # Otro host con la misma ruta: ante la duda, el que alcanza menos.
        ("https://otro.example/equipo/mcp", [], "cliente"),
        (None, [SCOPE_CLIENTE], "cliente"),
        (None, [SCOPE, SCOPE_CLIENTE], "admin"),
        (None, [], "admin"),
        ("https://mcp.example/mcp", [SCOPE_CLIENTE], "admin"),
    ],
)
def test_perfil_pedido(resource: str | None, scopes: list[str], esperado: str) -> None:
    assert perfil_pedido(resource, scopes) == esperado


@pytest.mark.parametrize(
    "datos",
    [
        {"perfil": "admin"},
        {"perfil": "superadmin", "organization_id": 1},
        {"perfil": "cliente"},
        {"perfil": "cliente", "organization_id": "10"},
        {"perfil": "cliente", "organization_id": True},
    ],
)
def test_una_concesion_que_no_se_entiende_se_deniega(datos: dict[str, object]) -> None:
    assert concesion_de_datos(datos) is None


def test_un_token_anterior_a_los_perfiles_es_de_administracion() -> None:
    assert concesion_de_datos({"resource": "x"}) == Concesion("admin", None)
    assert concesion_de_datos(None) == Concesion("admin", None)


# ---------------------------------------------------------------------------
# Escalada: de cliente a administrador
# ---------------------------------------------------------------------------


async def test_un_administrador_que_conecta_el_de_cliente_recibe_un_token_de_cliente(
    escena: Escena,
) -> None:
    _, access, _ = await escena.conectar("ana")
    acceso = await escena.proveedor.load_access_token(access)
    assert isinstance(acceso, AccesoMcp)
    assert acceso.concesion.perfil == "cliente" and acceso.concesion.organization_id == ACME
    assert acceso.scopes == [SCOPE_CLIENTE]
    assert acceso.resource == url_mcp_cliente()


@pytest.mark.parametrize(
    ("resource", "scopes"),
    [
        ("https://mcp.example/mcp", [SCOPE]),
        ("https://mcp.example/mcp", [SCOPE_CLIENTE]),
        (None, [SCOPE]),
        (None, None),
    ],
)
async def test_quien_no_es_administrador_no_obtiene_un_token_de_administracion(
    escena: Escena, resource: str | None, scopes: list[str] | None
) -> None:
    _, vuelta = await escena.autorizar("luis", resource=resource, scopes=scopes)
    assert isinstance(vuelta, str) and _query(vuelta)["error"] == "access_denied"
    assert escena.mundo.auditoria[-1][2]["motivo"] == "no_admin"


async def test_pedir_los_dos_ambitos_en_la_ruta_de_cliente_da_solo_el_suyo(escena: Escena) -> None:
    _, pendiente = await escena.autorizar(
        "ana", resource=url_mcp_cliente(), scopes=[SCOPE, SCOPE_CLIENTE]
    )
    assert isinstance(pendiente, ConsentimientoPendiente)
    assert pendiente.scopes == (SCOPE_CLIENTE,) and pendiente.perfil == "cliente"


async def test_un_administrador_no_recibe_el_ambito_de_cliente_de_mas(escena: Escena) -> None:
    _, pendiente = await escena.autorizar("ana", resource="https://mcp.example/mcp")
    assert isinstance(pendiente, ConsentimientoPendiente)
    assert pendiente.scopes == (SCOPE,) and pendiente.perfil == "admin"


async def test_refrescar_pidiendo_otro_ambito_no_cambia_el_token(escena: Escena) -> None:
    cliente, _, refresh = await escena.conectar("ana")
    cargado = await escena.proveedor.load_refresh_token(cliente, refresh)
    assert cargado is not None
    # El SDK ya rechaza un ámbito que el refresh no tiene; esto es lo que pasaría si no.
    nuevos = await escena.proveedor.exchange_refresh_token(cliente, cargado, [SCOPE])
    assert nuevos.scope == SCOPE_CLIENTE
    acceso = await escena.proveedor.load_access_token(nuevos.access_token)
    assert isinstance(acceso, AccesoMcp)
    assert acceso.concesion.perfil == "cliente" and acceso.concesion.organization_id == ACME
    assert acceso.scopes == [SCOPE_CLIENTE]


async def test_una_credencial_que_no_cargo_el_proveedor_no_se_canjea(escena: Escena) -> None:
    from mcp.server.auth.provider import RefreshToken

    cliente, _, refresh = await escena.conectar()
    a_mano = RefreshToken(token=refresh, client_id="c-1", scopes=[SCOPE], subject=str(ANA))
    with pytest.raises(TokenError):
        await escena.proveedor.exchange_refresh_token(cliente, a_mano, [SCOPE])


# ---------------------------------------------------------------------------
# La organización: elegirla y dejar de estar en ella
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("elegida", [None, OTRA])
async def test_no_se_concede_una_organizacion_que_no_es_suya(
    escena: Escena, elegida: int | None
) -> None:
    _, pendiente = await escena.autorizar("luis", resource=url_mcp_cliente())
    assert isinstance(pendiente, ConsentimientoPendiente)
    assert pendiente.organizaciones == ((ACME, "Acme"),)
    with pytest.raises(ErrorConsentimiento) as exc:
        await escena.proveedor.confirmar_consentimiento(
            pendiente.token, aprobar=True, organization_id=elegida
        )
    # Vuelve a la pantalla con las suyas, y no se ha emitido ningún código.
    assert exc.value.consentimiento is not None
    assert not [t for t in escena.almacen.tokens.values() if t["kind"] == "code"]
    motivos = [d.get("motivo") for _, _, d in escena.mundo.auditoria]
    assert ("organizacion_ajena" in motivos) is (elegida is not None)


async def test_elegir_mal_la_organizacion_no_gasta_un_intento_de_totp(escena: Escena) -> None:
    escena.mundo.con_totp.add(LUIS)
    _, pendiente = await escena.autorizar("luis", resource=url_mcp_cliente())
    assert isinstance(pendiente, ConsentimientoPendiente) and pendiente.requiere_totp
    with pytest.raises(ErrorConsentimiento):
        await escena.proveedor.confirmar_consentimiento(
            pendiente.token, aprobar=True, organization_id=OTRA, codigo_totp="123456"
        )
    assert escena.mundo.fallos_mfa == {}
    with pytest.raises(ErrorConsentimiento, match="verificación"):
        await escena.proveedor.confirmar_consentimiento(
            pendiente.token, aprobar=True, organization_id=ACME, codigo_totp="000000"
        )


def _expulsar(e: Escena) -> None:
    e.miembros[LUIS].pop(ACME)


def _desactivar(e: Escena) -> None:
    e.mundo.alta(LUIS, "luis@empresa.es", admin=False, activo=False)


def _quitar_de_la_lista(e: Escena) -> None:
    e.mundo.permitidos.discard("luis@empresa.es")


def _apagar(e: Escena) -> None:
    e.encendido[0] = False


@pytest.mark.parametrize("corte", [_expulsar, _desactivar, _quitar_de_la_lista, _apagar])
async def test_perder_el_acceso_corta_en_la_peticion_siguiente(escena: Escena, corte: Any) -> None:
    cliente, access, refresh = await escena.conectar()
    assert await escena.proveedor.load_access_token(access) is not None

    corte(escena)

    # Sin avanzar el reloj: los 60 s de caché de administración no valen aquí.
    assert await escena.proveedor.load_access_token(access) is None
    assert await escena.proveedor.load_refresh_token(cliente, refresh) is None


async def test_expulsado_entre_el_consentimiento_y_el_canje(escena: Escena) -> None:
    cliente, pendiente = await escena.autorizar("luis", resource=url_mcp_cliente())
    assert isinstance(pendiente, ConsentimientoPendiente)
    vuelta = await escena.proveedor.confirmar_consentimiento(
        pendiente.token, aprobar=True, organization_id=ACME
    )
    codigo = await escena.proveedor.load_authorization_code(cliente, _query(vuelta)["code"])
    assert codigo is not None
    _expulsar(escena)
    with pytest.raises(TokenError):
        await escena.proveedor.exchange_authorization_code(cliente, codigo)
    assert escena.conexiones == []


async def test_un_consentimiento_no_emite_dos_codigos(escena: Escena) -> None:
    """Doble clic, botón atrás o un formulario capturado: el segundo envío no vale."""
    _, pendiente = await escena.autorizar("luis", resource=url_mcp_cliente())
    assert isinstance(pendiente, ConsentimientoPendiente)
    await escena.proveedor.confirmar_consentimiento(
        pendiente.token, aprobar=True, organization_id=ACME
    )
    with pytest.raises(AuthorizeError, match="ya usada"):
        await escena.proveedor.confirmar_consentimiento(
            pendiente.token, aprobar=True, organization_id=ACME
        )
    assert [t["kind"] for t in escena.almacen.tokens.values()].count("code") == 1


def _quitar_admin(e: Escena) -> None:
    e.mundo.alta(ANA, "ana@empresa.es", admin=False)


# `_expulsar` no está: vuelve a la pantalla de elegir organización.
@pytest.mark.parametrize(
    ("persona", "corte"),
    [
        ("luis", _desactivar),
        ("luis", _quitar_de_la_lista),
        ("luis", _apagar),
        ("ana", _quitar_admin),
    ],
)
async def test_perder_el_acceso_con_el_consentimiento_abierto_no_da_codigo(
    escena: Escena, persona: str, corte: Any
) -> None:
    resource = url_mcp_cliente() if persona == "luis" else "https://mcp.example/mcp"
    # Una conexión anterior deja caliente la caché del permiso: aquí no puede valer.
    _, anterior = await escena.autorizar(persona, resource=resource)
    assert isinstance(anterior, ConsentimientoPendiente)
    await escena.proveedor.confirmar_consentimiento(
        anterior.token, aprobar=True, organization_id=ACME
    )
    _, pendiente = await escena.autorizar(persona, resource=resource)
    assert isinstance(pendiente, ConsentimientoPendiente)

    corte(escena)

    vuelta = await escena.proveedor.confirmar_consentimiento(
        pendiente.token, aprobar=True, organization_id=ACME
    )
    assert _query(vuelta)["error"] == "access_denied"
    # Solo el código de la conexión anterior.
    assert [t["kind"] for t in escena.almacen.tokens.values()].count("code") == 1
    assert escena.mundo.auditoria[-1][2]["motivo"] == "sin_permiso"


async def test_apagado_no_se_puede_autorizar_un_cliente(escena: Escena) -> None:
    _apagar(escena)
    with pytest.raises(AuthorizeError) as exc:
        await escena.autorizar("luis", resource=url_mcp_cliente())
    assert exc.value.error == "access_denied"


async def test_apagado_a_mitad_del_login(escena: Escena) -> None:
    cliente = await escena.registrar(SCOPE_CLIENTE)
    url = await escena.proveedor.authorize(
        cliente,
        AuthorizationParams(
            state="s",
            scopes=[SCOPE_CLIENTE],
            code_challenge="d",
            redirect_uri=AnyUrl(REDIRECT),
            redirect_uri_provided_explicitly=True,
            resource=None,
        ),
    )
    _apagar(escena)
    vuelta = await escena.proveedor.iniciar_consentimiento(_query(url)["state"], "g-luis", None)
    assert isinstance(vuelta, str) and _query(vuelta)["error"] == "access_denied"


async def test_sin_ninguna_organizacion_no_hay_nada_que_conectar(escena: Escena) -> None:
    escena.miembros[LUIS].clear()
    _, vuelta = await escena.autorizar("luis", resource=url_mcp_cliente())
    assert isinstance(vuelta, str)
    assert escena.mundo.auditoria[-1][2]["motivo"] == "sin_organizacion"


async def test_la_conexion_queda_en_el_rastro_y_conserva_su_fecha_al_rotar(escena: Escena) -> None:
    cliente, _, refresh = await escena.conectar()
    assert escena.conexiones == [(LUIS, ACME, "Claude")]
    emitido = next(d for a, _, d in escena.mundo.auditoria if a == "mcp.token_emitido")
    assert emitido["organization_id"] == ACME and emitido["perfil"] == "cliente"
    cargado = await escena.proveedor.load_refresh_token(cliente, refresh)
    assert cargado is not None
    escena.reloj.avanzar(86_400)
    await escena.proveedor.exchange_refresh_token(cliente, cargado, [SCOPE_CLIENTE])
    fechas = {
        t["datos"]["conectado_en"]
        for t in escena.almacen.tokens.values()
        if t["kind"] in ("access", "refresh")
    }
    assert len(fechas) == 1 and None not in fechas
    # Rotar no es volver a conectar.
    assert len(escena.conexiones) == 1


# ---------------------------------------------------------------------------
# Los dos servidores: qué registran y a quién contestan
# ---------------------------------------------------------------------------


class _LimiterFalso:
    def __init__(self) -> None:
        self.claves: list[tuple[str, int, float]] = []
        self.negadas: set[str] = set()

    def check(self, key: str, *, max_calls: int = 0, window_seconds: float = 0) -> bool:
        self.claves.append((key, max_calls, window_seconds))
        return key not in self.negadas


@pytest.fixture()
def limiter(monkeypatch: pytest.MonkeyPatch) -> _LimiterFalso:
    falso = _LimiterFalso()
    monkeypatch.setattr(envoltura, "get_rate_limiter", lambda: falso)
    monkeypatch.setattr(envoltura, "_denegaciones_auditadas", {})
    return falso


@pytest.fixture()
def auditado(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    filas: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        modulo_proveedor, "registrar_mcp", lambda *a, **_: filas.append((a[1], json.loads(a[2])))
    )
    return filas


def _con_token(monkeypatch: pytest.MonkeyPatch, perfil: str, organizacion: int = ACME) -> None:
    acceso = AccesoMcp(
        token="t",
        client_id="c-1",
        scopes=[SCOPE_CLIENTE if perfil == "cliente" else SCOPE],
        subject=str(LUIS),
        concesion=Concesion("cliente", organizacion) if perfil == "cliente" else Concesion(),
    )
    monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)


@pytest.fixture()
def servidor_cliente(escena: Escena) -> Any:
    return servidor.crear_servidor_cliente(escena.proveedor)


async def test_el_servidor_de_cliente_solo_tiene_las_suyas(
    servidor_cliente: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _con_token(monkeypatch, "cliente")
    tools = await servidor_cliente.list_tools()
    assert {t.name for t in tools} == HERRAMIENTAS_POR_PERFIL["cliente"]
    assert await servidor_cliente.list_prompts() == []
    assert await servidor_cliente.list_resources() == []
    for t in tools:
        assert t.annotations.read_only_hint is True and t.annotations.open_world_hint is True
        assert "organization_id" not in t.input_schema["properties"], t.name
        for nombre, propiedad in t.input_schema["properties"].items():
            assert propiedad.get("description"), (t.name, nombre)
    # Ni siquiera nombra las que no tiene: el asistente las intentaría.
    publicado = json.dumps([t.model_dump(mode="json") for t in tools]) + (
        servidor_cliente.instructions or ""
    )
    for nombre in SOLO_ADMIN:
        assert nombre not in publicado


@pytest.mark.parametrize("nombre", sorted(SOLO_ADMIN))
async def test_token_de_cliente_contra_cada_herramienta_de_administracion(
    escena: Escena,
    servidor_cliente: Any,
    nombre: str,
    limiter: _LimiterFalso,
    auditado: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_token(monkeypatch, "cliente")
    with pytest.raises(ToolError, match="No existe la herramienta"):
        await servidor_cliente.call_tool(nombre, {"sql": "SELECT 1", "tabla": "users"})
    # Y aunque el token llegara al servidor de administración, tampoco.
    admin = servidor.crear_servidor(escena.proveedor)
    assert await admin.list_tools() == []
    with pytest.raises(ToolError, match="No existe la herramienta"):
        await admin.call_tool(nombre, {"sql": "SELECT 1", "tabla": "users"})
    # El intento queda a nombre de la organización, y con qué se intentó.
    assert [a for a, _ in auditado] == ["mcp.tool_desconocida"] * 2
    assert auditado[0][1]["args"]["tool"] == nombre
    assert auditado[0][1]["organization_id"] == ACME


async def test_la_propia_herramienta_comprueba_el_perfil(
    limiter: _LimiterFalso, auditado: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La última barrera: llamada sin pasar por ``call_tool``, tampoco corre."""
    corridas: list[str] = []
    de_admin = envoltura.herramienta("consultar_sql", lambda: corridas.append("admin") or {})
    de_cliente = envoltura.herramienta(
        "mi_agenda", lambda: corridas.append("cliente") or {}, perfil="cliente"
    )
    _con_token(monkeypatch, "cliente")
    with pytest.raises(ToolError, match="no da acceso"):
        await de_admin()
    _con_token(monkeypatch, "admin")
    with pytest.raises(ToolError, match="no da acceso"):
        await de_cliente()
    assert corridas == []


async def test_un_token_de_administracion_no_abre_el_servidor_de_cliente(
    servidor_cliente: Any,
    limiter: _LimiterFalso,
    auditado: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_token(monkeypatch, "admin")
    assert await servidor_cliente.list_tools() == []
    with pytest.raises(ToolError):
        await servidor_cliente.call_tool("mi_agenda", {})


@pytest.mark.parametrize("crear", ["crear_servidor", "crear_servidor_cliente"])
def test_registrar_una_herramienta_sin_clasificar_falla(escena: Escena, crear: str) -> None:
    app = getattr(servidor, crear)(escena.proveedor)

    def herramienta_nueva() -> dict[str, int]:
        return {}

    with pytest.raises(ValueError, match="HERRAMIENTAS_POR_PERFIL"):
        app.tool()(herramienta_nueva)
    with pytest.raises(ValueError, match="HERRAMIENTAS_POR_PERFIL"):
        app.add_tool(herramienta_nueva, name="otra_nueva")


def test_cada_herramienta_registrada_esta_clasificada_y_al_reves() -> None:
    assert {t[0] for t in servidor._TOOLS} == HERRAMIENTAS_POR_PERFIL["admin"]
    assert {t[0] for t in TOOLS_CLIENTE} == HERRAMIENTAS_POR_PERFIL["cliente"]
    # Las de SQL y esquema no pueden aparecer nunca en el perfil de cliente.
    assert not {"consultar_sql", "describir_esquema", "describir_tabla"} & {
        t[0] for t in TOOLS_CLIENTE
    }


async def test_la_llamada_corre_dentro_de_la_organizacion_del_token(
    limiter: _LimiterFalso,
    auditado: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visto: list[object] = []

    def espia(texto: str, limite: int = 5) -> dict[str, Any]:
        yo = identidad_actual()
        visto.append(
            (
                yo.user_id,
                yo.organization_id,
                current_organization(),
                organizacion_de_la_credencial(),
            )
        )
        return {"resultados": [1, 2]}

    _con_token(monkeypatch, "cliente")
    await envoltura.limitar_llamada("mi_agenda", {})
    await envoltura.herramienta("mi_agenda", espia, perfil="cliente")(
        texto="cuánto ofertamos a Pérez", limite=3
    )

    assert visto == [(LUIS, ACME, ACME, ACME)]
    # Nada de eso sobrevive a la llamada.
    assert current_organization() is None and organizacion_de_la_credencial() is None
    with pytest.raises(RuntimeError):
        identidad_actual()
    # Cuotas propias, por persona y organización y por organización.
    assert limiter.claves == [
        ("mcp:cliente:min:10:2", 30, 60),
        ("mcp:cliente:dia:10:2", 300, 86_400),
        ("mcp:organizacion:dia:10", 1_000, 86_400),
    ]
    ((accion, detalle),) = auditado
    assert accion == "mcp.mi_agenda"
    assert detalle["organization_id"] == ACME and detalle["perfil"] == "cliente"
    assert detalle["client_id"] == "c-1" and detalle["n_filas"] == 2
    # El texto libre no llega a `mcp_audit_log`, que se lee desde el MCP de administración.
    assert detalle["args"] == {"texto": "[24 caracteres]", "limite": 3}


async def test_agotar_la_cuota_de_la_organizacion_corta_y_se_audita_una_vez(
    servidor_cliente: Any,
    limiter: _LimiterFalso,
    auditado: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_token(monkeypatch, "cliente")
    limiter.negadas = {"mcp:organizacion:dia:10"}
    for _ in range(3):
        with pytest.raises(ToolError, match="tu organización ha agotado"):
            await servidor_cliente.call_tool("mi_agenda", {})
    assert len(auditado) == 1
    # A otra organización no le afecta.
    _con_token(monkeypatch, "cliente", OTRA)
    limiter.claves.clear()
    with pytest.raises(ToolError) as exc:
        await servidor_cliente.call_tool("mi_agenda", {"dias": "x"})
    assert "agotado" not in str(exc.value)


async def test_un_fallo_interno_no_cuenta_nada_al_cliente(
    limiter: _LimiterFalso, auditado: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def rota() -> dict[str, Any]:
        raise RuntimeError("tabla secreta")

    _con_token(monkeypatch, "cliente")
    with pytest.raises(ToolError) as exc:
        await envoltura.herramienta("mi_agenda", rota, perfil="cliente")()
    assert str(exc.value) == envoltura.ERROR_INTERNO_CLIENTE


# ---------------------------------------------------------------------------
# La pantalla de consentimiento
# ---------------------------------------------------------------------------


def _pantalla(**campos: Any) -> str:
    datos: dict[str, Any] = {
        "token": "tk",
        "email": "luis@empresa.es",
        "client_id": "c-1",
        "client_name": "<b>Claude</b>",
        "redirect_uri": REDIRECT,
        "scopes": (SCOPE_CLIENTE,),
        "requiere_totp": False,
        "perfil": "cliente",
        "organizaciones": ((ACME, "Acme & Hijos"), (OTRA, "Otra")),
    }
    pagina = servidor._pagina_consentimiento(ConsentimientoPendiente(**{**datos, **campos}))
    return bytes(pagina.body).decode()


def test_el_consentimiento_dice_que_sale_hacia_donde_y_de_que_organizacion() -> None:
    texto = _pantalla()
    assert "claude.ai" in texto and "proveedor de ese asistente" in texto
    assert "Acme &amp; Hijos" in texto and "&lt;b&gt;Claude&lt;/b&gt;" in texto
    assert "oportunidades" in texto and "cartera" in texto
    # Con varias, la persona tiene que elegir: ninguna viene marcada.
    assert "checked" not in texto and texto.count("type='radio'") == 2
    assert _pantalla(organizaciones=((ACME, "Acme"),)).count("checked") == 1


def test_el_consentimiento_de_una_aplicacion_local_lo_dice() -> None:
    assert "una aplicación de este ordenador" in _pantalla(redirect_uri="http://localhost:3000/cb")


def test_el_consentimiento_de_administracion_no_cambia() -> None:
    texto = _pantalla(perfil="admin", organizaciones=())
    assert "Autorizar acceso a TenderFlow MCP" in texto and "type='radio'" not in texto
