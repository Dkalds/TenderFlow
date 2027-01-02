"""Envoltura de las tools del MCP (``mcp_server/envoltura.py``) y arranque, sin Postgres.

- Cada llamada se audita **siempre** (también si falla o la corta el límite)
  con ``action = "mcp.<tool>"``, bajo la clave ``user:<id>`` de ``auditar_oauth``.
- Rate limit por usuario: ``mcp:min:<id>`` (60/60 s) y ``mcp:dia:<id>`` (1 000/86 400 s).
- Los errores llegan al LLM como ``ToolError`` legibles, sin traza ni detalle interno.
- ``validar_configuracion`` enumera lo que falta; ``__main__`` aborta en prod.

El recorrido entero por HTTP está en ``test_mcp_servidor_integration.py``.
"""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Awaitable
from contextlib import nullcontext
from typing import Any
from unittest.mock import MagicMock

import anyio
import pytest
import uvicorn
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.func_metadata import func_metadata
from mcp.types import CallToolResult, TextContent
from psycopg.errors import QueryCanceled
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from config import settings
from config.settings import mcp_database_ssl_problema
from db import connection
from db.consulta_libre import MAX_CHARS_SQL, ErrorConsulta, ResultadoConsulta
from mcp_server import __main__ as principal
from mcp_server import envoltura
from mcp_server import servidor as mod_servidor
from mcp_server.auth import proveedor
from mcp_server.auth.proveedor import (
    COOKIE_CONSENTIMIENTO,
    COOKIE_LOGIN,
    ConsentimientoPendiente,
    ProveedorOutvey,
    ligadura_de_consentimiento,
    ligadura_de_login,
)
from mcp_server.prompts import PROMPTS
from mcp_server.servidor import RUTA_CONSENTIMIENTO, crear_servidor, validar_configuracion
from mcp_server.tools import ErrorHerramienta, consulta
from mcp_server.tools.dominio import buscar_licitaciones
from services import auth as svc_auth

pytestmark = pytest.mark.anyio

_LIMITES = [
    ("mcp:min:7", 60, 60),
    ("mcp:dia:7:c", 1_000, 86_400),
    ("mcp:dia:7", 3_000, 86_400),
]


class LimiterFalso:
    def __init__(self) -> None:
        self.deniega: str | None = None
        self.segundos: float | None = 30.0
        self.llamadas: list[tuple[str, int, float]] = []

    def check(self, key: str, *, max_calls: int = 120, window_seconds: float = 60.0) -> bool:
        self.llamadas.append((key, max_calls, window_seconds))
        return key != self.deniega

    def espera(self, key: str, *, max_calls: int, window_seconds: float) -> float | None:
        assert (key, max_calls, window_seconds) == self.llamadas[-1]
        return self.segundos


@pytest.fixture(autouse=True)
def limiter(monkeypatch: pytest.MonkeyPatch) -> LimiterFalso:
    """Límite que no deniega, y sin marcas de «denegación ya auditada» de otro test."""
    falso = LimiterFalso()
    monkeypatch.setattr(envoltura, "_denegaciones_auditadas", {})
    monkeypatch.setattr(envoltura, "get_rate_limiter", lambda: falso)
    return falso


@pytest.fixture(autouse=True)
def auditoria(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """``registrar_mcp`` donde lo llama ``auditar_oauth`` (la única llamada del MCP)."""
    doble = MagicMock()
    monkeypatch.setattr(proveedor, "registrar_mcp", doble)
    return doble


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    acceso = AccessToken(
        token="t", client_id="c", scopes=["tenderflow:leer"], expires_at=None, subject="7"
    )
    monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)


@pytest.fixture()
def servidor(monkeypatch: pytest.MonkeyPatch) -> Any:
    """El servidor real con un proveedor que no se usa: se llama a ``call_tool`` sin HTTP."""
    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    return crear_servidor(_proveedor())


def _proveedor(clase: type[ProveedorOutvey] = ProveedorOutvey, **extra: Any) -> Any:
    return clase(almacen=None, google=None, **extra)  # type: ignore[arg-type]  # no se usan


def _app(falso: ProveedorOutvey) -> Starlette:
    return crear_servidor(falso).streamable_http_app(json_response=True, stateless_http=True)


def _auditado(auditoria: MagicMock) -> tuple[str, dict[str, Any]]:
    """La acción y el detalle de la única fila auditada, que es del usuario 7."""
    auditoria.assert_called_once()
    clave, accion, detalle = auditoria.call_args.args
    assert clave == "user:7" and auditoria.call_args.kwargs == {"user_id": 7}
    return accion, json.loads(detalle)


