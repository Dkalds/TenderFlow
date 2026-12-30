"""``llm.herramientas``: el modelo elige una herramienta, con plazo y presupuesto."""

from __future__ import annotations

import json
import logging
import sys
import time
from types import SimpleNamespace
from typing import Any

import openai
import pytest

from llm import client as llm_client
from llm.budget import LLMBudgetExceeded
from llm.herramientas import Eleccion, Herramienta, SinEleccion, elegir_herramienta
from llm.providers import openai_provider

FRASE = "contratos de zapatillas verdes"
SUPER, LIGHTNING = (m for m in llm_client.FALLBACK_MODELS if m.startswith("nvidia/"))
BUSCAR = Herramienta("buscar", "Busca contratos", {"type": "object", "properties": {}})


class _ErrorHTTP(Exception):
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code} al procesar «{FRASE}»")


def _respuesta(nombre: str | None = "buscar", argumentos: str = "{}") -> SimpleNamespace:
    llamadas = [
        SimpleNamespace(
            type="function", function=SimpleNamespace(name=nombre, arguments=argumentos)
        )
    ]
    mensaje = SimpleNamespace(content=FRASE, tool_calls=llamadas if nombre else None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=mensaje)],
        usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=500),
    )


class _Guardia:
    def __init__(self) -> None:
        self.gastado: list[float] = []
        self.agotado = False

    def check(self) -> None:
        if self.agotado:
            raise LLMBudgetExceeded("daily", 1.0, 1.0)

    def record(self, coste: float) -> None:
        self.gastado.append(coste)


@pytest.fixture
def guardia(monkeypatch: pytest.MonkeyPatch) -> _Guardia:
    g = _Guardia()
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: g)
    return g


class _Sdk:
    """``OpenAI`` de mentira: contesta lo que haya en ``cola``, por orden."""

    def __init__(self) -> None:
        self.cola: list[SimpleNamespace | Exception] = []
        self.clientes: list[dict[str, Any]] = []
        self.peticiones: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> SimpleNamespace:
        self.clientes.append(kwargs)
        return SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
        )

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.peticiones.append(kwargs)
        siguiente = self.cola.pop(0)
        if isinstance(siguiente, Exception):
            raise siguiente
        return siguiente


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch, guardia: _Guardia) -> _Sdk:
    falso = _Sdk()
    monkeypatch.setattr(openai, "OpenAI", falso)
    monkeypatch.setattr(openai_provider, "backoff_wait", lambda *_: None)
    monkeypatch.setenv("NVIDIA_API_KEY", "clave-de-mentira")
    monkeypatch.setenv("OPENAI_API_KEY", "otra-de-mentira")
    return falso


def _elegir(
    plazo_s: float = 20, *, razonar: bool = False, tope_peticion_s: float | None = None
) -> Eleccion:
    mensajes = [{"role": "user", "content": FRASE}]
    return elegir_herramienta(
        "Eres…",
        mensajes,  # type: ignore[arg-type]  # literal de TypedDict
        [BUSCAR],
        plazo_s=plazo_s,
        razonar=razonar,
        tope_peticion_s=tope_peticion_s,
    )


