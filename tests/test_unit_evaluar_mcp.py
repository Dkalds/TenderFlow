"""``scripts/evaluar_mcp.py`` (``make eval-mcp``).

La evaluación llama a un modelo real y no corre en CI. Aquí se fija lo que la hace
fiable: que compara bien, que el bucle de herramientas funciona contra un servidor MCP
de verdad (en proceso), que la tool de datos de clientes nunca llega al modelo y que
un fallo de red no cuenta como que el servidor empeoró.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from openai.types.chat import ChatCompletionMessage

import scripts.evaluar_mcp as ev

pytestmark = pytest.mark.anyio


def test_las_preguntas_del_repo_se_leen() -> None:
    preguntas = ev.cargar_preguntas(ev.PREGUNTAS)
    assert len(preguntas) == 10
    assert (preguntas[0][1], preguntas[4][1]) == ("4", "Indra")


def test_un_fichero_sin_preguntas_es_un_error(tmp_path: Path) -> None:
    vacio = tmp_path / "e.xml"
    vacio.write_text("<evaluation><qa_pair><question>x</question></qa_pair></evaluation>")
    with pytest.raises(ValueError, match="incompleta"):
        ev.cargar_preguntas(vacio)


@pytest.mark.parametrize(
    ("dicha", "esperada", "igual"),
    [
        ("27,01 %", "27.01", True),
        ("**42**", "42", True),
        ("42.0", "42", True),
        ("agilidad y  mejora de procesos.", "Agilidad y Mejora de Procesos", True),
        ("INDRÁ", "Indra", True),
        ("421", "42", False),
        ("2026-05-06", "2026-05-05", False),
        ("2026/032169", "2026/032169", True),
        ("", "4", False),
    ],
)
def test_comparacion(dicha: str, esperada: str, igual: bool) -> None:
    assert (ev.normalizar(dicha) == ev.normalizar(esperada)) is igual


def test_solo_vale_lo_que_va_tras_la_marca() -> None:
    assert ev.extraer_respuesta("Creo que 7.\nRESPUESTA: 4\n") == "4"
    assert ev.extraer_respuesta("RESPUESTA: 1\nCorrijo.\nRESPUESTA: 2") == "2"
    assert ev.extraer_respuesta("Son 4 ofertas.") == ""


class LlmGuionizado:
    """Doble del cliente ``openai``: cada paso ve la petición y devuelve un mensaje."""

    def __init__(self, *pasos: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self._pasos = list(pasos)
        self.peticiones: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **peticion: Any) -> Any:
        self.peticiones.append({**peticion, "messages": list(peticion["messages"])})
        mensaje = self._pasos.pop(0)(peticion)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=ChatCompletionMessage(role="assistant", **mensaje))]
        )


def _pide(nombre: str, argumentos: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    funcion = {"name": nombre, "arguments": argumentos}
    return lambda _: {"tool_calls": [{"id": "c1", "type": "function", "function": funcion}]}


def _dice(texto: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    return lambda _: {"content": texto}


def _se_cae(_: dict[str, Any]) -> dict[str, Any]:
    raise ConnectionError("429")


def _servidor(llamadas: list[str]) -> MCPServer[Any]:
    servidor: MCPServer[Any] = MCPServer("doble")

    @servidor.tool()
    def ofertas(expediente: str) -> str:
        """Ofertas de un expediente."""
        llamadas.append(expediente)
        return "4 ofertas" + "." * ev.MAX_CHARS_RESULTADO

    @servidor.tool()
    def consultar_sql_clientes(sql: str) -> str:
        """Datos de clientes."""
        llamadas.append(sql)
        return "secreto"

    return servidor


async def test_el_modelo_responde_usando_las_tools_del_servidor() -> None:
    llamadas: list[str] = []
    llm = LlmGuionizado(
        _pide("ofertas", '{"expediente": "20/2026"}'),
        lambda p: {"content": f"RESPUESTA: {p['messages'][-1]['content'][0]}"},
    )
    async with Client(_servidor(llamadas)) as mcp:
        filas = await ev.evaluar(llm, ev_modelo(), mcp, [("¿Cuántas?", "4")])
    assert filas == [{"pregunta": "¿Cuántas?", "esperada": "4", "respuesta": "4", "acierto": True}]
    assert llamadas == ["20/2026"]
    resultado = llm.peticiones[1]["messages"][-1]
    assert resultado["role"] == "tool" and "resultado cortado" in resultado["content"]
    # Sin esto el modelo del producto se gasta los tokens razonando (`llm/client.py`).
    assert llm.peticiones[0]["extra_body"] == {"chat_template_kwargs": {"thinking": False}}


async def test_la_tool_de_clientes_ni_se_ofrece_ni_se_ejecuta() -> None:
    llamadas: list[str] = []
    llm = LlmGuionizado(
        _pide("consultar_sql_clientes", '{"sql": "SELECT 1"}'),
        _pide("ofertas", "{mal"),
        _pide("ofertas", "[1]"),
        _dice("RESPUESTA: nada"),
    )
    async with Client(_servidor(llamadas)) as mcp:
        await ev.evaluar(llm, ev_modelo(), mcp, [("¿?", "4")])
    assert [t["function"]["name"] for t in llm.peticiones[0]["tools"]] == ["ofertas"]
    assert llamadas == []
    vueltas = [m["content"] for m in llm.peticiones[-1]["messages"] if m["role"] == "tool"]
    assert ["no existe" in vueltas[0], "JSON" in vueltas[1], "objeto" in vueltas[2]] == [True] * 3


async def test_una_pregunta_que_no_se_pudo_hacer_no_corta_las_demas() -> None:
    llm = LlmGuionizado(_se_cae, _dice("RESPUESTA: 4"))
    async with Client(_servidor([])) as mcp:
        filas = await ev.evaluar(llm, ev_modelo(), mcp, [("a", "4"), ("b", "4")])
    assert "429" in filas[0]["error"] and not filas[0]["acierto"]
    assert filas[1]["acierto"]


async def test_un_modelo_que_no_para_de_pedir_tools_se_corta() -> None:
    llm = LlmGuionizado(*[_pide("ofertas", '{"expediente": "x"}')] * ev.MAX_VUELTAS)
    async with Client(_servidor([])) as mcp:
        filas = await ev.evaluar(llm, ev_modelo(), mcp, [("a", "4")])
    assert "vueltas" in filas[0]["error"]


def ev_modelo() -> str:
    from llm.client import DEFAULT_MODEL

    return DEFAULT_MODEL


# -- los modelos con los que se conectan los clientes --------------------------


async def test_a_openai_no_se_le_mandan_los_parametros_de_nvidia() -> None:
    llm = LlmGuionizado(_dice("RESPUESTA: 4"))
    async with Client(_servidor([])) as mcp:
        (fila,) = await ev.evaluar(llm, "gpt-6-luna", mcp, [("¿Cuántas?", "4")])
    assert fila["acierto"]
    # Los suyos que razonan rechazan `max_tokens` y la temperatura (`openai_provider`).
    assert not {"max_tokens", "temperature", "extra_body"} & llm.peticiones[0].keys()
    assert llm.peticiones[0]["max_completion_tokens"] > ev.MAX_TOKENS


class ClaudeGuionizado:
    """Doble del cliente ``anthropic``: cada paso es ``(stop_reason, bloques)``."""

    def __init__(self, *pasos: tuple[str, list[SimpleNamespace]]) -> None:
        self._pasos = list(pasos)
        self.peticiones: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **peticion: Any) -> Any:
        self.peticiones.append({**peticion, "messages": list(peticion["messages"])})
        motivo, bloques = self._pasos.pop(0)
        return SimpleNamespace(stop_reason=motivo, content=bloques)


def _usa(id_: str, nombre: str, **argumentos: str) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id_, name=nombre, input=argumentos)


async def test_claude_responde_usando_las_tools_del_servidor() -> None:
    llamadas: list[str] = []
    pide = [
        SimpleNamespace(type="thinking", thinking="", signature="f"),
        _usa("t1", "ofertas", expediente="20/2026"),
        _usa("t2", "consultar_sql_clientes", sql="SELECT 1"),
    ]
    llm = ClaudeGuionizado(
        ("tool_use", pide),
        ("end_turn", [SimpleNamespace(type="text", text="Son cuatro.\nRESPUESTA: 4")]),
    )
    async with Client(_servidor(llamadas)) as mcp:
        (fila,) = await ev.evaluar(llm, "claude-haiku-5-5", mcp, [("¿Cuántas?", "4")])
    assert fila["acierto"] and llamadas == ["20/2026"]

    primera, segunda = llm.peticiones
    assert [t["name"] for t in primera["tools"]] == ["ofertas"]
    assert primera["tools"][0]["input_schema"]["required"] == ["expediente"]
    # Lo que dijo vuelve entero: la API rechaza un razonamiento quitado o cambiado.
    assert segunda["messages"][1] == {"role": "assistant", "content": pide}
    # Los resultados de una vuelta van juntos, en un solo mensaje.
    (ofertas, clientes) = segunda["messages"][2]["content"]
    assert (ofertas["tool_use_id"], clientes["tool_use_id"]) == ("t1", "t2")
    assert ofertas["content"].startswith("4 ofertas") and "no existe" in clientes["content"]


async def test_si_claude_se_niega_no_cuenta_como_que_el_servidor_empeoro() -> None:
    async with Client(_servidor([])) as mcp:
        (fila,) = await ev.evaluar(
            ClaudeGuionizado(("refusal", [])), "claude-haiku-5-5", mcp, [("a", "4")]
        )
    assert "se negó" in fila["error"]


def test_cada_modelo_va_a_su_proveedor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    monkeypatch.setenv("NVIDIA_API_KEY", "n")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    openai, nvidia = ev.cliente_llm("gpt-6-luna"), ev.cliente_llm(ev_modelo())
    assert (openai.api_key, openai.base_url.host) == ("o", "api.openai.com")
    assert (nvidia.api_key, nvidia.base_url.host) == ("n", "integrate.api.nvidia.com")


def test_un_modelo_de_nadie_se_dice_antes_de_empezar(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCP_TOKEN", "t")
    with pytest.raises(SystemExit):
        ev.main(["--model", "gemini"])
    assert "gemini" in capsys.readouterr().err


# -- la línea de comandos ----------------------------------------------------


def _fila(pregunta: str, acierto: bool, **extra: str) -> dict[str, Any]:
    return {"pregunta": pregunta, "esperada": "4", "acierto": acierto, **extra}


def _con_resultados(monkeypatch: pytest.MonkeyPatch, filas: list[dict[str, Any]]) -> None:
    async def _falso(url: str, token: str, modelo: str) -> list[dict[str, Any]]:
        assert token == "t"
        return filas

    monkeypatch.setenv("MCP_TOKEN", " t ")
    monkeypatch.setattr(ev, "_evaluar_desplegado", _falso)


def test_sin_token_no_se_llama_a_nadie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    assert ev.main([]) == 2


def test_sale_con_1_solo_si_falla_algo_que_antes_acertaba(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    antes = tmp_path / "antes.json"
    _con_resultados(monkeypatch, [_fila("a", True), _fila("b", True), _fila("c", False)])
    assert ev.main(["--salida", str(antes)]) == 0
    assert len(json.loads(antes.read_text("utf-8"))["resultados"]) == 3

    # «b» no se pudo preguntar: no dice nada del servidor.
    _con_resultados(
        monkeypatch, [_fila("a", True), _fila("b", False, error="429"), _fila("c", False)]
    )
    assert ev.main(["--contra", str(antes)]) == 0
    _con_resultados(monkeypatch, [_fila("a", False), _fila("b", True), _fila("c", True)])
    assert ev.main(["--contra", str(antes)]) == 1
    assert "Antes la acertaba: a" in capsys.readouterr().out


def test_si_no_se_pudo_hacer_ninguna_no_se_da_por_evaluado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_resultados(monkeypatch, [_fila("a", False, error="401")])
    assert ev.main([]) == 2