async def _error(llamada: Awaitable[Any]) -> str:
    with pytest.raises(ToolError) as exc:
        await llamada
    return str(exc.value)


def _texto(resultado: CallToolResult) -> str:
    (bloque,) = resultado.content
    assert isinstance(bloque, TextContent)
    return bloque.text


async def test_audita_exito_con_sql_y_filas(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, auditoria: MagicMock, servidor: Any
) -> None:
    resultado_db = ResultadoConsulta(
        columnas=["uno"], filas=[[1], [2]], n_filas=2, truncado=False, duracion_ms=3
    )
    monkeypatch.setattr(consulta, "ejecutar_select", lambda sql, *, clientes: resultado_db)

    resultado = await servidor.call_tool("consultar_sql", {"sql": "SELECT 1 AS uno -- ñ"})

    # Las filas pueden traer texto de terceros: la salida lo marca, y va la primera.
    esperado = {envoltura.MARCA_NO_CONFIABLE: True, **resultado_db.como_dict()}
    assert resultado.structured_content == esperado
    # JSON compacto (sin sangría), legible (sin escapar acentos) y en el mismo orden.
    assert _texto(resultado) == json.dumps(esperado, ensure_ascii=False, separators=(",", ":"))
    assert next(iter(resultado.structured_content)) == envoltura.MARCA_NO_CONFIABLE
    accion, detalle = _auditado(auditoria)
    assert accion == "mcp.consultar_sql"
    assert detalle["args"] == {"sql": "SELECT 1 AS uno -- ñ", "solo_plan": False}
    assert detalle["n_filas"] == 2 and detalle["error"] is None
    assert isinstance(detalle["duracion_ms"], int)
    assert limiter.llamadas == _LIMITES


async def test_audita_tambien_el_error(
    monkeypatch: pytest.MonkeyPatch, auditoria: MagicMock, servidor: Any
) -> None:
    fallo = ErrorConsulta("42P01", "no existe la relación «nada»", "usa describir_esquema")
    monkeypatch.setattr(consulta, "ejecutar_select", MagicMock(side_effect=fallo))

    # La marca y "{mensaje}\nPista: {pista}": sin el prefijo "Error executing tool …" del SDK.
    assert await _error(servidor.call_tool("consultar_sql", {"sql": "SELECT * FROM nada"})) == (
        "contenido_no_confiable: true\n"
        "no existe la relación «nada» (SQLSTATE 42P01)\nPista: usa describir_esquema"
    )
    _, detalle = _auditado(auditoria)
    assert detalle["args"] == {"sql": "SELECT * FROM nada", "solo_plan": False}
    assert detalle["n_filas"] is None
    assert "no existe la relación" in detalle["error"]


@pytest.mark.parametrize(
    ("cuota", "segundos", "pista"),
    [
        ("mcp:min:7", 12.2, "60 por minuto. La siguiente cabe dentro de 13 s."),
        ("mcp:dia:7:c", 11_530.0, "con este asistente. La siguiente cabe dentro de 3 h 13 min."),
        ("mcp:dia:7", 600.0, "entre todos tus asistentes. La siguiente cabe dentro de 10 min."),
        ("mcp:dia:7", 0.0, "La siguiente ya cabe: reintenta."),
        ("mcp:dia:7", None, "Espera un minuto y reintenta."),
    ],
)
async def test_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
    limiter: LimiterFalso,
    auditoria: MagicMock,
    servidor: Any,
    cuota: str,
    segundos: float | None,
    pista: str,
) -> None:
    """Dice qué cupo se llenó y cuándo cabe otra: la ventana es deslizante, no un día natural."""
    limiter.deniega, limiter.segundos = cuota, segundos
    ejecutar = MagicMock()
    monkeypatch.setattr(consulta, "ejecutar_select", ejecutar)

    error = await _error(servidor.call_tool("consultar_sql", {"sql": "SELECT 1"}))

    assert error.startswith("Límite de uso alcanzado\nPista: ") and error.endswith(pista)
    ejecutar.assert_not_called()
    accion, detalle = _auditado(auditoria)
    assert accion == "mcp.consultar_sql"
    assert "Límite de uso" in detalle["error"]


async def test_cada_asistente_tiene_su_cupo_del_dia(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, servidor: Any
) -> None:
    """Agotar el de Claude no deja sin consultas a ChatGPT; el conjunto sí los frena a los dos."""
    monkeypatch.setattr(consulta, "ejecutar_select", MagicMock(side_effect=RuntimeError))
    limiter.deniega = "mcp:dia:7:claude"

    async def error_con(client_id: str) -> str:
        acceso = AccessToken(
            token="t", client_id=client_id, scopes=["tenderflow:leer"], expires_at=None, subject="7"
        )
        monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)
        return await _error(servidor.call_tool("consultar_sql", {"sql": "SELECT 1"}))

    assert "Límite de uso" in await error_con("claude")
    assert "Límite de uso" not in await error_con("chatgpt")
    limiter.deniega = "mcp:dia:7"
    assert "Límite de uso" in await error_con("claude")
    assert "Límite de uso" in await error_con("chatgpt")


