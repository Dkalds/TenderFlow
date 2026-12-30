"""Envoltura de las tools del MCP (``mcp_server/envoltura.py``) y arranque, sin Postgres.

Qué se fija
-----------
- Cada llamada se audita **siempre** (también si falla o la corta el límite)
  con ``action = "mcp.<tool>"``, el SQL completo, ``n_filas``, la duración y el
  error, bajo la clave ``user:<id>`` de ``auditar_oauth``.
- Rate limit por usuario: ``mcp:min:<id>`` (60/60 s) y ``mcp:dia:<id>``
  (1 000/86 400 s); superarlo es un error de tool con el tiempo de espera.
- Los errores llegan al LLM como ``ToolError`` legibles: ``ErrorHerramienta`` y
  ``ErrorConsulta`` con su pista, ``ValidationError`` como lista compacta de
  campos, y cualquier otra cosa como un mensaje genérico sin traza.
- La firma de la tool original se conserva (el SDK construye el esquema de
  entrada con ella) y la salida va en ``structuredContent`` y como JSON compacto.
- ``validar_configuracion`` enumera lo que falta; ``__main__`` aborta en prod.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Iterator
from typing import Any

import pytest
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from db.consulta_libre import ErrorConsulta, ResultadoConsulta
from mcp_server import envoltura
from mcp_server.auth import proveedor
from mcp_server.tools import ErrorHerramienta, consulta
from mcp_server.tools.dominio import buscar_licitaciones

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


class LimiterFalso:
    def __init__(self, deniega: set[str] | None = None) -> None:
        self.deniega = deniega or set()
        self.llamadas: list[tuple[str, int, float]] = []

    def check(self, key: str, *, max_calls: int = 120, window_seconds: float = 60.0) -> bool:
        self.llamadas.append((key, max_calls, window_seconds))
        return key.split(":")[1] not in self.deniega


@pytest.fixture(autouse=True)
def _sin_denegaciones_previas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cada test empieza sin marcas de «denegación ya auditada» de otro test."""
    monkeypatch.setattr(envoltura, "_denegaciones_auditadas", {})


@pytest.fixture()
def limiter(monkeypatch: pytest.MonkeyPatch) -> LimiterFalso:
    falso = LimiterFalso()
    monkeypatch.setattr(envoltura, "get_rate_limiter", lambda: falso)
    return falso


