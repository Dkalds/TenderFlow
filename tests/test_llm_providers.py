"""Los dos proveedores directos (``llm/providers/*.py``) contra un SDK falso.

Reciben ``(system, messages)`` ya montados; el montaje es de ``tests/test_llm_prompts.py``.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import llm.providers.anthropic_provider as anth
import llm.providers.openai_provider as oai
from llm.prompts import ChatMessage
from llm.providers import LLMAuthError, LLMModelUnavailableError

SYSTEM = "Eres un asistente experto en licitaciones."
MESSAGES: list[ChatMessage] = [{"role": "user", "content": "CONTEXTO:\n[EXP-001]\n\nPREGUNTA: q"}]
MULTI_TURN: list[ChatMessage] = [
    {"role": "user", "content": "primera pregunta"},
    {"role": "assistant", "content": "primera respuesta"},
    {"role": "user", "content": "¿y el plazo?"},
]


class _SDK:
    """El SDK de un proveedor: ``clase`` construye el cliente y ``crear`` abre el stream."""

    def __init__(self, nombre: str) -> None:
        self.nombre = nombre
        self.modulo = MagicMock()
        if nombre == "openai":
            self.provider: Any = oai
            self.clase = self.modulo.OpenAI
            self.crear = self.clase.return_value.chat.completions.create
        else:
            self.provider = anth
            self.clase = self.modulo.Anthropic
            self.crear = self.clase.return_value.messages.stream

    def responde(self, *textos: str, uso: tuple[int, int] | None = None) -> MagicMock:
        """Prepara la respuesta; ``uso`` es (entrada, salida) tal como lo reporta el SDK."""
        respuesta = MagicMock()
        if self.nombre == "openai":
            trozos = [MagicMock(choices=[MagicMock()]) for _ in textos]
            for trozo, texto in zip(trozos, textos, strict=True):
                trozo.choices[0].delta.content = texto
            if uso is not None:  # el uso llega en un último chunk sin ``choices``
                trozos.append(MagicMock(choices=[]))
                trozos[-1].usage.prompt_tokens, trozos[-1].usage.completion_tokens = uso
            self.fragmentos: Iterator[Any] = iter(trozos)
            respuesta.__iter__.return_value = self.fragmentos
            self.cierre = respuesta.close
        else:
            self.fragmentos = respuesta.text_stream = iter(textos)
            respuesta.__enter__.return_value = respuesta
            self.cierre = respuesta.__exit__
            if uso is not None:
                final = respuesta.get_final_message.return_value.usage
                final.input_tokens, final.output_tokens = uso
        self.crear.return_value = respuesta
        return respuesta

    def stream(
        self, messages: list[ChatMessage] = MESSAGES, api_key: str = "sk-fake", **opciones: Any
    ) -> Any:
        return self.provider.stream(SYSTEM, messages, "modelo-x", api_key, **opciones)


@pytest.fixture(params=["openai", "anthropic"])
def sdk(request: pytest.FixtureRequest) -> Iterator[_SDK]:
    falso = _SDK(request.param)
    with patch.dict("sys.modules", {falso.nombre: falso.modulo}), patch("time.sleep"):
        yield falso


def test_devuelve_los_fragmentos_con_texto_y_el_uso_que_reporta_el_sdk(sdk: _SDK) -> None:
    sdk.responde("Hello", "", " world", uso=(42, 18))
    usage: dict[str, int] = {}

    assert list(sdk.stream(usage_sink=usage)) == ["Hello", " world"]
    assert usage == {"input_tokens": 42, "output_tokens": 18, "source": 0}


@pytest.mark.parametrize("sdk", ["openai"], indirect=True)
def test_sin_chunk_de_uso_se_estima_a_cuatro_caracteres_por_token(sdk: _SDK) -> None:
    sdk.responde("abcd")
    usage: dict[str, int] = {}

    assert list(sdk.stream(usage_sink=usage)) == ["abcd"]
    entrada = (len(SYSTEM) + len(MESSAGES[0]["content"])) // 4
    assert usage == {"input_tokens": entrada, "output_tokens": 1, "source": 1}


@pytest.mark.parametrize(
    ("sdk", "esperado"),
    [
        ("openai", {"messages": [{"role": "system", "content": SYSTEM}, *MULTI_TURN]}),
        ("anthropic", {"system": SYSTEM, "messages": MULTI_TURN}),
    ],
    indirect=["sdk"],
    ids=["openai", "anthropic"],
)
def test_envia_el_system_el_historial_y_max_tokens(sdk: _SDK, esperado: dict[str, Any]) -> None:
    sdk.responde("ok", uso=(1, 1))

    assert list(sdk.stream(MULTI_TURN, max_tokens=1500)) == ["ok"]
    enviado = sdk.crear.call_args.kwargs
    assert enviado == {**enviado, **esperado, "max_tokens": 1500}


def test_sin_api_key_no_emite_nada_ni_crea_cliente(sdk: _SDK) -> None:
    assert list(sdk.stream(api_key="")) == []
    sdk.clase.assert_not_called()


def test_sin_el_paquete_instalado_no_emite_nada(sdk: _SDK) -> None:
    with patch.dict("sys.modules", {sdk.nombre: None}):
        assert list(sdk.stream()) == []


# ── Errores y reintentos ──────────────────────────────────────────────────────


class _HTTPStatusError(Exception):
    """Imita los errores de estado de los SDK: solo importa ``status_code``."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


@pytest.mark.parametrize("punto", ["clase", "crear"])
def test_un_error_no_recuperable_no_se_reintenta(sdk: _SDK, punto: str) -> None:
    llamada = getattr(sdk, punto)
    llamada.side_effect = ValueError("invalid model")

    assert list(sdk.stream()) == []
    assert llamada.call_count == 1