async def test_denegaciones_por_limite_se_auditan_una_vez_por_minuto(
    monkeypatch: pytest.MonkeyPatch, limiter: LimiterFalso, auditoria: MagicMock, servidor: Any
) -> None:
    """Un cliente que reintenta sin parar no llena la auditoría: una fila por minuto y ventana."""
    reloj = [1_000.0]
    monkeypatch.setattr(envoltura, "_reloj", lambda: reloj[0])

    async def filas_tras_denegar(cuota: str) -> int:
        limiter.deniega = cuota
        await _error(servidor.call_tool("describir_esquema", {}))
        return auditoria.call_count

    assert [await filas_tras_denegar("mcp:min:7") for _ in range(5)] == [1] * 5
    assert await filas_tras_denegar("mcp:dia:7") == 2  # otra ventana: su propia fila
    reloj[0] += 61
    assert await filas_tras_denegar("mcp:min:7") == 3


async def test_sql_enorme_rechazado_se_audita_recortado_y_cuenta(
    limiter: LimiterFalso, auditoria: MagicMock, servidor: Any
) -> None:
    """Lo que el esquema rechaza también cuenta para el límite y no llena la auditoría."""
    error = await _error(servidor.call_tool("consultar_sql", {"sql": "S" * 30_000}))
    assert error.startswith("Argumentos no válidos: sql:")
    assert limiter.llamadas == _LIMITES
    accion, detalle = _auditado(auditoria)
    assert accion == "mcp.consultar_sql"
    assert len(auditoria.call_args.args[2]) <= envoltura.MAX_CHARS_DETALLE
    assert detalle["args"]["sql"] == "S" * 20_000 + "…[+10000]"


async def test_tool_desconocida_se_audita_y_cuenta(
    limiter: LimiterFalso, auditoria: MagicMock, servidor: Any
) -> None:
    error = await _error(servidor.call_tool("borrar_todo", {"x": 1}))
    assert "No existe la herramienta 'borrar_todo'" in error
    assert "consultar_sql" in error
    assert limiter.llamadas == _LIMITES
    accion, detalle = _auditado(auditoria)
    assert accion == "mcp.tool_desconocida"  # el nombre lo elige el cliente: no es la `action`
    assert detalle["args"] == {"tool": "borrar_todo", "argumentos": {"x": 1}}


async def test_el_detail_entero_tiene_tope(auditoria: MagicMock) -> None:
    await envoltura.auditar_rechazo(
        "buscar_licitaciones", {"a": "a" * 20_000, "b": ['"' * 20_000]}, "e"
    )
    recortados = _auditado(auditoria)[1]["args"]
    assert len(auditoria.call_args.args[2]) <= envoltura.MAX_CHARS_DETALLE
    assert isinstance(recortados, str) and recortados.endswith("]")
    assert "…[+" in recortados


@pytest.mark.parametrize(
    "relleno", ['"', "\\", "\n", "\x01"], ids=["comillas", "barras", "saltos", "control"]
)
async def test_el_sql_y_el_motivo_se_auditan_enteros(
    monkeypatch: pytest.MonkeyPatch, auditoria: MagicMock, servidor: Any, relleno: str
) -> None:
    """Los más largos que se ejecutan, también con caracteres que el JSON escribe escapados."""
    vacio = ResultadoConsulta(columnas=[], filas=[], n_filas=0, truncado=False, duracion_ms=1)
    monkeypatch.setattr(consulta, "ejecutar_select", lambda sql, *, clientes: vacio)
    final = "*/ SELECT id FROM users"
    sql = "/*" + relleno * (MAX_CHARS_SQL - 2 - len(final)) + final
    motivo = relleno * 280 + "lo pide la persona"

    await servidor.call_tool("consultar_sql_clientes", {"sql": sql, "motivo": motivo})

    args = _auditado(auditoria)[1]["args"]
    assert args == {"sql": sql, "motivo": motivo, "solo_plan": False}