@pytest.fixture()
def auditoria(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    """``registrar_mcp`` parcheado donde lo llama ``auditar_oauth`` (la única llamada)."""
    llamadas: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(
        proveedor, "registrar_mcp", lambda *a, **k: llamadas.append(((a[0], "mcp", *a[1:]), k))
    )
    return llamadas


@pytest.fixture()
def auditoria_caida(monkeypatch: pytest.MonkeyPatch) -> None:
    def _cae(*_: Any, **__: Any) -> None:
        raise RuntimeError("canceling statement due to lock timeout")

    monkeypatch.setattr(proveedor, "registrar_mcp", _cae)


@pytest.fixture()
def token(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    acceso = AccessToken(
        token="t", client_id="c", scopes=["tenderflow:leer"], expires_at=None, subject="7"
    )
    monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)
    yield


@pytest.fixture()
def servidor(monkeypatch: pytest.MonkeyPatch) -> Any:
    """El servidor real con un proveedor que no se usa: se llama a ``call_tool`` sin HTTP."""
    from mcp_server.auth.proveedor import ProveedorTenderFlow
    from mcp_server.servidor import crear_servidor

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    falso = ProveedorTenderFlow(almacen=None, google=None)  # type: ignore[arg-type]  # no se usan
    return crear_servidor(falso)


def _detalle(auditoria: list[tuple[tuple[Any, ...], dict[str, Any]]]) -> dict[str, Any]:
    (args, kwargs), *_ = auditoria
    assert args[0] == "user:7" and args[1] == "mcp" and kwargs == {"user_id": 7}
    detalle: dict[str, Any] = json.loads(args[3])
    return detalle


def _texto(resultado: CallToolResult) -> str:
    (bloque,) = resultado.content
    assert isinstance(bloque, TextContent)
    return bloque.text


@pytest.mark.usefixtures("token")
async def test_audita_exito_con_sql_y_filas(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, auditoria: list[Any], servidor: Any
) -> None:
    resultado_db = ResultadoConsulta(
        columnas=["uno"], filas=[[1], [2]], n_filas=2, truncado=False, duracion_ms=3
    )
    monkeypatch.setattr(consulta, "ejecutar_select", lambda sql, *, clientes: resultado_db)

    resultado = await servidor.call_tool("consultar_sql", {"sql": "SELECT 1 AS uno -- ñ"})

    # Las filas pueden traer texto de terceros: la salida lo marca, y va la primera.
    esperado = {envoltura.MARCA_NO_CONFIABLE: True, **resultado_db.como_dict()}
    assert resultado.structured_content == esperado
    # JSON compacto (sin sangría) y legible (sin escapar acentos).
    assert _texto(resultado) == json.dumps(esperado, ensure_ascii=False, separators=(",", ":"))
    assert next(iter(resultado.structured_content or {})) == envoltura.MARCA_NO_CONFIABLE
    (args, _), *resto = auditoria
    assert not resto and args[2] == "mcp.consultar_sql"
    detalle = _detalle(auditoria)
    assert detalle["args"] == {"sql": "SELECT 1 AS uno -- ñ", "solo_plan": False}
    assert detalle["n_filas"] == 2 and detalle["error"] is None
    assert isinstance(detalle["duracion_ms"], int)
    assert limiter.llamadas == [("mcp:min:7", 60, 60), ("mcp:dia:7", 1000, 86400)]


@pytest.mark.usefixtures("token", "limiter")
async def test_audita_tambien_el_error(
    monkeypatch: pytest.MonkeyPatch, auditoria: list[Any], servidor: Any
) -> None:
    def falla(sql: str, *, clientes: bool) -> ResultadoConsulta:
        raise ErrorConsulta("42P01", "no existe la relación «nada»", "usa describir_esquema")

    monkeypatch.setattr(consulta, "ejecutar_select", falla)

    with pytest.raises(ToolError) as exc:
        await servidor.call_tool("consultar_sql", {"sql": "SELECT * FROM nada"})

    # Exactamente "{mensaje}\nPista: {pista}": sin el prefijo "Error executing tool …" del SDK.
    assert str(exc.value) == (
        "no existe la relación «nada» (SQLSTATE 42P01)\nPista: usa describir_esquema"
    )
    detalle = _detalle(auditoria)
    assert detalle["args"] == {"sql": "SELECT * FROM nada", "solo_plan": False}
    assert detalle["n_filas"] is None
    assert "no existe la relación" in detalle["error"]


@pytest.mark.usefixtures("token")
async def test_rate_limit_por_minuto(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, auditoria: list[Any], servidor: Any
) -> None:
    limiter.deniega = {"min"}
    llamadas: list[str] = []
    monkeypatch.setattr(consulta, "ejecutar_select", llamadas.append)

    with pytest.raises(ToolError) as exc:
        await servidor.call_tool("consultar_sql", {"sql": "SELECT 1"})
    assert str(exc.value) == "Límite de uso alcanzado\nPista: espera 60 s"
    assert llamadas == []
    (args, _), *resto = auditoria
    assert not resto and args[2] == "mcp.consultar_sql"
    assert "Límite de uso" in _detalle(auditoria)["error"]


@pytest.mark.usefixtures("token")
async def test_rate_limit_por_dia(limiter: LimiterFalso, servidor: Any) -> None:
    limiter.deniega = {"dia"}
    with pytest.raises(ToolError) as exc:
        await servidor.call_tool("describir_esquema", {})
    assert str(exc.value) == "Límite de uso alcanzado\nPista: inténtalo mañana"


@pytest.mark.usefixtures("token")
async def test_sql_enorme_rechazado_se_audita_recortado_y_cuenta(
    limiter: LimiterFalso, auditoria: list[Any], servidor: Any
) -> None:
    """Lo que el esquema rechaza también cuenta para el límite y no llena ``audit_log``."""
    with pytest.raises(ToolError) as exc:
        await servidor.call_tool("consultar_sql", {"sql": "S" * 30_000})
    assert str(exc.value).startswith("Argumentos no válidos: sql:")
    assert limiter.llamadas == [("mcp:min:7", 60, 60), ("mcp:dia:7", 1000, 86400)]
    (args, _), *resto = auditoria
    assert not resto and args[2] == "mcp.consultar_sql"
    assert len(args[3]) <= envoltura.MAX_CHARS_DETALLE
    sql = _detalle(auditoria)["args"]["sql"]
    assert sql == "S" * 20_000 + "…[+10000]"


@pytest.mark.usefixtures("token")
async def test_tool_desconocida_se_audita_y_cuenta(
    limiter: LimiterFalso, auditoria: list[Any], servidor: Any
) -> None:
    with pytest.raises(ToolError) as exc:
        await servidor.call_tool("borrar_todo", {"x": 1})
    assert "No existe la herramienta 'borrar_todo'" in str(exc.value)
    assert "consultar_sql" in str(exc.value)
    assert [k for k, *_ in limiter.llamadas] == ["mcp:min:7", "mcp:dia:7"]
    (args, _), *_ = auditoria
    # El nombre lo elige el cliente: no se usa como `action`.
    assert args[2] == "mcp.tool_desconocida"
    assert _detalle(auditoria)["args"] == {"tool": "borrar_todo", "argumentos": {"x": 1}}


@pytest.mark.usefixtures("token")
async def test_el_detail_entero_tiene_tope(auditoria: list[Any]) -> None:
    await envoltura.auditar_rechazo(
        "buscar_licitaciones", {"a": "a" * 20_000, "b": ['"' * 20_000]}, "e"
    )
    (args, _), *_ = auditoria
    assert len(args[3]) <= envoltura.MAX_CHARS_DETALLE
    recortados = _detalle(auditoria)["args"]
    assert isinstance(recortados, str) and recortados.endswith("]")
    assert "…[+" in recortados


@pytest.mark.usefixtures("token", "limiter")
async def test_la_auditoria_sobrevive_a_la_cancelacion(auditoria: list[Any]) -> None:
    import time as reloj

    import anyio

    def lenta() -> dict[str, Any]:
        reloj.sleep(0.3)
        return {"n_filas": 0}

    tool = envoltura.herramienta("describir_esquema", lenta)
    with anyio.move_on_after(0.05):
        await tool()
    # El cliente cortó a mitad: lo ejecutado queda auditado igual.
    (args, _), *_ = auditoria
    assert args[2] == "mcp.describir_esquema"


@pytest.mark.usefixtures("token", "limiter")
async def test_excepcion_inesperada_no_filtra_traza(
    auditoria: list[Any], caplog: pytest.LogCaptureFixture
) -> None:
    def rota() -> dict[str, Any]:
        raise RuntimeError("secreto interno: postgres://u:p@h/db")

    tool = envoltura.herramienta("describir_esquema", rota)
    with pytest.raises(ToolError) as exc:
        await tool()

    mensaje = str(exc.value)
    assert mensaje == "Error interno; revisa los logs del servidor"
    assert "Traceback" not in mensaje and "secreto" not in mensaje
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    assert _detalle(auditoria)["error"] == "interno: RuntimeError"


@pytest.mark.usefixtures("token", "limiter")
async def test_salida_fuera_de_esquema_se_audita_como_error(auditoria: list[Any]) -> None:
    """El SDK la rechazaría después; aquí se comprueba antes para que la auditoría no diga «bien»."""
    tool = envoltura.herramienta(
        "consultar_sql", lambda sql: {"columnas": "no es lista"}, consulta.SalidaConsulta
    )
    with pytest.raises(ToolError) as exc:
        await tool(sql="SELECT 1")
    assert str(exc.value) == envoltura.ERROR_INTERNO
    assert _detalle(auditoria)["error"] == "interno: SalidaFueraDeEsquema"


@pytest.mark.usefixtures("token", "limiter", "auditoria")
async def test_texto_de_terceros_marca_la_salida_y_solo_si_se_pide() -> None:
    propia = envoltura.herramienta("describir_esquema", lambda: {"dominios": []})
    ajena = envoltura.herramienta(
        "buscar_en_pliegos", lambda: {"fragmentos": []}, texto_de_terceros=True
    )
    assert (await propia()).structured_content == {"dominios": []}
    resultado = await ajena()
    assert resultado.structured_content == {envoltura.MARCA_NO_CONFIABLE: True, "fragmentos": []}
    assert json.loads(_texto(resultado)) == resultado.structured_content


async def test_solo_describir_esquema_es_de_mundo_cerrado(servidor: Any) -> None:
    """``open_world_hint`` = la respuesta puede traer texto de terceros (ADR-036)."""
    tools = {t.name: t for t in await servidor.list_tools()}
    assert set(tools) == {
        "describir_esquema",
        "describir_tabla",
        "consultar_sql",
        "consultar_sql_clientes",
        "buscar_licitaciones",
        "buscar_en_pliegos",
        "ficha_licitacion",
    }
    for nombre, tool in tools.items():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True, nombre
        assert tool.annotations.open_world_hint is (nombre != "describir_esquema"), nombre
        propiedades = (tool.output_schema or {}).get("properties", {})
        assert (envoltura.MARCA_NO_CONFIABLE in propiedades) is (nombre != "describir_esquema")
        # Nunca obligatoria: el contrato de los clientes que ya existen no cambia.
        assert envoltura.MARCA_NO_CONFIABLE not in (tool.output_schema or {}).get("required", [])


@pytest.mark.usefixtures("token", "limiter", "auditoria")
async def test_las_tools_leen_con_el_techo_de_15_s() -> None:
    from db import connection

    tool = envoltura.herramienta(
        "describir_esquema", lambda: {"techo": connection._techo_sentencia.get()}
    )
    resultado = await tool()
    assert resultado.structured_content == {"techo": envoltura.TECHO_SENTENCIA_MS}
    assert connection._techo_sentencia.get() is None


@pytest.mark.usefixtures("token", "limiter")
async def test_lectura_cortada_por_el_techo_trae_pista(auditoria: list[Any]) -> None:
    from psycopg.errors import QueryCanceled

    def lenta() -> dict[str, Any]:
        raise QueryCanceled("canceling statement due to statement timeout")

    tool = envoltura.herramienta("ficha_licitacion", lenta)
    with pytest.raises(ToolError) as exc:
        await tool()
    assert str(exc.value) == envoltura.ERROR_TIEMPO
    assert "Pista:" in envoltura.ERROR_TIEMPO
    assert _detalle(auditoria)["error"] == envoltura.ERROR_TIEMPO


@pytest.mark.usefixtures("token", "limiter", "auditoria")
async def test_error_herramienta_con_pista() -> None:
    def no_existe(id_externo: str) -> dict[str, Any]:
        raise ErrorHerramienta("No existe la licitación 'x'.", "búscala con buscar_licitaciones")

    tool = envoltura.herramienta("ficha_licitacion", no_existe)
    with pytest.raises(ToolError) as exc:
        await tool(id_externo="x")
    assert str(exc.value) == "No existe la licitación 'x'.\nPista: búscala con buscar_licitaciones"


@pytest.mark.usefixtures("token", "limiter")
async def test_validation_error_lista_compacta_de_campos(auditoria: list[Any]) -> None:
    tool = envoltura.herramienta("buscar_licitaciones", buscar_licitaciones)
    with pytest.raises(ToolError) as exc:
        await tool(texto="x", desde="15/10/2026", limite=20)
    mensaje = str(exc.value)
    assert mensaje.startswith("Argumentos no válidos:")
    assert "desde: la fecha debe tener el formato YYYY-MM-DD" in mensaje
    assert "errors.pydantic.dev" not in mensaje and "input_value" not in mensaje
    assert "desde" in _detalle(auditoria)["error"]


@pytest.mark.usefixtures("limiter")
async def test_sin_token_es_error_de_tool(
    monkeypatch: pytest.MonkeyPatch, auditoria: list[Any]
) -> None:
    monkeypatch.setattr(envoltura, "get_access_token", lambda: None)
    llamadas: list[int] = []
    tool = envoltura.herramienta("describir_esquema", lambda: llamadas.append(1) or {})
    with pytest.raises(ToolError, match="autentic"):
        await tool()
    assert llamadas == []
    (args, kwargs), *_ = auditoria
    assert args[0] == "anon" and kwargs == {"user_id": None}


@pytest.mark.usefixtures("token", "limiter", "auditoria_caida")
async def test_sin_rastro_la_administracion_no_entrega_la_respuesta() -> None:
    def tool() -> dict[str, Any]:
        return {"filas": [["dato de un cliente"]]}

    with pytest.raises(ToolError) as exc:
        await envoltura.herramienta("consultar_sql", tool)()
    assert "auditoría" in str(exc.value)
    assert "dato de un cliente" not in str(exc.value)


@pytest.mark.usefixtures("token", "limiter", "auditoria_caida")
async def test_sin_rastro_tampoco_se_entrega_el_error_de_la_tool() -> None:
    """El error de un ``email::int`` trae el correo dentro."""

    def tool() -> dict[str, Any]:
        raise ErrorHerramienta('invalid input syntax for type integer: "a@cliente.es"', "revisa")

    with pytest.raises(ToolError) as exc:
        await envoltura.herramienta("consultar_sql_clientes", tool)()
    assert "auditoría" in str(exc.value) and "cliente.es" not in str(exc.value)


def test_conserva_firma_y_documentacion() -> None:
    tool = envoltura.herramienta("buscar_licitaciones", buscar_licitaciones)
    firma = inspect.signature(tool, eval_str=True)
    original = inspect.signature(buscar_licitaciones, eval_str=True)
    assert list(firma.parameters) == list(original.parameters)
    assert firma.parameters["limite"].default == 20
    assert firma.return_annotation is CallToolResult
    assert tool.__doc__ == buscar_licitaciones.__doc__
    assert inspect.iscoroutinefunction(tool)


def test_la_salida_declarada_se_publica_como_output_schema() -> None:
    from mcp.server.mcpserver.utilities.func_metadata import func_metadata

    con = envoltura.herramienta("consultar_sql", consulta.consultar_sql, consulta.SalidaConsulta)
    esquema = func_metadata(con).output_schema
    assert esquema is not None
    assert esquema["required"] == ["columnas", "filas", "n_filas", "truncado", "duracion_ms"]
    sin = envoltura.herramienta("consultar_sql", consulta.consultar_sql)
    assert func_metadata(sin).output_schema is None


@pytest.mark.usefixtures("token", "limiter")
async def test_n_filas_de_las_tools_de_dominio(auditoria: list[Any]) -> None:
    tool = envoltura.herramienta("buscar_en_pliegos", lambda: {"fragmentos": [{}, {}, {}]})
    await tool()
    tool = envoltura.herramienta("buscar_licitaciones", lambda: {"total": 9, "resultados": [{}]})
    await tool()
    tool = envoltura.herramienta("ficha_licitacion", lambda: {"licitacion": {}})
    await tool()
    n_filas = [json.loads(args[3])["n_filas"] for args, _ in auditoria]
    assert n_filas == [3, 1, None]


# ---------------------------------------------------------------------------
# Configuración y arranque
# ---------------------------------------------------------------------------

_VARIABLES = (
    "MCP_DATABASE_URL",
    "MCP_PUBLIC_URL",
    "MCP_GOOGLE_REDIRECT_URI",
    "DATABASE_URL",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "SIGNING_KEY",
)


def _vaciar_configuracion(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    from config import settings

    for var in ("MCP_DATABASE_URL", "MCP_PUBLIC_URL", "MCP_GOOGLE_REDIRECT_URI"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(settings, "DATABASE_URL", SecretStr(""))
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", SecretStr(""))
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr(""))


def test_falta_config_en_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    from config import settings
    from mcp_server.servidor import validar_configuracion

    _vaciar_configuracion(monkeypatch)
    assert validar_configuracion() == list(_VARIABLES)

    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "id")
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))
    assert validar_configuracion() == [
        "MCP_DATABASE_URL",
        "MCP_GOOGLE_REDIRECT_URI",
        "DATABASE_URL",
        "GOOGLE_CLIENT_SECRET",
    ]


