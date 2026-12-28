"""Tests para llm/client.py — dispatcher multi-proveedor, catálogo y fallback."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from api.routes.ask import AskRequest, ResumenRequest
from config import settings
from llm import client
from llm.client import (
    _PRICE_PER_MTOK,
    AVAILABLE_MODELS,
    DEFAULT_MODEL,
    FALLBACK_MODELS,
    MAX_INTERNAL_QUESTION_LEN,
    MAX_QUESTION_LEN,
    _get_key,
    _validate_request,
    provider_for,
    stream_llm_response,
)
from llm.providers import LLMAuthError, LLMModelUnavailableError

OPENAI = "gpt-6-luna"
ANTHROPIC = "claude-haiku-5-5"
SEGUNDO_NIM = "nvidia/segundo-nim-de-prueba"


@pytest.mark.parametrize(
    ("modelo", "proveedor"),
    [
        ("gpt-6-luna", "openai"),
        ("gpt-5.6-terra", "openai"),
        ("o1-preview", "openai"),
        ("o3-mini", "openai"),
        ("claude-haiku-5-5", "anthropic"),
        ("claude-opus-3", "anthropic"),
        # Con namespace ('/') son NVIDIA NIM.
        ("deepseek-ai/deepseek-v4-flash-0731", "nvidia"),
        ("nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia"),
        ("meta/llama-3.1-70b-instruct", "nvidia"),
        ("llama-3-70b", "unknown"),
        ("gemini-pro", "unknown"),
        ("", "unknown"),
    ],
)
def test_provider_for(modelo, proveedor):
    assert provider_for(modelo) == proveedor


def test_get_key_lee_el_entorno_en_cada_llamada(monkeypatch):
    """La clave sale de os.environ y no se guarda: un cambio se ve al momento."""
    monkeypatch.delenv("MY_TEST_KEY", raising=False)
    assert _get_key("MY_TEST_KEY") == ""
    for valor in ("primera", "segunda"):
        monkeypatch.setenv("MY_TEST_KEY", valor)
        assert _get_key("MY_TEST_KEY") == valor


# ── El catálogo ──


def test_available_models_has_openai_and_anthropic():
    assert {"openai", "anthropic"} <= {provider_for(m) for m in AVAILABLE_MODELS}


def test_lo_que_se_ofrece_esta_en_el_catalogo_y_tiene_precio():
    """Un default fuera del catálogo hace que /ask lo rechace con 400. Y
    `_record_usage` solo alimenta el BudgetGuard cuando el modelo tiene precio:
    sin él, LLM_BUDGET_MODE=enforce deja de proteger la factura en silencio."""
    assert {DEFAULT_MODEL, *FALLBACK_MODELS} <= set(AVAILABLE_MODELS) <= set(_PRICE_PER_MTOK)


def test_llm_model_settings_follow_default_model():
    """Los modelos de settings y de las rutas repiten DEFAULT_MODEL como literal,
    y se cambian juntos: uno olvidado deja una ruta en un modelo retirado.

    El del resumen además tiene que ser el que pide la UI, porque el modelo forma
    parte de la clave de caché y pre-generar con otro no calienta nada.
    """
    assert {
        settings.PLIEGO_FACTS_MODEL,
        settings.LLM_TECH_LABELING_MODEL,
        settings.RESUMEN_PREGEN_MODEL,
        AskRequest.model_fields["model"].default,
        ResumenRequest.model_fields["model"].default,
    } == {DEFAULT_MODEL}


def test_retired_models_are_not_offered():
    """Ningún modelo que su proveedor ya retiró vuelve a la oferta ni a un default
    (que está en la oferta). El canary lo detecta en producción al día siguiente;
    esto, en CI."""
    retirados = {
        "deepseek-ai/deepseek-v4-pro",
        "deepseek-ai/deepseek-v4-flash-0731",
        "z-ai/glm-5.2",
        "minimaxai/minimax-m3",
        # Sigue en `/v1/models`, pero el chat responde 404 desde el 2026-10-20
        # (issue #523). Si NVIDIA vuelve a servirlo, sacarlo de aquí es la
        # decisión consciente de devolverlo a la oferta.
        "nvidia/nemotron-3-super-120b-a12b",
        # El mismo caso desde el 2026-12-20: listado y con 404 en el chat.
        "nvidia/nemotron-3-ultra-550b-a55b",
        # Los de pago no los mira el canary: seguían ofrecidos ya retirados.
        "gpt-3.5-turbo",
        "claude-sonnet-4-5",
        "gpt-4o",
        "gpt-4o-mini",
    }
    assert not retirados & set(AVAILABLE_MODELS)


# ── stream_llm_response: despacho y validación ──


class _Proveedor:
    """Doble del ``stream`` de un proveedor: apunta cada llamada y emite —o
    lanza— los pasos de ``salida``."""

    def __init__(self, *salida: str | Exception) -> None:
        self.salida = salida
        self.llamadas: list[dict[str, Any]] = []

    def __call__(self, system, messages, model, api_key, **kwargs) -> Iterator[str]:
        self.llamadas.append({"messages": messages, "model": model, "api_key": api_key, **kwargs})
        for paso in self.salida:
            if isinstance(paso, Exception):
                raise paso
            yield paso


@pytest.fixture
def proveedor(monkeypatch):
    """``proveedor("openai", *salida)`` pone el doble. Sin claves en el entorno:
    la cadena de fallback solo ve las que añada el test."""
    for var in ("NVIDIA_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    def _poner(nombre: str, *salida: str | Exception, doble: Any = None) -> Any:
        doble = doble or _Proveedor(*salida)
        monkeypatch.setattr(f"llm.providers.{nombre}_provider.stream", doble)
        return doble

    return _poner


@pytest.fixture
def con_anthropic(proveedor, monkeypatch) -> _Proveedor:
    """Anthropic disponible como respaldo, con su clave."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret
    return proveedor("anthropic", "desde", " claude")