async def test_el_detail_de_una_llamada_rechazada_tambien_tiene_tope(auditoria: MagicMock) -> None:
    """También con todo su texto escapado en el JSON, que es cuando más ocupa."""
    largo = "\x01" * 50_000
    argumentos = {"sql": largo, "motivo": largo, "x": largo}
    await envoltura.auditar_rechazo("consultar_sql_clientes", argumentos, "e")
    args = _auditado(auditoria)[1]["args"]
    assert args["sql"] == "\x01" * MAX_CHARS_SQL + f"…[+{50_000 - MAX_CHARS_SQL}]"
    assert args["motivo"] == "\x01" * 300 + "…[+49700]"
    tope = envoltura.MAX_CHARS_DETALLE + 6 * (MAX_CHARS_SQL + 300) + 100
    assert len(auditoria.call_args.args[2]) <= tope


async def test_el_tope_del_detail_recorta_los_demas_argumentos(auditoria: MagicMock) -> None:
    propios = {"sql": "SELECT 1", "motivo": "lo pide la persona"}
    ajenos = {f"x{i}": '"' * 20_000 for i in range(5)}
    await envoltura.auditar_rechazo("consultar_sql_clientes", {**ajenos, **propios}, "e")
    args = _auditado(auditoria)[1]["args"]
    assert {clave: args[clave] for clave in propios} == propios
    assert "…[+" in args["otros"]
    assert len(auditoria.call_args.args[2]) <= envoltura.MAX_CHARS_DETALLE + 100


async def test_la_auditoria_sobrevive_a_la_cancelacion(auditoria: MagicMock) -> None:
    """El cliente cortó a mitad: lo ejecutado queda auditado igual."""

    def lenta() -> dict[str, Any]:
        time.sleep(0.3)
        return {"n_filas": 0}

    with anyio.move_on_after(0.05):
        await envoltura.herramienta("describir_esquema", lenta)()
    assert _auditado(auditoria)[0] == "mcp.describir_esquema"


async def test_excepcion_inesperada_no_filtra_traza(auditoria: MagicMock) -> None:
    def rota() -> dict[str, Any]:
        raise RuntimeError("secreto interno: postgres://u:p@h/db")

    with pytest.raises(ToolError) as exc:
        await envoltura.herramienta("describir_esquema", rota)()

    assert str(exc.value) == "Error interno; revisa los logs del servidor"
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    assert _auditado(auditoria)[1]["error"] == "interno: RuntimeError"


async def test_salida_fuera_de_esquema_se_audita_como_error(auditoria: MagicMock) -> None:
    """El SDK la rechazaría después; aquí se comprueba antes para que la auditoría no diga «bien»."""
    tool = envoltura.herramienta(
        "consultar_sql", lambda sql: {"columnas": "no es lista"}, consulta.SalidaConsulta
    )
    assert await _error(tool(sql="SELECT 1")) == envoltura.ERROR_INTERNO
    assert _auditado(auditoria)[1]["error"] == "interno: SalidaFueraDeEsquema"


async def test_texto_de_terceros_marca_la_salida_y_solo_si_se_pide() -> None:
    propia = envoltura.herramienta("describir_esquema", lambda: {"dominios": []})
    ajena = envoltura.herramienta(
        "buscar_en_pliegos", lambda: {"fragmentos": []}, texto_de_terceros=True
    )
    assert (await propia()).structured_content == {"dominios": []}
    resultado = await ajena()
    assert resultado.structured_content == {envoltura.MARCA_NO_CONFIABLE: True, "fragmentos": []}
    assert json.loads(_texto(resultado)) == resultado.structured_content


async def test_texto_de_terceros_marca_tambien_el_error(auditoria: MagicMock) -> None:
    """Un error de Postgres cita el valor de una celda: el LLM lo lee con el mismo aviso."""

    def falla() -> dict[str, Any]:
        raise ErrorConsulta("22P02", 'no es un número: "texto de un pliego"', "revisa el tipo")

    error = 'no es un número: "texto de un pliego" (SQLSTATE 22P02)\nPista: revisa el tipo'
    propia = envoltura.herramienta("describir_esquema", falla)
    ajena = envoltura.herramienta("buscar_en_pliegos", falla, texto_de_terceros=True)
    assert await _error(propia()) == error
    assert await _error(ajena()) == f"contenido_no_confiable: true\n{error}"
    # El aviso es para quien lee la respuesta: la auditoría guarda el error solo.
    assert json.loads(auditoria.call_args.args[2])["error"] == error


async def test_el_esquema_de_salida_declara_la_marca_menos_en_describir_esquema(
    monkeypatch: pytest.MonkeyPatch, servidor: Any
) -> None:
    monkeypatch.setattr(envoltura, "get_access_token", lambda: None)  # listar no exige perfil
    for tool in await servidor.list_tools():
        propiedades = tool.output_schema["properties"]
        assert (envoltura.MARCA_NO_CONFIABLE in propiedades) is (tool.name != "describir_esquema")
        # Nunca obligatoria: el contrato de los clientes que ya existen no cambia.
        assert envoltura.MARCA_NO_CONFIABLE not in tool.output_schema["required"]