def test_config_redirect_de_google_y_https_en_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    from config import settings
    from mcp_server.servidor import validar_configuracion

    _vaciar_configuracion(monkeypatch)
    monkeypatch.setenv("MCP_DATABASE_URL", "postgresql://mcp@h/db?sslmode=verify-full")
    monkeypatch.setattr(settings, "DATABASE_URL", SecretStr("postgresql://app@h/db"))
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "id")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", SecretStr("s"))
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example.com/")
    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", "https://mcp.example.com/oauth/google/callback")
    monkeypatch.setattr(settings, "ENV", "prod")
    # Sin la clave de la cadena de auditoría, el MCP respondería sin dejar rastro.
    assert validar_configuracion() == ["AUDIT_HMAC_KEY"]
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("a" * 40))
    assert validar_configuracion() == []
    # Misma longitud mínima que la API exige a las dos claves (LONGITUD_MINIMA_CLAVE).
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("a" * 31))
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 31))
    assert validar_configuracion() == [
        "SIGNING_KEY (mínimo 32 caracteres)",
        "AUDIT_HMAC_KEY (mínimo 32 caracteres)",
    ]
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("a" * 40))
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))

    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", "https://otro.example.com/callback")
    assert validar_configuracion() == [
        "MCP_GOOGLE_REDIRECT_URI (debe ser https://mcp.example.com/oauth/google/callback)"
    ]

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://mcp.example.com")
    monkeypatch.setenv("MCP_GOOGLE_REDIRECT_URI", "http://mcp.example.com/oauth/google/callback")
    assert validar_configuracion() == ["MCP_PUBLIC_URL (debe ser https:// en prod)"]
    # En desarrollo el http (localhost) es lo normal.
    monkeypatch.setattr(settings, "ENV", "dev")
    assert validar_configuracion() == []