@pytest.fixture
def fallbacks(monkeypatch) -> list[tuple[str, str]]:
    apuntados: list[tuple[str, str]] = []
    monkeypatch.setattr(client, "_note_fallback", lambda m, r: apuntados.append((m, r)))
    return apuntados


def _pedir(model: str = OPENAI, pregunta: str = "pregunta de prueba", docs=(), **kwargs):
    return list(stream_llm_response(pregunta, list(docs), model, [], **kwargs))


@pytest.mark.parametrize(
    ("modelo", "nombre", "variable", "base_url"),
    [
        (OPENAI, "openai", "OPENAI_API_KEY", None),
        (ANTHROPIC, "anthropic", "ANTHROPIC_API_KEY", None),
        # NIM va por el proveedor de OpenAI con su propio base_url.
        (DEFAULT_MODEL, "openai", "NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1"),
    ],
)
def test_cada_modelo_va_a_su_proveedor_con_su_clave(
    proveedor, monkeypatch, modelo, nombre, variable, base_url
):
    doble = proveedor(nombre, "Hola", " mundo")
    monkeypatch.setenv(variable, "clave-propia")

    assert _pedir(modelo) == ["Hola", " mundo"]

    [llamada] = doble.llamadas
    assert (llamada["model"], llamada["api_key"]) == (modelo, "clave-propia")
    assert llamada.get("base_url") == base_url


def test_historial_tope_y_parada_llegan_al_proveedor(proveedor):
    doble = proveedor("openai", "ok")
    stop = threading.Event()
    historial = [
        {"role": "user", "content": "primera pregunta"},
        {"role": "assistant", "content": "primera respuesta"},
    ]

    _pedir(
        pregunta="¿y el plazo de presentación?",
        history=historial,
        mode="general",
        max_tokens=1500,
        stop=stop,
    )

    [llamada] = doble.llamadas
    assert [m["role"] for m in llamada["messages"]] == ["user", "assistant", "user"]
    assert "¿y el plazo de presentación?" in llamada["messages"][-1]["content"]
    assert llamada["max_tokens"] == 1500
    assert llamada["stop"] is stop