async def test_las_tools_leen_con_el_techo_de_15_s() -> None:
    tool = envoltura.herramienta(
        "describir_esquema", lambda: {"techo": connection._techo_sentencia.get()}
    )
    assert (await tool()).structured_content == {"techo": envoltura.TECHO_SENTENCIA_MS}
    assert connection._techo_sentencia.get() is None


async def test_lectura_cortada_por_el_techo_trae_pista(auditoria: MagicMock) -> None:
    def lenta() -> dict[str, Any]:
        raise QueryCanceled("canceling statement due to statement timeout")

    assert (
        await _error(envoltura.herramienta("ficha_licitacion", lenta)()) == envoltura.ERROR_TIEMPO
    )
    assert "Pista:" in envoltura.ERROR_TIEMPO
    assert _auditado(auditoria)[1]["error"] == envoltura.ERROR_TIEMPO


async def test_validation_error_lista_compacta_de_campos(auditoria: MagicMock) -> None:
    tool = envoltura.herramienta("buscar_licitaciones", buscar_licitaciones)
    mensaje = await _error(tool(texto="x", desde="15/10/2026", limite=20))
    assert mensaje.startswith("Argumentos no válidos:")
    assert "desde: la fecha debe tener el formato YYYY-MM-DD" in mensaje
    assert "errors.pydantic.dev" not in mensaje and "input_value" not in mensaje
    assert "desde" in _auditado(auditoria)[1]["error"]


async def test_sin_token_es_error_de_tool(
    monkeypatch: pytest.MonkeyPatch, auditoria: MagicMock
) -> None:
    monkeypatch.setattr(envoltura, "get_access_token", lambda: None)
    llamadas: list[int] = []
    tool = envoltura.herramienta("describir_esquema", lambda: llamadas.append(1) or {})
    assert "autentic" in await _error(tool())
    assert llamadas == []
    assert auditoria.call_args.args[0] == "anon"
    assert auditoria.call_args.kwargs == {"user_id": None}


@pytest.mark.parametrize(
    ("nombre", "efecto"),
    [
        ("consultar_sql", [{"filas": [["a@cliente.es"]]}]),
        # El error de un ``email::int`` trae el correo dentro.
        (
            "consultar_sql_clientes",
            ErrorHerramienta('invalid input syntax for type integer: "a@cliente.es"', "revisa"),
        ),
    ],
    ids=["respuesta", "error"],
)
async def test_sin_rastro_la_administracion_no_entrega_nada(
    auditoria: MagicMock, nombre: str, efecto: Any
) -> None:
    auditoria.side_effect = RuntimeError("canceling statement due to lock timeout")
    fuente = MagicMock(side_effect=efecto)
    error = await _error(envoltura.herramienta(nombre, lambda: fuente())())
    fuente.assert_called_once()
    assert "auditoría" in error and "cliente.es" not in error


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
    con = envoltura.herramienta("consultar_sql", consulta.consultar_sql, consulta.SalidaConsulta)
    esquema = func_metadata(con).output_schema
    assert esquema is not None
    assert esquema["required"] == ["columnas", "filas", "n_filas", "truncado", "duracion_ms"]
    sin = envoltura.herramienta("consultar_sql", consulta.consultar_sql)
    assert func_metadata(sin).output_schema is None


@pytest.mark.parametrize(
    ("nombre", "salida", "n_filas"),
    [
        ("buscar_en_pliegos", {"fragmentos": [{}, {}, {}]}, 3),
        ("buscar_licitaciones", {"total": 9, "resultados": [{}]}, 1),
        ("similares", {"contrato_anterior": None, "similares": [{}, {}]}, 2),
        ("ficha_licitacion", {"licitacion": {}}, None),
    ],
)
async def test_n_filas_de_las_tools_de_dominio(
    auditoria: MagicMock, nombre: str, salida: dict[str, Any], n_filas: int | None
) -> None:
    await envoltura.herramienta(nombre, lambda: salida)()
    assert _auditado(auditoria)[1]["n_filas"] == n_filas


async def test_cada_prompt_registrado_cita_lo_que_se_le_pide(servidor: Any) -> None:
    assert {p.name for p in await servidor.list_prompts()} == {nombre for nombre, *_ in PROMPTS}
    for nombre, _titulo, _desc, fn in PROMPTS:
        assert "ACME" in fn("ACME"), nombre


# ── Configuración y arranque ─────────────────────────────────────────────────