@pytest.mark.parametrize(
    ("entorno", "dsn", "problema"),
    [
        # Sin sslmode, libpq usa `prefer`: puede conectar sin TLS (bd-rls-roles-migraciones-10).
        ("prod", "postgresql://mcp@h.example/db", True),
        ("staging", "postgresql://mcp@h.example/db?sslmode=prefer", True),
        ("prod", "postgresql://mcp@h.example/db?sslmode=disable", True),
        # `require` cifra (como para DATABASE_URL); `verify-full` es lo que pide el runbook.
        ("prod", "postgresql://mcp@h.example/db?sslmode=require", False),
        ("prod", "postgresql://mcp@h.example/db?sslmode=verify-full", False),
        # Un host remoto lo exige sea cual sea ENV; el local en dev, no.
        ("dev", "postgresql://mcp@h.example/db", True),
        ("dev", "postgresql://mcp@localhost/db", False),
        ("prod", "", False),  # el vacío lo señala `validar_configuracion`, no esta función
    ],
)
def test_mcp_database_url_exige_tls(
    monkeypatch: pytest.MonkeyPatch, entorno: str, dsn: str, problema: bool
) -> None:
    from config import settings
    from config.settings import mcp_database_ssl_problema

    monkeypatch.setattr(settings, "ENV", entorno)
    monkeypatch.setenv("MCP_DATABASE_URL", dsn)
    assert (mcp_database_ssl_problema() is not None) is problema


