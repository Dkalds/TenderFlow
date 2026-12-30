"""Servidor MCP de punta a punta, en proceso: HTTP → OAuth → tool → Postgres → auditoría.

``starlette.testclient.TestClient`` como gestor de contexto (corre el lifespan,
que arranca el gestor de sesiones del SDK) y JSON-RPC a mano: con
``stateless_http=True`` y ``json_response=True`` cada POST es una petición
independiente con respuesta JSON, así que el diálogo es determinista.

El token de acceso se siembra con ``db.mcp_oauth`` (lo que habría emitido el
proveedor tras el login con Google) y el servidor lo valida con el proveedor
real contra Postgres, incluida la re-comprobación de ``is_admin``. ``consultar_sql``
lee con el rol efímero de ``rol_mcp``; las tools de dominio, por ``DATABASE_URL``.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from mcp_types.version import LATEST_HANDSHAKE_VERSION
from starlette.testclient import TestClient

from config import settings
from db import mcp_oauth
from db.connection import connect_read
from db.upsert import Licitacion, upsert_licitaciones
from db.users import create_user, set_admin
from mcp_server.servidor import crear_app
from mcp_server.tools.esquema import glosario
from tests.concesiones import conceder

URL_PUBLICA = "http://localhost:8080"
CLIENTE = "cliente-e2e"
SIETE_TOOLS = {
    "describir_esquema",
    "describir_tabla",
    "consultar_sql",
    "consultar_sql_clientes",
    "buscar_licitaciones",
    "buscar_en_pliegos",
    "ficha_licitacion",
}


@pytest.fixture()
def usuarios(tmp_db: Any, rol_mcp: str) -> Iterator[dict[str, int]]:
    admin = create_user(email="ana@empresa.example", password_hash="x")  # pragma: allowlist secret
    set_admin(admin, True, granted_by="panel")
    ex_admin = create_user(
        email="luis@empresa.example", password_hash="x"
    )  # pragma: allowlist secret
    for email in ("ana@empresa.example", "luis@empresa.example"):
        conceder("email", email)
    mcp_oauth.guardar_cliente(CLIENTE, "E2E", ["http://localhost:3000/cb"], {"client_id": CLIENTE})
    # Mitad estática de la allowlist en «no», como en producción: decide `access_grants`.
    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        yield {"admin": admin, "ex_admin": ex_admin}


def _sembrar_access(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    mcp_oauth.guardar_token(
        token,
        kind="access",
        client_id=CLIENTE,
        user_id=user_id,
        family_id=None,
        scopes=["tenderflow:leer"],
        datos={"resource": f"{URL_PUBLICA}/mcp"},
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    return token


@pytest.fixture()
def token_admin(usuarios: dict[str, int]) -> str:
    return _sembrar_access(usuarios["admin"])


@pytest.fixture()
def token_ex_admin(usuarios: dict[str, int]) -> str:
    """Token emitido cuando era admin; después se le quitó el permiso."""
    token = _sembrar_access(usuarios["ex_admin"])
    set_admin(usuarios["ex_admin"], False)
    return token


@pytest.fixture()
def app_cliente(usuarios: dict[str, int], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("MCP_PUBLIC_URL", URL_PUBLICA)
    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", f"{URL_PUBLICA}/oauth/google/callback")
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "db")
    from services.rate_limiting import reset_rate_limiter

    reset_rate_limiter()
    with TestClient(crear_app(), base_url=URL_PUBLICA) as cliente:
        yield cliente
    reset_rate_limiter()


def _cabeceras(token: str | None) -> dict[str, str]:
    cabeceras = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": LATEST_HANDSHAKE_VERSION,
    }
    if token is not None:
        cabeceras["Authorization"] = f"Bearer {token}"
    return cabeceras


def _initialize() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": LATEST_HANDSHAKE_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "e2e", "version": "1"},
        },
    }


def _rpc(cliente: TestClient, token: str, metodo: str, params: dict[str, Any]) -> dict[str, Any]:
    r = cliente.post(
        "/mcp",
        headers=_cabeceras(token),
        json={"jsonrpc": "2.0", "id": 2, "method": metodo, "params": params},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    cuerpo: dict[str, Any] = r.json()
    assert "error" not in cuerpo, cuerpo
    resultado: dict[str, Any] = cuerpo["result"]
    return resultado


def _handshake(cliente: TestClient, token: str) -> dict[str, Any]:
    r = cliente.post("/mcp", headers=_cabeceras(token), json=_initialize())
    assert r.status_code == 200, r.text
    inicial: dict[str, Any] = r.json()["result"]
    r = cliente.post(
        "/mcp",
        headers=_cabeceras(token),
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert r.status_code == 202
    return inicial


def _tools_list(cliente: TestClient, token: str) -> list[dict[str, Any]]:
    _handshake(cliente, token)
    tools: list[dict[str, Any]] = _rpc(cliente, token, "tools/list", {})["tools"]
    return tools


def _llamar(cliente: TestClient, token: str, nombre: str, args: dict[str, Any]) -> dict[str, Any]:
    _handshake(cliente, token)
    return _rpc(cliente, token, "tools/call", {"name": nombre, "arguments": args})


def _auditoria(accion: str) -> list[tuple[int | None, dict[str, Any]]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT user_id, detail FROM mcp_audit_log WHERE action = %s ORDER BY id", (accion,)
        ).fetchall()
    return [(f[0], json.loads(f[1])) for f in filas]


def test_sin_token_401_con_resource_metadata(app_cliente: TestClient) -> None:
    r = app_cliente.post("/mcp", headers=_cabeceras(None), json=_initialize())
    assert r.status_code == 401
    cabecera = r.headers["www-authenticate"]
    assert "resource_metadata" in cabecera
    assert f"{URL_PUBLICA}/.well-known/oauth-protected-resource/mcp" in cabecera


def test_metadatos_oauth_publicados(app_cliente: TestClient) -> None:
    servidor = app_cliente.get("/.well-known/oauth-authorization-server").json()
    assert servidor["registration_endpoint"] == f"{URL_PUBLICA}/register"
    assert servidor["revocation_endpoint"] == f"{URL_PUBLICA}/revoke"
    assert servidor["scopes_supported"] == ["tenderflow:leer"]
    recurso = app_cliente.get("/.well-known/oauth-protected-resource/mcp")
    assert recurso.status_code == 200
    assert recurso.json()["resource"] == f"{URL_PUBLICA}/mcp"
    assert recurso.json()["authorization_servers"] == [URL_PUBLICA]


def test_initialize_trae_instrucciones_sin_el_glosario(
    app_cliente: TestClient, token_admin: str
) -> None:
    inicial = _handshake(app_cliente, token_admin)
    assert inicial["serverInfo"]["name"] == "tenderflow"
    assert "describir_esquema" in inicial["instructions"]
    # El glosario solo viaja en `describir_esquema`: no se paga dos veces por sesión.
    assert glosario()[:200] not in inicial["instructions"]
    assert len(inicial["instructions"]) < 1_000


def test_lista_las_siete_tools_de_solo_lectura(app_cliente: TestClient, token_admin: str) -> None:
    tools = _tools_list(app_cliente, token_admin)
    assert {t["name"] for t in tools} == SIETE_TOOLS
    for t in tools:
        assert t["annotations"]["readOnlyHint"] is True
        assert t["annotations"]["destructiveHint"] is False
        assert t["annotations"]["idempotentHint"] is True
        # Solo `describir_esquema` devuelve únicamente texto propio; el resto puede
        # traer texto de terceros (pliegos, anuncios, celdas) y lo avisa.
        assert t["annotations"]["openWorldHint"] is (t["name"] != "describir_esquema")
        assert t["description"]
        for nombre, propiedad in t["inputSchema"].get("properties", {}).items():
            assert propiedad.get("description"), (t["name"], nombre)
    buscar = next(t for t in tools if t["name"] == "buscar_licitaciones")
    limite = buscar["inputSchema"]["properties"]["limite"]
    assert (limite["default"], limite["minimum"], limite["maximum"]) == (20, 1, 50)
    assert buscar["inputSchema"]["required"] == ["texto"]


def test_las_salidas_reales_casan_con_su_output_schema(
    app_cliente: TestClient, token_admin: str
) -> None:
    """El SDK valida cada ``structuredContent`` contra el ``outputSchema``: un desajuste es error."""
    upsert_licitaciones(
        [Licitacion(id_externo="EXP-SAL-1", titulo="Soporte SAP", tecnologia="SAP")]
    )
    llamadas: dict[str, dict[str, Any]] = {
        "describir_esquema": {},
        "describir_tabla": {"tabla": "licitaciones"},
        "consultar_sql": {"sql": "SELECT 1 AS uno"},
        "consultar_sql_clientes": {"sql": "SELECT id FROM users", "motivo": "listar usuarios"},
        "buscar_licitaciones": {"texto": "SAP"},
        "buscar_en_pliegos": {"pregunta": "penalidades"},
        "ficha_licitacion": {"id_externo": "EXP-SAL-1"},
    }
    esquemas = {t["name"]: t["outputSchema"] for t in _tools_list(app_cliente, token_admin)}
    assert llamadas.keys() == esquemas.keys()
    for nombre, args in llamadas.items():
        assert esquemas[nombre]["type"] == "object" and esquemas[nombre]["required"], nombre
        resultado = _llamar(app_cliente, token_admin, nombre, args)
        assert resultado["isError"] is False, (nombre, resultado["content"])
        assert set(esquemas[nombre]["required"]) <= set(resultado["structuredContent"]), nombre


def test_consultar_sql_devuelve_filas_y_audita(
    app_cliente: TestClient, token_admin: str, usuarios: dict[str, int]
) -> None:
    upsert_licitaciones([Licitacion(id_externo="EXP-E2E-1", titulo="Soporte SAP")])
    sql = "SELECT id_externo, titulo FROM licitaciones ORDER BY id_externo"

    resultado = _llamar(app_cliente, token_admin, "consultar_sql", {"sql": sql})

    assert resultado["isError"] is False
    datos = resultado["structuredContent"]
    assert datos["columnas"] == ["id_externo", "titulo"]
    assert datos["filas"] == [["EXP-E2E-1", "Soporte SAP"]]
    assert json.loads(resultado["content"][0]["text"]) == datos
    ((user_id, detalle),) = _auditoria("mcp.consultar_sql")
    assert user_id == usuarios["admin"]
    assert detalle["args"] == {"sql": sql, "solo_plan": False}
    assert detalle["n_filas"] == 1 and detalle["error"] is None


def test_los_datos_de_cliente_solo_salen_por_su_tool_y_con_motivo(
    app_cliente: TestClient, token_admin: str, usuarios: dict[str, int]
) -> None:
    """Por la de mercado, ``42501``; por la suya salen, y la auditoría guarda el porqué."""
    sql = "SELECT count(*) AS n FROM users"

    negada = _llamar(app_cliente, token_admin, "consultar_sql", {"sql": sql})
    assert negada["isError"] is True
    assert "42501" in negada["content"][0]["text"]
    assert "consultar_sql_clientes" in negada["content"][0]["text"]

    sin_motivo = _llamar(app_cliente, token_admin, "consultar_sql_clientes", {"sql": sql})
    assert sin_motivo["isError"] is True and "motivo" in sin_motivo["content"][0]["text"]

    args = {"sql": sql, "motivo": "cuántos usuarios hay"}
    dada = _llamar(app_cliente, token_admin, "consultar_sql_clientes", args)
    assert dada["structuredContent"]["filas"] == [[len(usuarios)]]
    _, (user_id, detalle) = _auditoria("mcp.consultar_sql_clientes")
    assert user_id == usuarios["admin"]
    assert detalle["args"] == {**args, "solo_plan": False}


def test_consultar_sql_de_escritura_es_error_de_tool(
    app_cliente: TestClient, token_admin: str
) -> None:
    resultado = _llamar(
        app_cliente, token_admin, "consultar_sql", {"sql": "DELETE FROM licitaciones"}
    )
    assert resultado["isError"] is True
    texto = resultado["content"][0]["text"]
    assert "SQLSTATE" in texto and "Traceback" not in texto
    ((_, detalle),) = _auditoria("mcp.consultar_sql")
    assert detalle["error"] and detalle["n_filas"] is None


def test_consultar_sql_no_toma_el_cerrojo_de_la_auditoria(
    app_cliente: TestClient, token_admin: str, usuarios: dict[str, int]
) -> None:
    """R17: el SQL del LLM no puede bloquear la cadena de ``audit_log`` de la API."""
    sql = "SELECT pg_advisory_lock(hashtext('tenderflow.audit_log.chain.v1')), pg_sleep(14)"
    resultado = _llamar(app_cliente, token_admin, "consultar_sql", {"sql": sql})
    assert resultado["isError"] is True
    texto = resultado["content"][0]["text"]
    assert "pg_advisory_lock no está permitida" in texto and "Pista:" in texto
    # La auditoría (que toma ese cerrojo) sigue escribiendo, y registra el rechazo.
    ((user_id, detalle),) = _auditoria("mcp.consultar_sql")
    assert user_id == usuarios["admin"]
    assert "pg_advisory_lock" in detalle["error"]


def test_argumentos_fuera_de_esquema_son_error_compacto(
    app_cliente: TestClient, token_admin: str
) -> None:
    resultado = _llamar(
        app_cliente, token_admin, "buscar_licitaciones", {"texto": "sap", "limite": 500}
    )
    assert resultado["isError"] is True
    texto = resultado["content"][0]["text"]
    assert "limite" in texto and "errors.pydantic.dev" not in texto
    ((_, detalle),) = _auditoria("mcp.buscar_licitaciones")
    assert "limite" in detalle["error"]


def test_ficha_inexistente_trae_pista(app_cliente: TestClient, token_admin: str) -> None:
    resultado = _llamar(app_cliente, token_admin, "ficha_licitacion", {"id_externo": "NO-EXISTE"})
    assert resultado["isError"] is True
    # Exactamente "{mensaje}\nPista: {pista}", sin el prefijo "Error executing tool" del SDK.
    assert resultado["content"][0]["text"] == (
        "No existe la licitación 'NO-EXISTE'.\nPista: búscala con buscar_licitaciones"
    )


def test_token_de_no_admin_rechazado(app_cliente: TestClient, token_ex_admin: str) -> None:
    r = app_cliente.post("/mcp", headers=_cabeceras(token_ex_admin), json=_initialize())
    assert r.status_code == 401


def test_token_desconocido_rechazado(app_cliente: TestClient) -> None:
    r = app_cliente.post("/mcp", headers=_cabeceras("no-es-un-token"), json=_initialize())
    assert r.status_code == 401


def test_healthz_dice_que_commit_sirve(
    app_cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a" * 40)
    assert app_cliente.get("/healthz").json() == {"ok": True, "commit": "a" * 40}


def test_readyz_comprueba_el_pool_mcp(app_cliente: TestClient) -> None:
    r = app_cliente.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "pool_mcp": "ok"}


def test_resource_glosario_y_prompts_disponibles(app_cliente: TestClient, token_admin: str) -> None:
    _handshake(app_cliente, token_admin)
    recursos = _rpc(app_cliente, token_admin, "resources/list", {})["resources"]
    assert any(r["uri"] == "tenderflow://glosario" for r in recursos)
    leido = _rpc(app_cliente, token_admin, "resources/read", {"uri": "tenderflow://glosario"})
    assert leido["contents"][0]["text"] == glosario()

    prompts = _rpc(app_cliente, token_admin, "prompts/list", {})["prompts"]
    nombres = {p["name"] for p in prompts}
    assert {
        "cuota_mercado_empresa",
        "baja_media_organo",
        "resumen_expediente",
        "cartera_cliente",
    } <= nombres
    obtenido = _rpc(
        app_cliente,
        token_admin,
        "prompts/get",
        {"name": "resumen_expediente", "arguments": {"id_externo": "EXP-1"}},
    )
    assert "EXP-1" in obtenido["messages"][0]["content"]["text"]


def test_callback_de_google_con_state_invalido_es_400(app_cliente: TestClient) -> None:
    r = app_cliente.get("/oauth/google/callback", params={"state": "falso", "code": "c"})
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
    r = app_cliente.get("/oauth/google/callback")
    assert r.status_code == 400


def test_host_ajeno_rechazado(app_cliente: TestClient, token_admin: str) -> None:
    """Protección DNS rebinding: solo el host de ``MCP_PUBLIC_URL`` (y loopback)."""
    cabeceras = {**_cabeceras(token_admin), "Host": "evil.example"}
    r = app_cliente.post("/mcp", headers=cabeceras, json=_initialize())
    assert r.status_code == 421


def test_consultar_sql_solo_plan_devuelve_explain(
    app_cliente: TestClient, token_admin: str
) -> None:
    resultado = _llamar(
        app_cliente,
        token_admin,
        "consultar_sql",
        {"sql": "SELECT count(*) FROM licitaciones", "solo_plan": True},
    )
    assert resultado["isError"] is False
    datos = resultado["structuredContent"]
    assert datos["columnas"] == ["plan"]
    assert datos["n_filas"] >= 1


def test_metrics_contesta_por_el_host_interno_de_render_y_pide_credencial(
    app_cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prometheus scrapea ``tenderflow-mcp:8080/metrics`` por la red privada de Render."""
    monkeypatch.setattr(settings, "ENV", "prod")
    r = app_cliente.get("/metrics", headers={"Host": "tenderflow-mcp:8080"})
    # El 401 con esa cabecera es del propio endpoint: ni 421 por el host ni 404.
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "ApiKey"