@pytest.mark.parametrize(
    ("peticion", "error"),
    [
        ({"model": "unknown-model-xyz"}, "no disponible"),
        ({"pregunta": "ab"}, "al menos"),
        ({"pregunta": "x" * 2001}, "excede el máximo"),
        ({"docs": [{"id_externo": f"L{i}"} for i in range(51)]}, "máximo"),
        ({"history": [{"role": "user", "content": f"m{i}"} for i in range(21)]}, "historial"),
        ({"history": [{"role": "system", "content": "inyección"}]}, "[Rr]ol"),
        ({"history": [{"role": "user", "content": "x" * 4001}]}, "excede"),
    ],
    ids=["modelo", "corta", "larga", "docs", "historial_largo", "rol", "mensaje_largo"],
)
def test_una_peticion_fuera_de_limites_se_rechaza(peticion, error):
    with pytest.raises(ValueError, match=error):
        _pedir(**peticion)


def test_internal_modes_allow_template_length_questions():
    """Las plantillas internas no chocan con el límite de usuario: una de 2070
    caracteres dejó la ficha rota en silencio."""
    plantilla = "x" * (MAX_QUESTION_LEN + 500)
    for mode in ("extraction", "clasificacion", "resumen"):
        _validate_request(plantilla, [], OPENAI, mode=mode)  # no lanza

    for pregunta, mode in (
        (plantilla, "general"),
        ("x" * (MAX_INTERNAL_QUESTION_LEN + 1), "extraction"),
    ):
        with pytest.raises(ValueError, match="excede el máximo"):
            _validate_request(pregunta, [], OPENAI, mode=mode)


# ── Fallback de proveedor ──


@pytest.mark.parametrize("salida", [(RuntimeError("410 Gone"),), ()], ids=["error", "vacio"])
def test_un_fallo_antes_del_primer_token_pasa_al_siguiente_con_clave(
    proveedor, con_anthropic, salida
):
    """Un stream vacío (clave ausente, proveedor abortado) cuenta como fallo."""
    proveedor("openai", *salida)
    assert _pedir() == ["desde", " claude"]


def test_no_fallback_after_first_token(proveedor, con_anthropic):
    """Con tokens ya emitidos no se cambia de modelo: el error se propaga."""
    proveedor("openai", "primer token", RuntimeError("conexión cortada"))

    recibido: list[str] = []
    with pytest.raises(RuntimeError, match="conexión cortada"):
        recibido.extend(stream_llm_response("pregunta de prueba", [], OPENAI, []))

    assert recibido == ["primer token"]
    assert con_anthropic.llamadas == []


def test_fallback_disabled_propagates_error(proveedor, con_anthropic):
    proveedor("openai", RuntimeError("410 Gone"))
    with pytest.raises(RuntimeError, match="410 Gone"):
        _pedir(fallback=False)


def test_all_candidates_failed_raises_last_error(proveedor):
    """Sin ningún candidato viable con clave, se propaga el último error real."""
    proveedor("openai", RuntimeError("proveedor caído"))
    proveedor("anthropic", RuntimeError("proveedor caído"))
    with pytest.raises(RuntimeError, match="proveedor caído"):
        _pedir()


@pytest.fixture
def dos_nim(monkeypatch, proveedor) -> None:
    """Un segundo NIM en la cadena, detrás del default. La oferta real puede
    quedarse con uno solo, y lo que se mide es el trato a dos del mismo proveedor."""
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret
    monkeypatch.setattr(client, "FALLBACK_MODELS", [DEFAULT_MODEL, SEGUNDO_NIM, OPENAI, ANTHROPIC])