def test_validar_configuracion_nombra_el_dsn_del_mcp_sin_tls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp_server.servidor import validar_configuracion

    _vaciar_configuracion(monkeypatch)
    monkeypatch.setenv("MCP_DATABASE_URL", "postgresql://mcp@h.example/db")
    assert any(p.startswith("MCP_DATABASE_URL (sslmode") for p in validar_configuracion())


def test_main_aborta_en_prod_si_falta_config(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    from config import settings
    from mcp_server import __main__ as principal

    _vaciar_configuracion(monkeypatch)
    monkeypatch.setattr(settings, "ENV", "prod")
    arrancado: list[object] = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: arrancado.append(a))
    with pytest.raises(SystemExit) as exc:
        principal.main()
    assert "MCP_PUBLIC_URL" in str(exc.value) and "SIGNING_KEY" in str(exc.value)
    assert arrancado == []


@pytest.mark.parametrize(
    ("entorno", "clientes", "rol", "arranca"),
    [
        ("prod", "true", "postgres", False),
        ("prod", "true", None, True),
        ("prod", "", "postgres", True),
        ("dev", "true", "postgres", True),
    ],
)
def test_main_no_abre_a_clientes_en_prod_con_un_rol_que_se_salta_la_rls(
    monkeypatch: pytest.MonkeyPatch, entorno: str, clientes: str, rol: str | None, arranca: bool
) -> None:
    from config import settings
    from mcp_server import __main__ as principal

    monkeypatch.setattr(settings, "ENV", entorno)
    monkeypatch.setenv("MCP_CLIENTES_ENABLED", clientes)
    monkeypatch.setattr(principal, "validar_configuracion", list)
    monkeypatch.setattr(principal, "crear_app", object)
    monkeypatch.setattr(principal, "rol_salta_rls", lambda: rol)
    arrancado: list[object] = []
    monkeypatch.setattr(principal.uvicorn, "run", lambda *a, **k: arrancado.append(a))
    if arranca:
        principal.main()
    else:
        with pytest.raises(SystemExit, match="postgres"):
            principal.main()
    assert bool(arrancado) is arranca


def test_main_arranca_uvicorn_en_el_puerto(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    from config import settings
    from mcp_server import __main__ as principal

    _vaciar_configuracion(monkeypatch)
    monkeypatch.setattr(settings, "ENV", "dev")
    monkeypatch.setenv("PORT", "9123")
    arrancado: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **k: arrancado.append(k))
    principal.main()
    assert arrancado[0]["host"] == "0.0.0.0" and arrancado[0]["port"] == 9123  # noqa: S104