@pytest.mark.parametrize(
    ("sdk", "opciones"),
    [
        ("openai", {}),
        ("openai", {"base_url": "https://integrate.api.nvidia.com/v1"}),
        ("anthropic", {}),
    ],
    indirect=["sdk"],
    ids=["openai", "nvidia", "anthropic"],
)
def test_un_corte_de_red_son_tres_intentos_y_el_sdk_no_reintenta_por_dentro(
    sdk: _SDK, opciones: dict[str, Any]
) -> None:
    """Con el ``max_retries=2`` del SDK, cada intento serían hasta 3 peticiones de 30 s."""
    sdk.crear.side_effect = ConnectionError("network unreachable")

    assert list(sdk.stream(**opciones)) == []
    assert sdk.crear.call_count == 3
    clientes = [c.kwargs for c in sdk.clase.call_args_list]
    assert [c["max_retries"] for c in clientes] == [0, 0, 0]
    assert all(c["timeout"] == sdk.provider._REQUEST_TIMEOUT for c in clientes)
    assert all(c.get("base_url") == opciones.get("base_url") for c in clientes)


@pytest.mark.parametrize(
    ("status_code", "error"),
    [
        (401, LLMAuthError),
        (403, LLMAuthError),
        (404, LLMModelUnavailableError),
        (410, LLMModelUnavailableError),
    ],
)
def test_key_rechazada_o_modelo_retirado_lanzan_sin_reintentar(
    sdk: _SDK, status_code: int, error: Any
) -> None:
    """Reintentar no los arregla, y un stream vacío escondería la causa."""
    sdk.crear.side_effect = _HTTPStatusError(status_code)

    with pytest.raises(error, match="modelo-x") as info:
        list(sdk.stream())

    assert sdk.crear.call_count == 1
    assert info.value.status_code == status_code


def test_openai_sdk_timeout_is_one_http_request_per_attempt() -> None:
    """Con el SDK real, un timeout persistente son 3 peticiones HTTP, no 9.

    Si una versión futura del SDK renombra o ignora ``max_retries``, el SDK falso
    de arriba no lo detecta y este sí.
    """
    openai = pytest.importorskip("openai")
    import httpx2 as httpx

    seen: list[httpx.Request] = []

    def _always_timeout(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ReadTimeout("timed out", request=request)

    real_client_cls = openai.OpenAI

    def _client_with_mock_transport(**kwargs: Any) -> Any:
        transport = httpx.MockTransport(_always_timeout)
        return real_client_cls(**kwargs, http_client=httpx.Client(transport=transport))

    with patch.object(openai, "OpenAI", _client_with_mock_transport), patch("time.sleep"):
        assert list(oai.stream(SYSTEM, MESSAGES, "gpt-4o", "sk-fake-key")) == []

    assert len(seen) == 3


@pytest.mark.parametrize("provider", [oai, anth], ids=["openai", "anthropic"])
def test_http_408_is_retryable(provider: Any) -> None:
    """Los SDK no tienen subclase para el 408: solo se reconoce por el código."""
    assert provider._is_retryable(_HTTPStatusError(408))


# ── Señal de parada: `/ask` la activa al vencer su timeout o irse el cliente ──


def test_no_retry_after_stop(sdk: _SDK) -> None:
    """La parada llega durante un intento que falla: no hay un segundo intento."""
    stop = threading.Event()

    def falla_tras_la_parada(*_args: object, **_kwargs: object) -> None:
        stop.set()
        raise ConnectionError("read timeout")

    sdk.crear.side_effect = falla_tras_la_parada

    assert list(sdk.stream(stop=stop)) == []
    assert sdk.crear.call_count == 1


def test_stop_already_set_makes_no_request(sdk: _SDK) -> None:
    stop = threading.Event()
    stop.set()

    assert list(sdk.stream(stop=stop)) == []
    sdk.crear.assert_not_called()


class _ParadaDuranteLaEspera(threading.Event):
    """Señal que se activa cuando alguien la espera; apunta con qué plazo."""

    def __init__(self) -> None:
        super().__init__()
        self.esperas: list[float | None] = []

    def wait(self, timeout: float | None = None) -> bool:
        self.esperas.append(timeout)
        self.set()
        return super().wait(timeout)


def test_backoff_is_cut_short_by_stop(sdk: _SDK) -> None:
    """El backoff se espera SOBRE la señal: un ``sleep`` ciego no lo despertaría la parada."""
    stop = _ParadaDuranteLaEspera()
    sdk.crear.side_effect = ConnectionError("network unreachable")
    sleep_ciego = AssertionError("con señal de parada, el backoff no puede ser un sleep")

    with patch("time.sleep", side_effect=sleep_ciego):
        assert list(sdk.stream(stop=stop)) == []

    assert sdk.crear.call_count == 1
    assert stop.esperas == [1]


def test_cerrar_a_mitad_cierra_la_respuesta_http_y_estima_el_uso(sdk: _SDK) -> None:
    """El SDK reporta el uso al final: sin estimarlo, lo ya facturado no llegaría al presupuesto."""
    respuesta = sdk.responde("Hola mundo ", "sin ", "leer")
    usage: dict[str, int] = {}

    gen = sdk.stream(usage_sink=usage)
    assert next(gen) == "Hola mundo "
    gen.close()

    sdk.cierre.assert_called_once()
    assert len(list(sdk.fragmentos)) == 2, "siguió leyendo tras el cierre"
    respuesta.get_final_message.assert_not_called()
    assert usage == {
        "input_tokens": (len(SYSTEM) + len(MESSAGES[0]["content"])) // 4,
        "output_tokens": len("Hola mundo ") // 4,
        "source": 1,
    }