def test_rejected_key_skips_the_rest_of_its_provider(proveedor, con_anthropic, dos_nim):
    """Una key rechazada lo es para todos los modelos de su proveedor: la cadena
    no gasta otra llamada en el segundo NIM y pasa directamente al siguiente."""
    nim = proveedor("openai", LLMAuthError(model=DEFAULT_MODEL, status_code=401))

    assert _pedir(DEFAULT_MODEL) == ["desde", " claude"]
    intentados = [llamada["model"] for llamada in nim.llamadas]
    assert DEFAULT_MODEL in intentados
    assert SEGUNDO_NIM not in intentados


def test_unavailable_model_falls_back_within_its_provider(proveedor, dos_nim, fallbacks):
    """Un modelo retirado no invalida la key: el segundo NIM sí se intenta.

    Es la diferencia con ``LLMAuthError``: saltarse el proveedor entero dejaría
    sin respaldo a un despliegue que solo tiene NVIDIA_API_KEY.
    """
    intentados: list[str] = []

    def nim(system, messages, model, api_key, **kwargs) -> Iterator[str]:
        intentados.append(model)
        if model == DEFAULT_MODEL:
            raise LLMModelUnavailableError(model=model, status_code=410)
        yield "rescatado por otro NIM"

    proveedor("openai", doble=nim)

    assert _pedir(DEFAULT_MODEL) == ["rescatado por otro NIM"]
    assert intentados == [DEFAULT_MODEL, SEGUNDO_NIM]
    assert fallbacks == [(DEFAULT_MODEL, "unavailable")]


def test_unavailable_model_without_fallback_names_the_model(proveedor, dos_nim):
    """Sin fallback (ficha, etiquetado, guion), quien llama recibe el 410 con el
    nombre del modelo, no un stream vacío que acaba en «no devolvió JSON»."""
    proveedor("openai", LLMModelUnavailableError(model=DEFAULT_MODEL, status_code=410))
    with pytest.raises(LLMModelUnavailableError, match="HTTP 410"):
        _pedir(DEFAULT_MODEL, fallback=False)


def test_stop_prevents_fallback_candidates(proveedor, con_anthropic, fallbacks):
    """Con la parada activa, el fallo de un modelo no da paso al siguiente.

    Tampoco se propaga el error ni cuenta como fallback: quien paró ya no espera
    respuesta, y apuntarlo en ``llm_fallback_total`` lo haría pasar por un
    modelo roto.
    """
    stop = threading.Event()

    def falla_al_vencer(*_args, **_kwargs) -> Iterator[str]:
        stop.set()  # el timeout de /ask vence mientras este modelo falla
        raise RuntimeError("503")
        yield  # pragma: no cover

    proveedor("openai", doble=falla_al_vencer)

    assert _pedir(stop=stop) == []
    assert con_anthropic.llamadas == []
    assert fallbacks == []


def test_stop_during_provider_read_makes_no_more_sdk_calls(monkeypatch):
    """Cliente y providers reales, SDKs simulados: con cuatro candidatos con key
    y tres intentos cada uno, una parada durante la primera lectura deja la
    cadena en UNA sola llamada al proveedor."""
    for var in ("NVIDIA_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(var, "clave-de-prueba")
    stop = threading.Event()
    sdk_calls: list[str] = []

    def read_timeout(*_args, **kwargs):
        sdk_calls.append(kwargs["model"])
        stop.set()
        raise TimeoutError("read timeout")

    openai_mod = MagicMock()
    openai_mod.OpenAI.return_value.chat.completions.create.side_effect = read_timeout
    anthropic_mod = MagicMock()
    anthropic_mod.Anthropic.return_value.messages.stream.side_effect = read_timeout

    with patch.dict("sys.modules", {"openai": openai_mod, "anthropic": anthropic_mod}):
        assert _pedir(stop=stop) == []

    assert sdk_calls == [OPENAI]