def test_callback_de_google_muestra_consentimiento_y_confirma(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.testclient import TestClient

    from mcp_server.auth.proveedor import (
        COOKIE_CONSENTIMIENTO,
        COOKIE_LOGIN,
        ConsentimientoPendiente,
        ProveedorTenderFlow,
        ligadura_de_consentimiento,
        ligadura_de_login,
    )
    from mcp_server.servidor import RUTA_CONSENTIMIENTO, _SeguridadHttp, crear_servidor

    recibido: list[tuple[Any, ...]] = []

    class ProveedorFalso(ProveedorTenderFlow):
        async def iniciar_consentimiento(
            self, state: str, code: str | None, error: str | None
        ) -> ConsentimientoPendiente | str:
            recibido.append(("iniciar", state, code, error))
            return ConsentimientoPendiente(
                token="tok-cons-1",
                email="ana@empresa.es",
                client_id="c1",
                client_name="Claude",
                redirect_uri="http://localhost:3000/cb",
                scopes=("tenderflow:leer",),
                requiere_totp=True,
            )

        async def confirmar_consentimiento(
            self,
            token: str,
            *,
            aprobar: bool,
            codigo_totp: str | None = None,
            organization_id: int | None = None,
        ) -> str:
            recibido.append(("confirmar", token, aprobar, codigo_totp))
            return "http://localhost:3000/cb?code=c0d1g0&state=s"

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    falso = ProveedorFalso(almacen=None, google=None, limitar=lambda *_: True)  # type: ignore[arg-type]  # no se usan
    app = crear_servidor(falso).streamable_http_app(json_response=True, stateless_http=True)
    # Con el middleware de producción: su `no-referrer` global no debe pisar el de la página.
    app.add_middleware(_SeguridadHttp, segura=False)
    cliente = TestClient(app, cookies={COOKIE_LOGIN: ligadura_de_login("st")})

    r = cliente.get(
        "/oauth/google/callback", params={"state": "st", "code": "g"}, follow_redirects=False
    )
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert "form-action 'self' http://localhost:3000" in r.headers["content-security-policy"]
    # Con `no-referrer` el navegador manda `Origin: null` al enviar el formulario
    # y el POST de consentimiento devuelve 403 (pasó en producción el 2026-12-01).
    assert r.headers["referrer-policy"] == "same-origin"
    assert "Claude" in r.text and "http://localhost:3000/cb" in r.text
    assert "codigo_totp" in r.text
    set_cookies = r.headers.get_list("set-cookie")
    assert any(f"{COOKIE_LOGIN}=" in c and "Max-Age=0" in c for c in set_cookies)
    assert any(
        f"{COOKIE_CONSENTIMIENTO}={ligadura_de_consentimiento('tok-cons-1')}" in c
        for c in set_cookies
    )

    # Sin cookie de consentimiento se rechaza.
    sin_cookie = TestClient(app)
    r_mal = sin_cookie.post(
        RUTA_CONSENTIMIENTO,
        data={"token": "tok-cons-1", "accion": "aprobar", "codigo_totp": "123456"},
        follow_redirects=False,
    )
    assert r_mal.status_code == 400
    assert "no empezó en este navegador" in r_mal.text

    # Con cookie válida y el Origin que manda el navegador, confirma y redirige
    # con el código sin caché.
    r2 = cliente.post(
        RUTA_CONSENTIMIENTO,
        data={"token": "tok-cons-1", "accion": "aprobar", "codigo_totp": "123456"},
        headers={"Origin": "http://localhost:8080", "Sec-Fetch-Site": "same-origin"},
        follow_redirects=False,
    )
    assert r2.status_code == 302
    assert r2.headers["location"] == "http://localhost:3000/cb?code=c0d1g0&state=s"
    assert r2.headers["cache-control"] == "no-store"
    assert recibido == [
        ("iniciar", "st", "g", None),
        ("confirmar", "tok-cons-1", True, "123456"),
    ]


async def test_prompts_y_recurso_glosario_registrados_en_el_servidor(servidor: Any) -> None:
    """Los prompts analíticos y el recurso ``tenderflow://glosario`` se registran al crear el servidor."""
    from mcp_server.prompts import PROMPTS
    from mcp_server.servidor import URI_GLOSARIO

    for nombre, _titulo, _desc, fn in PROMPTS:
        texto = fn("ACME")
        assert isinstance(texto, str) and "ACME" in texto, nombre

    recursos = await servidor.list_resources()
    assert any(str(r.uri) == URI_GLOSARIO for r in recursos)
    prompts = await servidor.list_prompts()
    assert {p.name for p in prompts} == {nombre for nombre, *_ in PROMPTS}


def test_validar_api_key_metricas_valida_scope_admin_y_error_bd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from config import settings
    from services import auth as svc_auth

    monkeypatch.setattr(settings, "ENV", "prod")
    clave = "tf-metrics-prueba"  # pragma: allowlist secret
    clave_hash = svc_auth.hash_api_key(clave)

    # Clave válida con scope `metrics:read` y titular admin → 200.
    monkeypatch.setattr(
        svc_auth,
        "lookup_active_key",
        lambda h: (
            svc_auth.ApiKeyRecord(key_id=1, user_id=7, expires_at=None, scopes="metrics:read")
            if h == clave_hash
            else None
        ),
    )
    monkeypatch.setattr(svc_auth, "get_stored_hash", lambda _id: clave_hash)
    monkeypatch.setattr(svc_auth, "get_active_user_by_id", lambda _uid: {"id": 7, "is_admin": 1})
    assert svc_auth.validar_api_key_metricas(clave) == (True, 200)
    assert svc_auth.validar_api_key_metricas("otra") == (False, 401)

    # Titular no admin → 403.
    monkeypatch.setattr(svc_auth, "get_active_user_by_id", lambda _uid: {"id": 7, "is_admin": 0})
    assert svc_auth.validar_api_key_metricas(clave) == (False, 403)

    # Scope insuficiente → 403.
    monkeypatch.setattr(svc_auth, "get_active_user_by_id", lambda _uid: {"id": 7, "is_admin": 1})
    monkeypatch.setattr(
        svc_auth,
        "lookup_active_key",
        lambda _h: svc_auth.ApiKeyRecord(key_id=1, user_id=7, expires_at=None, scopes="data:read"),
    )
    assert svc_auth.validar_api_key_metricas(clave) == (False, 403)

    # Fallo de BD → 503 (no 401).
    def _boom(_h: str) -> Any:
        raise RuntimeError("pg down")

    monkeypatch.setattr(svc_auth, "lookup_active_key", _boom)
    assert svc_auth.validar_api_key_metricas(clave) == (False, 503)


def test_metrics_y_readyz_en_servidor(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.testclient import TestClient

    from config import settings
    from mcp_server import servidor as mod_servidor
    from mcp_server.auth.proveedor import ProveedorTenderFlow

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(mod_servidor, "comprobar_pool_mcp", lambda: False)
    monkeypatch.setattr(
        mod_servidor,
        "validar_api_key_metricas",
        lambda clave: (True, 200) if clave == "buena" else (False, 401),
    )

    class _ProveedorSinTokens(ProveedorTenderFlow):
        async def load_access_token(self, token: str) -> None:
            return None

    falso = _ProveedorSinTokens(almacen=None, google=None)  # type: ignore[arg-type]
    app = mod_servidor.crear_servidor(falso).streamable_http_app(
        json_response=True, stateless_http=True
    )
    cliente = TestClient(app)

    assert cliente.get("/readyz").status_code == 503
    assert cliente.get("/metrics").status_code == 401
    assert cliente.get("/metrics", headers={"Authorization": "Bearer mala"}).status_code == 401
    ok = cliente.get("/metrics", headers={"Authorization": "Bearer buena"})
    assert ok.status_code == 200
    assert "mcp_tool_calls_total" in ok.text


@pytest.mark.parametrize("cookie", [None, "", "valor-ajeno"])
def test_callback_de_google_exige_la_cookie_del_navegador_que_pidio_authorize(
    monkeypatch: pytest.MonkeyPatch, cookie: str | None
) -> None:
    """mcp-sql-7: la URL de Google pasada por un tercero no completa el login de otro."""
    from starlette.testclient import TestClient

    from mcp_server.auth.proveedor import COOKIE_LOGIN, ProveedorTenderFlow
    from mcp_server.servidor import crear_servidor

    recibido: list[str] = []

    class ProveedorFalso(ProveedorTenderFlow):
        async def iniciar_consentimiento(
            self, state: str, code: str | None, error: str | None
        ) -> str:
            recibido.append(state)
            return "http://localhost:3000/cb?code=c0d1g0"

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    falso = ProveedorFalso(almacen=None, google=None, limitar=lambda *_: True)  # type: ignore[arg-type]  # no se usan
    app = crear_servidor(falso).streamable_http_app(json_response=True, stateless_http=True)
    cliente = TestClient(app, cookies={} if cookie is None else {COOKIE_LOGIN: cookie})
    r = cliente.get(
        "/oauth/google/callback", params={"state": "st", "code": "g"}, follow_redirects=False
    )
    assert r.status_code == 400
    assert "no empezó en este navegador" in r.text
    assert recibido == []  # ni se consumió la petición pendiente ni se emitió un código


def test_consentimiento_valida_origin_content_type_y_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.testclient import TestClient

    from mcp_server.auth.proveedor import (
        COOKIE_CONSENTIMIENTO,
        ProveedorTenderFlow,
        ligadura_de_consentimiento,
    )
    from mcp_server.servidor import RUTA_CONSENTIMIENTO, _seguridad_transporte, crear_servidor

    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example.com")
    # El host interno de Render se admite para el scrape de Prometheus.
    assert "tenderflow-mcp:8080" in _seguridad_transporte("https://mcp.example.com").allowed_hosts

    permitido = [True]
    falso = ProveedorTenderFlow(
        almacen=None,
        google=None,
        limitar=lambda *_: permitido[0],  # type: ignore[arg-type]
    )
    app = crear_servidor(falso).streamable_http_app(json_response=True, stateless_http=True)
    cliente = TestClient(app, cookies={COOKIE_CONSENTIMIENTO: ligadura_de_consentimiento("tok-1")})

    # Content-Type distinto de form-urlencoded → 415.
    assert cliente.post(RUTA_CONSENTIMIENTO, json={"token": "tok-1"}).status_code == 415
    # Origin ajeno → 403.
    r_ori = cliente.post(
        RUTA_CONSENTIMIENTO,
        data={"token": "tok-1", "accion": "aprobar"},
        headers={"Origin": "https://evil.example"},
    )
    assert r_ori.status_code == 403
    # Sec-Fetch-Site cross-site → 403.
    r_sf = cliente.post(
        RUTA_CONSENTIMIENTO,
        data={"token": "tok-1", "accion": "aprobar"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_sf.status_code == 403

    # Rate limit excedido → 429 tanto en callback como en consentimiento.
    permitido[0] = False
    assert cliente.get("/oauth/google/callback", params={"state": "s"}).status_code == 429
    assert (
        cliente.post(RUTA_CONSENTIMIENTO, data={"token": "tok-1", "accion": "aprobar"}).status_code
        == 429
    )


def test_middleware_seguridad_http_cabeceras_y_tope_de_cuerpo() -> None:
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from mcp_server.servidor import (
        MAX_BYTES_CUERPO_CONSENTIMIENTO,
        MAX_BYTES_CUERPO_MCP,
        RUTA_CONSENTIMIENTO,
        _SeguridadHttp,
    )

    async def eco(req: Request) -> JSONResponse:
        return JSONResponse({"n": len(await req.body())})

    app = Starlette(
        routes=[
            Route("/mcp", eco, methods=["POST"]),
            Route(RUTA_CONSENTIMIENTO, eco, methods=["POST"]),
            Route("/healthz", eco),
        ]
    )
    app.add_middleware(_SeguridadHttp, segura=True)
    cliente = TestClient(app)

    ok = cliente.get("/healthz")
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["referrer-policy"] == "no-referrer"
    assert "max-age=" in ok.headers["strict-transport-security"]

    assert cliente.post("/mcp", content=b"x" * 100).status_code == 200
    grande = cliente.post("/mcp", content=b"x" * (MAX_BYTES_CUERPO_MCP + 1))
    assert grande.status_code == 413
    grande_cons = cliente.post(
        RUTA_CONSENTIMIENTO, content=b"x" * (MAX_BYTES_CUERPO_CONSENTIMIENTO + 1)
    )
    assert grande_cons.status_code == 413


async def test_un_cuerpo_sin_content_length_se_cuenta_y_se_reensambla_por_trozos() -> None:
    """``Transfer-Encoding: chunked``: el tope no puede depender de lo que declare el cliente.

    Directo contra ASGI: el ``TestClient`` junta los trozos en un solo evento.
    """
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.types import Message, Receive, Scope, Send

    from mcp_server.servidor import MAX_BYTES_CUERPO_MCP, _SeguridadHttp

    async def eco(scope: Scope, receive: Receive, send: Send) -> None:
        await Response(await Request(scope, receive).body())(scope, receive, send)

    async def enviar(trozos: list[bytes]) -> tuple[int, bytes]:
        eventos = iter(
            {"type": "http.request", "body": t, "more_body": i < len(trozos)}
            for i, t in enumerate(trozos, 1)
        )
        enviados: list[Message] = []

        async def receive() -> Message:
            return next(eventos)

        async def send(mensaje: Message) -> None:
            enviados.append(mensaje)

        scope: Scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": []}
        await _SeguridadHttp(eco, segura=False)(scope, receive, send)
        return enviados[0]["status"], enviados[1]["body"]

    trozos = [letra * 1000 for letra in (b"a", b"b", b"c")]
    assert await enviar(trozos) == (200, b"".join(trozos))
    estado, _ = await enviar([b"x" * 1000] * (MAX_BYTES_CUERPO_MCP // 1000 + 1))
    assert estado == 413


@pytest.mark.usefixtures("token", "limiter", "auditoria")
async def test_consultar_sql_con_solo_plan_llama_a_explicar_select(
    monkeypatch: pytest.MonkeyPatch, servidor: Any
) -> None:
    plan_res = ResultadoConsulta(
        columnas=["plan"],
        filas=[["Limit (cost=0.00..0.01 rows=1 width=4)"]],
        n_filas=1,
        truncado=False,
        duracion_ms=2,
    )
    recibidos: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        consulta,
        "explicar_select",
        lambda sql, *, clientes: recibidos.append((sql, clientes)) or plan_res,
    )

    resultado = await servidor.call_tool("consultar_sql", {"sql": "SELECT 1", "solo_plan": True})

    assert recibidos == [("SELECT 1", False)]
    assert resultado.structured_content is not None
    assert resultado.structured_content["columnas"] == ["plan"]


async def test_el_ciclo_de_vida_purga_al_arrancar_y_cada_intervalo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R18 (d): la purga de las tablas OAuth corre al arrancar y luego periódicamente.

    Un fallo de la purga se registra y no tumba el servidor.
    """
    import anyio

    from mcp_server import servidor

    llamadas: list[int] = []

    def purgar() -> dict[str, int]:
        llamadas.append(1)
        if len(llamadas) == 2:
            raise RuntimeError("base caída")
        return {"tokens": 0}

    cerrados: list[int] = []
    monkeypatch.setattr(servidor, "purgar_oauth", purgar)
    monkeypatch.setattr(servidor, "INTERVALO_PURGA_S", 0.01)
    monkeypatch.setattr(servidor, "cerrar_pool_mcp", lambda: cerrados.append(1))
    async with servidor._ciclo_de_vida(None):  # type: ignore[arg-type]  # el servidor no se usa
        with anyio.fail_after(5):
            while len(llamadas) < 3:
                await anyio.sleep(0.01)
    assert len(llamadas) >= 3
    assert cerrados == [1]


@pytest.mark.usefixtures("token")
async def test_denegaciones_por_limite_se_auditan_una_vez_por_minuto(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, auditoria: list[Any], servidor: Any
) -> None:
    """Un cliente que reintenta sin parar no llena ``audit_log``: una fila por minuto y ventana."""
    reloj = [1_000.0]
    monkeypatch.setattr(envoltura, "_reloj", lambda: reloj[0])
    limiter.deniega = {"min"}
    for _ in range(5):
        with pytest.raises(ToolError):
            await servidor.call_tool("describir_esquema", {})
    assert len(auditoria) == 1
    limiter.deniega = {"dia"}  # otra ventana: su propia fila
    with pytest.raises(ToolError):
        await servidor.call_tool("describir_esquema", {})
    assert len(auditoria) == 2
    reloj[0] += 61
    limiter.deniega = {"min"}
    with pytest.raises(ToolError):
        await servidor.call_tool("describir_esquema", {})
    assert len(auditoria) == 3
