"""Servidor MCP de punta a punta, en proceso: HTTP → OAuth → tool → Postgres → auditoría.

JSON-RPC a mano: el servidor no guarda estado entre peticiones, así que cada POST tiene
su respuesta JSON. El token de acceso se siembra (lo que habría emitido el proveedor tras
el login con Google) y lo valida el proveedor real contra Postgres. ``consultar_sql`` lee
con el rol efímero de ``rol_mcp``; las tools de dominio, por ``DATABASE_URL``.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import httpx2 as httpx
import pytest
from mcp_types.version import LATEST_HANDSHAKE_VERSION
from starlette.testclient import TestClient

from config import settings
from db import mcp_oauth
from db.connection import connect_read
from db.upsert import Licitacion, upsert_licitaciones
from db.users import set_admin
from mcp_server.perfiles import DE_MERCADO
from mcp_server.servidor import crear_app
from mcp_server.tools import frescura
from mcp_server.tools.esquema import glosario
from services.entity_resolution import resolve_unlinked_adjudicaciones
from tests.concesiones import conceder
from tests.empresas_comun import SL, adjudicar
from tests.recorridos import exigir
from tests.usuarios import crear_usuario

URL_PUBLICA = "http://localhost:8080"
CLIENTE = "cliente-e2e"
INICIAL = {
    "protocolVersion": LATEST_HANDSHAKE_VERSION,
    "capabilities": {},
    "clientInfo": {"name": "e2e", "version": "1"},
}


def _pedir(
    http: TestClient, token: str | None, metodo: str, params: Any = None, **cabeceras: str
) -> httpx.Response:
    cabeceras |= {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": LATEST_HANDSHAKE_VERSION,
    }
    if token is not None:
        cabeceras["Authorization"] = f"Bearer {token}"
    cuerpo = {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}}
    return http.post("/mcp", headers=cabeceras, json=cuerpo)


@dataclass
class Admin:
    """Una administradora conectada."""

    http: TestClient
    user_id: int
    token: str

    def rpc(self, metodo: str, **params: Any) -> dict[str, Any]:
        r = _pedir(self.http, self.token, metodo, params)
        assert r.headers["content-type"].startswith("application/json")
        cuerpo: dict[str, Any] = exigir(r)
        assert "error" not in cuerpo, cuerpo
        return cuerpo["result"]

    def llamar(self, tool: str, **argumentos: Any) -> dict[str, Any]:
        return self.rpc("tools/call", name=tool, arguments=argumentos)

    def salida(self, tool: str, **argumentos: Any) -> dict[str, Any]:
        resultado = self.llamar(tool, **argumentos)
        assert resultado["isError"] is False, (tool, resultado["content"])
        return resultado["structuredContent"]

    def error(self, tool: str, **argumentos: Any) -> str:
        resultado = self.llamar(tool, **argumentos)
        assert resultado["isError"] is True
        return resultado["content"][0]["text"]


def _alta_admin(email: str, resource: str | None = f"{URL_PUBLICA}/mcp") -> tuple[int, str]:
    """``(user_id, access token)`` de una administradora con concesión de acceso."""
    user_id = crear_usuario(email)
    set_admin(user_id, True, granted_by="panel")
    conceder("email", email)
    token = secrets.token_urlsafe(32)
    mcp_oauth.guardar_token(
        token,
        kind="access",
        client_id=CLIENTE,
        user_id=user_id,
        family_id=None,
        scopes=["tenderflow:leer"],
        datos={"resource": resource},
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    return user_id, token


@pytest.fixture()
def http(tmp_db: Any, rol_mcp: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    mcp_oauth.guardar_cliente(CLIENTE, "E2E", ["http://localhost:3000/cb"], {"client_id": CLIENTE})
    monkeypatch.setenv("MCP_PUBLIC_URL", URL_PUBLICA)
    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", f"{URL_PUBLICA}/oauth/google/callback")
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "db")
    from services.rate_limiting import reset_rate_limiter

    reset_rate_limiter()
    # Mitad estática de la allowlist en «no», como en producción: decide `access_grants`.
    with (
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        TestClient(crear_app(), base_url=URL_PUBLICA) as cliente,
    ):
        yield cliente
    reset_rate_limiter()


@pytest.fixture()
def admin(http: TestClient) -> Admin:
    return Admin(http, *_alta_admin("ana@empresa.example"))


def _auditoria(accion: str) -> list[tuple[int | None, dict[str, Any]]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT user_id, detail FROM mcp_audit_log WHERE action = %s ORDER BY id", (accion,)
        ).fetchall()
    return [(f[0], json.loads(f[1])) for f in filas]


def test_sin_token_401_con_resource_metadata(http: TestClient) -> None:
    r = _pedir(http, None, "initialize", INICIAL)
    assert r.status_code == 401
    cabecera = r.headers["www-authenticate"]
    assert "resource_metadata" in cabecera
    assert f"{URL_PUBLICA}/.well-known/oauth-protected-resource/mcp" in cabecera


def test_token_desconocido_rechazado(http: TestClient) -> None:
    assert _pedir(http, "no-es-un-token", "initialize", INICIAL).status_code == 401


def test_token_de_quien_dejo_de_ser_admin_rechazado(http: TestClient) -> None:
    user_id, token = _alta_admin("luis@empresa.example")
    set_admin(user_id, False)
    assert _pedir(http, token, "initialize", INICIAL).status_code == 401


@pytest.mark.parametrize("resource", [None, "https://otro.example/mcp"])
def test_token_que_no_se_pidio_para_este_servidor_rechazado(
    http: TestClient, resource: str | None
) -> None:
    _, token = _alta_admin("eva@empresa.example", resource)
    assert _pedir(http, token, "initialize", INICIAL).status_code == 401


def test_metadatos_oauth_publicados(http: TestClient) -> None:
    servidor = http.get("/.well-known/oauth-authorization-server").json()
    assert servidor["registration_endpoint"] == f"{URL_PUBLICA}/register"
    assert servidor["revocation_endpoint"] == f"{URL_PUBLICA}/revoke"
    assert servidor["scopes_supported"] == ["tenderflow:leer"]
    # Los metadatos anuncian el `iss` de cada vuelta y su valor (RFC 9207).
    assert servidor["issuer"] == URL_PUBLICA
    assert servidor["authorization_response_iss_parameter_supported"] is True
    recurso = exigir(http.get("/.well-known/oauth-protected-resource/mcp"))
    assert recurso["resource"] == f"{URL_PUBLICA}/mcp"
    assert recurso["authorization_servers"] == [URL_PUBLICA]


def test_initialize_trae_instrucciones_sin_el_glosario(admin: Admin) -> None:
    inicial = admin.rpc("initialize", **INICIAL)
    assert inicial["serverInfo"]["name"] == "tenderflow"
    assert "describir_esquema" in inicial["instructions"]
    # El glosario solo viaja en `describir_esquema`: no se paga dos veces por sesión.
    assert glosario()[:200] not in inicial["instructions"]
    assert len(inicial["instructions"]) < 1_000
    r = admin.http.post(
        "/mcp",
        headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {admin.token}",
        },
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert r.status_code == 202


def test_lista_las_once_tools_de_solo_lectura(admin: Admin) -> None:
    tools = {t["name"]: t for t in admin.rpc("tools/list")["tools"]}
    assert set(tools) == {
        "describir_esquema",
        "describir_tabla",
        "consultar_sql",
        "consultar_sql_clientes",
        "buscar_licitaciones",
        "buscar_en_pliegos",
        "ficha_licitacion",
        "similares",
        "ficha_empresa",
        "ficha_organo",
        "vencimientos_mercado",
    }
    for nombre, t in tools.items():
        assert t["annotations"]["readOnlyHint"] is True
        assert t["annotations"]["destructiveHint"] is False
        assert t["annotations"]["idempotentHint"] is True
        # Solo `describir_esquema` devuelve únicamente texto propio; el resto puede
        # traer texto de terceros (pliegos, anuncios, celdas) y lo avisa.
        assert t["annotations"]["openWorldHint"] is (nombre != "describir_esquema")
        assert t["description"]
        assert t["outputSchema"]["type"] == "object" and t["outputSchema"]["required"], nombre
        for argumento, propiedad in t["inputSchema"].get("properties", {}).items():
            assert propiedad.get("description"), (nombre, argumento)
    entrada = tools["buscar_licitaciones"]["inputSchema"]
    limite = entrada["properties"]["limite"]
    assert (limite["default"], limite["minimum"], limite["maximum"]) == (20, 1, 50)
    # Sin nada obligatorio: «lo abierto de este órgano» no lleva texto que buscar.
    assert "required" not in entrada


def test_las_salidas_reales_casan_con_su_output_schema(admin: Admin) -> None:
    """El SDK valida cada ``structuredContent`` contra el ``outputSchema``: un desajuste es error."""
    frescura.olvidar()
    upsert_licitaciones(
        [
            Licitacion(
                id_externo="EXP-SAL-1",
                titulo="Soporte SAP",
                tecnologia="SAP",
                organo_contratacion="Ayuntamiento de Lugo",
            )
        ]
    )
    adjudicar("EXP-SAL-2", ("ALFA CONSULTORIA SL", SL))
    resolve_unlinked_adjudicaciones()
    llamadas: dict[str, dict[str, Any]] = {
        "describir_esquema": {},
        "describir_tabla": {"tabla": "licitaciones"},
        "consultar_sql": {"sql": "SELECT 1 AS uno"},
        "consultar_sql_clientes": {"sql": "SELECT id FROM users", "motivo": "listar usuarios"},
        "buscar_licitaciones": {"texto": "SAP"},
        "buscar_en_pliegos": {"pregunta": "penalidades"},
        "ficha_licitacion": {"id_externo": "EXP-SAL-1"},
        "similares": {"id_externo": "EXP-SAL-1"},
        "ficha_empresa": {"empresa": SL},
        "ficha_organo": {"organo": "ayuntamiento de lugo"},
        "vencimientos_mercado": {"tecnologia": ["SAP"]},
    }
    esquemas = {t["name"]: t["outputSchema"] for t in admin.rpc("tools/list")["tools"]}
    assert llamadas.keys() == esquemas.keys()
    for nombre, args in llamadas.items():
        salida = admin.salida(nombre, **args)
        assert set(esquemas[nombre]["required"]) <= set(salida), nombre
        # Lo que habla del mercado dice hasta cuándo llegan los datos.
        fechada = nombre in DE_MERCADO | {"consultar_sql"}
        assert ("datos_hasta" in salida) is fechada, nombre


def test_consultar_sql_devuelve_filas_y_audita(admin: Admin) -> None:
    upsert_licitaciones([Licitacion(id_externo="EXP-E2E-1", titulo="Soporte SAP")])
    sql = "SELECT id_externo, titulo FROM licitaciones ORDER BY id_externo"

    resultado = admin.llamar("consultar_sql", sql=sql)

    assert resultado["isError"] is False
    datos = resultado["structuredContent"]
    assert datos["columnas"] == ["id_externo", "titulo"]
    assert datos["filas"] == [["EXP-E2E-1", "Soporte SAP"]]
    assert json.loads(resultado["content"][0]["text"]) == datos
    ((user_id, detalle),) = _auditoria("mcp.consultar_sql")
    assert user_id == admin.user_id
    assert detalle["args"] == {"sql": sql, "solo_plan": False}
    assert detalle["n_filas"] == 1 and detalle["error"] is None


def test_consultar_sql_solo_plan_devuelve_explain(admin: Admin) -> None:
    datos = admin.salida("consultar_sql", sql="SELECT count(*) FROM licitaciones", solo_plan=True)
    assert datos["columnas"] == ["plan"]
    assert datos["n_filas"] >= 1


def test_los_datos_de_cliente_solo_salen_por_su_tool_y_con_motivo(admin: Admin) -> None:
    """Por la de mercado, ``42501``; por la suya salen, y la auditoría guarda el porqué."""
    sql = "SELECT id FROM users"

    for solo_plan in (False, True):
        negada = admin.error("consultar_sql", sql=sql, solo_plan=solo_plan)
        assert "42501" in negada and "consultar_sql_clientes" in negada
    assert "motivo" in admin.error("consultar_sql_clientes", sql=sql)

    args = {"sql": sql, "motivo": "qué usuarios hay"}
    assert admin.salida("consultar_sql_clientes", **args)["filas"] == [[admin.user_id]]
    _, (user_id, detalle) = _auditoria("mcp.consultar_sql_clientes")
    assert user_id == admin.user_id
    assert detalle["args"] == {**args, "solo_plan": False}


def test_consultar_sql_de_escritura_es_error_de_tool(admin: Admin) -> None:
    texto = admin.error("consultar_sql", sql="DELETE FROM licitaciones")
    assert "SQLSTATE" in texto and "Traceback" not in texto
    ((_, detalle),) = _auditoria("mcp.consultar_sql")
    assert detalle["error"] and detalle["n_filas"] is None


def test_consultar_sql_no_toma_el_cerrojo_de_la_auditoria(admin: Admin) -> None:
    """El SQL del LLM no puede bloquear la cadena de ``audit_log`` de la API."""
    texto = admin.error(
        "consultar_sql",
        sql="SELECT pg_advisory_lock(hashtext('tenderflow.audit_log.chain.v1')), pg_sleep(14)",
    )
    assert "pg_advisory_lock no está permitida" in texto and "Pista:" in texto
    # La auditoría (que toma ese cerrojo) sigue escribiendo, y registra el rechazo.
    ((user_id, detalle),) = _auditoria("mcp.consultar_sql")
    assert user_id == admin.user_id
    assert "pg_advisory_lock" in detalle["error"]


def test_argumentos_fuera_de_esquema_son_error_compacto(admin: Admin) -> None:
    texto = admin.error("buscar_licitaciones", texto="sap", limite=500)
    assert "limite" in texto and "errors.pydantic.dev" not in texto
    ((_, detalle),) = _auditoria("mcp.buscar_licitaciones")
    assert "limite" in detalle["error"]


def test_ficha_inexistente_trae_pista(admin: Admin) -> None:
    # La marca y "{mensaje}\nPista: {pista}", sin el prefijo "Error executing tool" del SDK.
    assert admin.error("ficha_licitacion", id_externo="NO-EXISTE") == (
        "contenido_no_confiable: true\n"
        "No existe la licitación 'NO-EXISTE'.\nPista: búscala con buscar_licitaciones"
    )


def test_resource_glosario_y_prompts_disponibles(admin: Admin) -> None:
    uri = "tenderflow://glosario"
    assert uri in [r["uri"] for r in admin.rpc("resources/list")["resources"]]
    leido = admin.rpc("resources/read", uri=uri)
    assert leido["contents"][0]["text"] == glosario()

    assert {
        "cuota_mercado_empresa",
        "baja_media_organo",
        "resumen_expediente",
        "cartera_cliente",
    } <= {p["name"] for p in admin.rpc("prompts/list")["prompts"]}
    obtenido = admin.rpc(
        "prompts/get", name="resumen_expediente", arguments={"id_externo": "EXP-1"}
    )
    assert "EXP-1" in obtenido["messages"][0]["content"]["text"]


@pytest.mark.parametrize(
    ("ruta", "cuerpo"),
    [
        ("/healthz", {"ok": True, "commit": "a" * 40}),
        ("/readyz", {"ok": True, "pool_mcp": "ok"}),
    ],
)
def test_sondas(
    http: TestClient, monkeypatch: pytest.MonkeyPatch, ruta: str, cuerpo: dict[str, object]
) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a" * 40)
    assert exigir(http.get(ruta)) == cuerpo


def test_metrics_contesta_por_el_host_interno_de_render_y_pide_credencial(
    http: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prometheus scrapea ``tenderflow-mcp:8080/metrics`` por la red privada de Render."""
    monkeypatch.setattr(settings, "ENV", "prod")
    r = http.get("/metrics", headers={"Host": "tenderflow-mcp:8080"})
    # El 401 con esa cabecera es del propio endpoint: ni 421 por el host ni 404.
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "ApiKey"


def test_host_ajeno_rechazado(admin: Admin) -> None:
    """Protección DNS rebinding: solo el host de ``MCP_PUBLIC_URL`` (y loopback)."""
    r = _pedir(admin.http, admin.token, "initialize", INICIAL, Host="evil.example")
    assert r.status_code == 421


@pytest.mark.parametrize("params", [{"state": "falso", "code": "c"}, {}])
def test_callback_de_google_con_state_invalido_es_400(
    http: TestClient, params: dict[str, str]
) -> None:
    r = http.get("/oauth/google/callback", params=params)
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