_CALLBACK = "/oauth/google/callback"
_COMPLETA = {
    "MCP_DATABASE_URL": "postgresql://mcp@h/db?sslmode=verify-full",
    "MCP_PUBLIC_URL": "https://mcp.example.com/",
    "MCP_GOOGLE_REDIRECT_URI": f"https://mcp.example.com{_CALLBACK}",
    "DATABASE_URL": "postgresql://app@h/db",
    "GOOGLE_CLIENT_ID": "id",
    "GOOGLE_CLIENT_SECRET": "s",
    "SIGNING_KEY": "k" * 40,
}
_VACIA = dict.fromkeys(_COMPLETA, "")
_EN_HTTP = {
    "MCP_PUBLIC_URL": "http://mcp.example.com",
    "MCP_GOOGLE_REDIRECT_URI": f"http://mcp.example.com{_CALLBACK}",
}


def _configurar(monkeypatch: pytest.MonkeyPatch, entorno: str, valores: dict[str, str]) -> None:
    monkeypatch.setattr(settings, "ENV", entorno)
    for nombre, valor in valores.items():
        if nombre.startswith("MCP_"):
            monkeypatch.setenv(nombre, valor)
        else:
            en_claro = nombre == "GOOGLE_CLIENT_ID"
            monkeypatch.setattr(settings, nombre, valor if en_claro else SecretStr(valor))


@pytest.mark.parametrize(
    ("entorno", "cambios", "problemas"),
    [
        ("prod", {}, []),
        ("dev", _VACIA, list(_COMPLETA)),
        (
            "dev",
            {"MCP_DATABASE_URL": "", "DATABASE_URL": "", "GOOGLE_CLIENT_SECRET": ""},
            ["MCP_DATABASE_URL", "DATABASE_URL", "GOOGLE_CLIENT_SECRET"],
        ),
        # Sin la clave de la cadena de auditoría, el MCP respondería sin dejar rastro.
        ("prod", {"AUDIT_HMAC_KEY": ""}, ["AUDIT_HMAC_KEY"]),
        # La misma longitud mínima que la API exige a las dos claves.
        (
            "prod",
            {"AUDIT_HMAC_KEY": "a" * 31, "SIGNING_KEY": "k" * 31},
            ["SIGNING_KEY (mínimo 32 caracteres)", "AUDIT_HMAC_KEY (mínimo 32 caracteres)"],
        ),
        (
            "prod",
            {"MCP_GOOGLE_REDIRECT_URI": "https://otro.example.com/callback"},
            [f"MCP_GOOGLE_REDIRECT_URI (debe ser https://mcp.example.com{_CALLBACK})"],
        ),
        ("prod", _EN_HTTP, ["MCP_PUBLIC_URL (debe ser https:// en prod)"]),
        ("dev", _EN_HTTP, []),  # en desarrollo el http (localhost) es lo normal
    ],
)
def test_validar_configuracion(
    monkeypatch: pytest.MonkeyPatch, entorno: str, cambios: dict[str, str], problemas: list[str]
) -> None:
    _configurar(monkeypatch, entorno, {**_COMPLETA, "AUDIT_HMAC_KEY": "a" * 40, **cambios})
    assert validar_configuracion() == problemas