@pytest.mark.parametrize("razonar", [False, True])
def test_devuelve_la_eleccion_y_razona_si_se_pide(sdk: _Sdk, razonar: bool) -> None:
    sdk.cola = [_respuesta(argumentos='{"baja_min": 20}')]
    assert _elegir(razonar=razonar) == Eleccion("buscar", {"baja_min": 20})
    [peticion] = sdk.peticiones
    assert peticion["model"] == SUPER
    assert peticion["temperature"] == 0
    assert peticion["tool_choice"] == "auto"
    assert peticion["extra_body"] == {"chat_template_kwargs": {"thinking": razonar}}
    assert peticion["messages"] == [
        {"role": "system", "content": "Eres…"},
        {"role": "user", "content": FRASE},
    ]
    assert peticion["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "buscar",
                "description": "Busca contratos",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    [cliente] = sdk.clientes
    assert cliente["max_retries"] == 0
    assert cliente["base_url"] == llm_client._NVIDIA_BASE_URL
    assert 19 < cliente["timeout"] <= 20


@pytest.mark.parametrize(
    ("respuesta", "motivo"),
    [
        (_respuesta(nombre=None), "sin_herramienta"),
        (SimpleNamespace(choices=[], usage=None), "sin_herramienta"),
        (_respuesta(nombre="borrar"), "herramienta_desconocida"),
        (_respuesta(argumentos='{"baja_min": '), "argumentos"),
        (_respuesta(argumentos="[1]"), "argumentos"),
    ],
)
def test_sin_eleccion_valida(sdk: _Sdk, respuesta: SimpleNamespace, motivo: str) -> None:
    sdk.cola = [respuesta]
    with pytest.raises(SinEleccion) as e:
        _elegir()
    assert e.value.motivo == motivo
    assert len(sdk.peticiones) == 1


def test_reintenta_dentro_del_plazo(sdk: _Sdk) -> None:
    sdk.cola = [_ErrorHTTP(429), _respuesta()]
    assert _elegir().nombre == "buscar"
    assert [p["model"] for p in sdk.peticiones] == [SUPER, SUPER]


def test_una_peticion_muda_se_corta_y_se_repite_sin_esperar(
    sdk: _Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NVIDIA deja a veces una petición sin contestar; otra nueva suele contestar en 1 s. El
    tope crece por si va lento y no mudo. Las mudas no alargan la espera de un rechazo."""
    reloj, esperas = [1000.0], []
    monkeypatch.setattr(time, "monotonic", lambda: reloj[0])
    monkeypatch.setattr(openai_provider, "backoff_wait", lambda s, _: esperas.append(s))
    guion = ["muda", "muda", _ErrorHTTP(429), _respuesta()]

    def create(**_: Any) -> SimpleNamespace:
        paso = guion.pop(0)
        if paso == "muda":
            reloj[0] += sdk.clientes[-1]["timeout"]
            raise TimeoutError
        if isinstance(paso, Exception):
            raise paso
        assert isinstance(paso, SimpleNamespace)
        return paso

    monkeypatch.setattr(sdk, "create", create)
    assert _elegir(tope_peticion_s=4).nombre == "buscar"
    assert [c["timeout"] for c in sdk.clientes] == [4, 8, 8, 8]
    assert esperas == [1]


def test_un_rechazo_por_ritmo_espera_cada_vez_mas(
    sdk: _Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj, esperas = [1000.0], []
    monkeypatch.setattr(time, "monotonic", lambda: reloj[0])

    def espera(segundos: float, _: object) -> None:
        esperas.append(segundos)
        reloj[0] += segundos

    monkeypatch.setattr(openai_provider, "backoff_wait", espera)
    sdk.cola = [_ErrorHTTP(429)] * 9
    with pytest.raises(SinEleccion) as e:
        _elegir(tope_peticion_s=4)
    assert e.value.motivo == "plazo"
    assert esperas == [1, 2, 4, 8]


def test_con_el_plazo_agotado_no_abre_otro_intento(
    sdk: _Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: reloj[0])

    def tarda(**kwargs: Any) -> SimpleNamespace:
        sdk.peticiones.append(kwargs)
        reloj[0] += 19.9
        raise TimeoutError

    monkeypatch.setattr(sdk, "create", tarda)
    with pytest.raises(SinEleccion) as e:
        _elegir(plazo_s=20)
    assert e.value.motivo == "plazo"
    assert len(sdk.peticiones) == 1


def test_modelo_retirado_pasa_al_siguiente_del_mismo_proveedor(sdk: _Sdk) -> None:
    sdk.cola = [_ErrorHTTP(410), _respuesta()]
    assert _elegir().nombre == "buscar"
    sdk.cola = [_ErrorHTTP(410), _ErrorHTTP(404)]
    with pytest.raises(SinEleccion) as e:
        _elegir()
    assert e.value.motivo == "proveedor"
    assert [p["model"] for p in sdk.peticiones] == [SUPER, LIGHTNING] * 2


@pytest.mark.parametrize("codigo", [400, 401])
def test_fallo_que_no_se_reintenta(sdk: _Sdk, codigo: int) -> None:
    sdk.cola = [_ErrorHTTP(codigo)]
    with pytest.raises(SinEleccion) as e:
        _elegir()
    assert e.value.motivo == "proveedor"


@pytest.mark.parametrize(
    "rara",
    [
        "<html>pasarela</html>",
        SimpleNamespace(choices=[SimpleNamespace(message=None)], usage=None),
    ],
)
def test_respuesta_que_no_se_entiende(sdk: _Sdk, rara: Any) -> None:
    sdk.cola = [rara]
    with pytest.raises(SinEleccion) as e:
        _elegir()
    assert e.value.motivo == "proveedor"


def test_se_le_puede_pedir_a_un_modelo_concreto(sdk: _Sdk) -> None:
    laguna = "poolside/laguna-xs-2.1"
    sdk.cola = [_respuesta()]
    elegir_herramienta("Eres…", [], [BUSCAR], plazo_s=20, razonar=True, modelo=laguna)
    [peticion] = sdk.peticiones
    assert peticion["model"] == laguna
    assert peticion["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}


def test_sin_clave_no_llama(sdk: _Sdk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NVIDIA_API_KEY")
    with pytest.raises(SinEleccion):
        _elegir()
    assert sdk.peticiones == []


def test_presupuesto_agotado_no_llama(sdk: _Sdk, guardia: _Guardia) -> None:
    guardia.agotado = True
    with pytest.raises(LLMBudgetExceeded):
        _elegir()
    assert sdk.peticiones == []


def test_los_tokens_llegan_al_presupuesto(sdk: _Sdk, guardia: _Guardia) -> None:
    sdk.cola = [_respuesta(nombre=None)]
    with pytest.raises(SinEleccion):
        _elegir()
    entrada, salida = llm_client._PRICE_PER_MTOK[SUPER]
    assert guardia.gastado == [pytest.approx((1000 * entrada + 500 * salida) / 1_000_000)]


def test_se_anota_fuera_de_la_excepcion(sdk: _Sdk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con una en curso, ``logging`` la vuelca, frase incluida, si un handler falla."""
    en_curso: list[object] = []
    for nivel in ("warning", "error"):
        monkeypatch.setattr(
            openai_provider.log, nivel, lambda *_, **__: en_curso.append(sys.exc_info()[0])
        )
    sdk.cola = [_ErrorHTTP(429), _ErrorHTTP(410), _ErrorHTTP(401)]
    with pytest.raises(SinEleccion):
        _elegir()
    assert en_curso == [None] * 3


def test_la_frase_no_llega_a_los_logs(
    sdk: _Sdk, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    for cola in (
        [_ErrorHTTP(429), _ErrorHTTP(410), _ErrorHTTP(401)],
        [_ErrorHTTP(400)],
        [_respuesta(argumentos=json.dumps(FRASE))],
    ):
        sdk.cola = list(cola)
        with pytest.raises(SinEleccion) as e:
            _elegir()
        assert FRASE not in str(e.value)
        assert e.value.__cause__ is None
    salida = capsys.readouterr()
    assert FRASE not in caplog.text + salida.out + salida.err