@pytest.mark.parametrize(
    ("entorno", "dsn", "problema"),
    [
        # Sin sslmode, libpq usa `prefer`: puede conectar sin TLS.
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
    _configurar(monkeypatch, entorno, {**_VACIA, "MCP_DATABASE_URL": dsn})
    assert (mcp_database_ssl_problema() is not None) is problema
    nombrado = any(p.startswith("MCP_DATABASE_URL (sslmode") for p in validar_configuracion())
    assert nombrado is problema


def test_main_aborta_en_prod_si_falta_config(monkeypatch: pytest.MonkeyPatch) -> None:
    _configurar(monkeypatch, "prod", _VACIA)
    arranque = MagicMock()
    monkeypatch.setattr(uvicorn, "run", arranque)
    with pytest.raises(SystemExit, match=r"MCP_PUBLIC_URL.*SIGNING_KEY"):
        principal.main()
    arranque.assert_not_called()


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
    _configurar(monkeypatch, entorno, {"MCP_CLIENTES_ENABLED": clientes})
    monkeypatch.setattr(principal, "validar_configuracion", list)
    monkeypatch.setattr(principal, "crear_app", object)
    monkeypatch.setattr(principal, "rol_salta_rls", lambda: rol)
    arranque = MagicMock()
    monkeypatch.setattr(uvicorn, "run", arranque)
    with nullcontext() if arranca else pytest.raises(SystemExit, match="postgres"):
        principal.main()
    assert arranque.called is arranca


def test_main_arranca_uvicorn_en_el_puerto(monkeypatch: pytest.MonkeyPatch) -> None:
    _configurar(monkeypatch, "dev", _VACIA)
    monkeypatch.setenv("PORT", "9123")
    arranque = MagicMock()
    monkeypatch.setattr(uvicorn, "run", arranque)
    principal.main()
    opciones = arranque.call_args.kwargs
    assert opciones["host"] == "0.0.0.0" and opciones["port"] == 9123  # noqa: S104


async def test_el_ciclo_de_vida_purga_al_arrancar_y_cada_intervalo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un fallo de la purga de las tablas OAuth se registra y no tumba el servidor."""
    purgar = MagicMock(side_effect=[{}, RuntimeError("base caída"), *[{}] * 1_000])
    cerrar = MagicMock()
    monkeypatch.setattr(mod_servidor, "purgar_oauth", purgar)
    monkeypatch.setattr(mod_servidor, "INTERVALO_PURGA_S", 0.01)
    monkeypatch.setattr(mod_servidor, "cerrar_pool_mcp", cerrar)
    async with mod_servidor._ciclo_de_vida(None):  # type: ignore[arg-type]  # no se usa
        with anyio.fail_after(5):
            while purgar.call_count < 3:
                await anyio.sleep(0.01)
    cerrar.assert_called_once_with()


# ── Rutas HTTP: callback de Google, consentimiento, métricas y cabeceras ─────


def test_callback_de_google_muestra_consentimiento_y_confirma(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recibido: list[tuple[Any, ...]] = []

    class ProveedorFalso(ProveedorOutvey):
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
    app = _app(_proveedor(ProveedorFalso, limitar=lambda *_: True))
    # Con el middleware de producción: su `no-referrer` global no debe pisar el de la página.
    app.add_middleware(mod_servidor._SeguridadHttp, segura=False)
    cliente = TestClient(
        app, cookies={COOKIE_LOGIN: ligadura_de_login("st")}, follow_redirects=False
    )

    r = cliente.get(_CALLBACK, params={"state": "st", "code": "g"})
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
    ligadura = f"{COOKIE_CONSENTIMIENTO}={ligadura_de_consentimiento('tok-cons-1')}"
    assert any(ligadura in c for c in set_cookies)

    formulario = {"token": "tok-cons-1", "accion": "aprobar", "codigo_totp": "123456"}
    sin_cookie = TestClient(app).post(RUTA_CONSENTIMIENTO, data=formulario)
    assert sin_cookie.status_code == 400
    assert "no empezó en este navegador" in sin_cookie.text

    # Con cookie válida y el Origin que manda el navegador, confirma y redirige.
    r2 = cliente.post(
        RUTA_CONSENTIMIENTO,
        data=formulario,
        headers={"Origin": "http://localhost:8080", "Sec-Fetch-Site": "same-origin"},
    )
    assert r2.status_code == 302
    assert r2.headers["location"] == "http://localhost:3000/cb?code=c0d1g0&state=s"
    assert r2.headers["cache-control"] == "no-store"
    assert recibido == [
        ("iniciar", "st", "g", None),
        ("confirmar", "tok-cons-1", True, "123456"),
    ]


@pytest.mark.parametrize("cookie", [None, "", "valor-ajeno"])
def test_callback_de_google_exige_la_cookie_del_navegador_que_pidio_authorize(
    monkeypatch: pytest.MonkeyPatch, cookie: str | None
) -> None:
    """La URL de Google pasada por un tercero no completa el login de otro."""
    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    falso = _proveedor(limitar=lambda *_: True)
    falso.iniciar_consentimiento = MagicMock()
    cliente = TestClient(_app(falso), cookies={} if cookie is None else {COOKIE_LOGIN: cookie})
    r = cliente.get(_CALLBACK, params={"state": "st", "code": "g"})
    assert r.status_code == 400
    assert "no empezó en este navegador" in r.text
    # Ni se consumió la petición pendiente ni se emitió un código.
    falso.iniciar_consentimiento.assert_not_called()


def test_consentimiento_valida_origin_content_type_y_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example.com")
    permitido = [True]
    cliente = TestClient(
        _app(_proveedor(limitar=lambda *_: permitido[0])),
        cookies={COOKIE_CONSENTIMIENTO: ligadura_de_consentimiento("tok-1")},
    )

    def aprobar(**cabeceras: str) -> int:
        formulario = {"token": "tok-1", "accion": "aprobar"}
        return cliente.post(RUTA_CONSENTIMIENTO, data=formulario, headers=cabeceras).status_code

    assert cliente.post(RUTA_CONSENTIMIENTO, json={"token": "tok-1"}).status_code == 415
    assert aprobar(Origin="https://evil.example") == 403
    assert aprobar(**{"Sec-Fetch-Site": "cross-site"}) == 403
    permitido[0] = False
    assert cliente.get(_CALLBACK, params={"state": "s"}).status_code == 429
    assert aprobar() == 429


def test_middleware_seguridad_http_cabeceras_y_tope_de_cuerpo() -> None:
    async def eco(req: Request) -> JSONResponse:
        return JSONResponse({"n": len(await req.body())})

    rutas = ("/mcp", RUTA_CONSENTIMIENTO)
    app = Starlette(
        routes=[Route("/healthz", eco), *(Route(ruta, eco, methods=["POST"]) for ruta in rutas)]
    )
    app.add_middleware(mod_servidor._SeguridadHttp, segura=True)
    cliente = TestClient(app)

    ok = cliente.get("/healthz")
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["referrer-policy"] == "no-referrer"
    assert "max-age=" in ok.headers["strict-transport-security"]

    assert cliente.post("/mcp", content=b"x" * 100).json() == {"n": 100}
    topes = (mod_servidor.MAX_BYTES_CUERPO_MCP, mod_servidor.MAX_BYTES_CUERPO_CONSENTIMIENTO)
    for ruta, tope in zip(rutas, topes, strict=True):
        assert cliente.post(ruta, content=b"x" * (tope + 1)).status_code == 413


async def test_un_cuerpo_sin_content_length_se_cuenta_y_se_reensambla_por_trozos() -> None:
    """``Transfer-Encoding: chunked``: el tope no puede depender de lo que declare el cliente.

    Directo contra ASGI: el ``TestClient`` junta los trozos en un solo evento.
    """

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
        await mod_servidor._SeguridadHttp(eco, segura=False)(scope, receive, send)
        return enviados[0]["status"], enviados[1]["body"]

    trozos = [letra * 1000 for letra in (b"a", b"b", b"c")]
    assert await enviar(trozos) == (200, b"".join(trozos))
    estado, _ = await enviar([b"x" * 1000] * (mod_servidor.MAX_BYTES_CUERPO_MCP // 1000 + 1))
    assert estado == 413


def test_metrics_y_readyz_en_servidor(monkeypatch: pytest.MonkeyPatch) -> None:
    class _ProveedorSinTokens(ProveedorOutvey):
        async def load_access_token(self, token: str) -> None:
            return None

    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080")
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(mod_servidor, "comprobar_pool_mcp", lambda: False)
    monkeypatch.setattr(
        mod_servidor,
        "validar_api_key_metricas",
        lambda clave: (True, 200) if clave == "buena" else (False, 401),
    )
    cliente = TestClient(_app(_proveedor(_ProveedorSinTokens)))

    assert cliente.get("/readyz").status_code == 503
    assert cliente.get("/metrics").status_code == 401
    assert cliente.get("/metrics", headers={"Authorization": "Bearer mala"}).status_code == 401
    ok = cliente.get("/metrics", headers={"Authorization": "Bearer buena"})
    assert ok.status_code == 200
    assert "mcp_tool_calls_total" in ok.text


@pytest.mark.parametrize(
    ("clave", "cambios", "esperado"),
    [
        pytest.param("buena", {}, (True, 200), id="valida"),
        pytest.param("otra", {}, (False, 401), id="desconocida"),
        pytest.param("buena", {"key_hash": "0" * 64}, (False, 401), id="hash-distinto"),
        pytest.param(
            "buena", {"expires_at": "2000-01-01T00:00:00+00:00"}, (False, 401), id="caducada"
        ),
        pytest.param("buena", {"owner": None}, (False, 401), id="titular-de-baja"),
        pytest.param("buena", {"owner": None, "user_id": None}, (False, 401), id="sin-titular"),
        pytest.param("buena", {"owner": {"id": 7, "is_admin": 0}}, (False, 403), id="no-admin"),
        pytest.param("buena", {"scopes": "data:read"}, (False, 403), id="sin-scope"),
        pytest.param("bd-caida", {}, (False, 503), id="bd-caida"),
    ],
)
def test_validar_api_key_metricas(
    monkeypatch: pytest.MonkeyPatch, clave: str, cambios: dict[str, Any], esperado: tuple[bool, int]
) -> None:
    buena = svc_auth.hash_api_key("buena")
    fila: dict[str, Any] = {
        "key_hash": buena,
        "expires_at": None,
        "user_id": 7,
        "scopes": "metrics:read",
        "owner": {"id": 7, "is_admin": 1},
        **cambios,
    }

    def buscar(digest: str) -> dict[str, Any] | None:
        if digest == svc_auth.hash_api_key("bd-caida"):
            raise RuntimeError("pg down")
        return fila if digest == buena else None

    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(svc_auth._repo, "lookup_for_auth", buscar)
    assert svc_auth.validar_api_key_metricas(clave) == esperado
