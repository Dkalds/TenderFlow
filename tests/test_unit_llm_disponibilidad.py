"""``modelo_servido``: un modelo retirado se releva; una caída pasajera, no."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest

from llm import disponibilidad
from llm.client import DEFAULT_MODEL, FALLBACK_MODELS
from llm.disponibilidad import Sondeo, anotar_respuesta, modelo_servido


@pytest.fixture
def sondeos(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Sondeo]], list[str]]:
    """Fija qué contesta cada modelo y devuelve a cuáles se ha preguntado."""
    monkeypatch.setattr(disponibilidad, "_sondeos", {})
    monkeypatch.setattr(disponibilidad, "_vacias_seguidas", {})
    monkeypatch.setattr("llm.client.provider_key_available", lambda provider: provider == "nvidia")

    def _fijar(respuestas: dict[str, Sondeo]) -> list[str]:
        preguntados: list[str] = []

        def _sondear(model: str) -> Sondeo:
            preguntados.append(model)
            return respuestas.get(model, "ok")

        monkeypatch.setattr(disponibilidad, "sondear", _sondear)
        return preguntados

    return _fijar


def test_un_modelo_servido_se_usa_y_se_pregunta_una_vez(sondeos) -> None:
    preguntados = sondeos({})
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    assert preguntados == [DEFAULT_MODEL]


def test_un_modelo_retirado_pasa_al_siguiente_de_la_cadena(sondeos) -> None:
    """El caso del 2026-12-20: listado en el catálogo y con 404 en el chat."""
    sondeos({DEFAULT_MODEL: "unserved"})
    assert modelo_servido(DEFAULT_MODEL) == FALLBACK_MODELS[1]


def test_un_modelo_ya_quitado_del_catalogo_se_releva_sin_preguntarle(sondeos) -> None:
    """Un job encolado antes de retirarlo, o una variable de entorno vieja: el
    cliente lo rechaza con ``ValueError`` y el sondeo lo daba por caída pasajera."""
    preguntados = sondeos({})
    assert modelo_servido("nvidia/nemotron-3-ultra-550b-a55b") == DEFAULT_MODEL
    assert preguntados == [DEFAULT_MODEL]


@pytest.mark.parametrize("sondeo", ["inconclusive", "budget"])
def test_una_caida_pasajera_no_cambia_de_modelo(sondeos, sondeo: Sondeo) -> None:
    sondeos({DEFAULT_MODEL: sondeo})
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL


def test_tres_respuestas_vacias_seguidas_pasan_al_siguiente(sondeos) -> None:
    """Del 17 al 20-12-2026: 77 fichas fallidas con el siguiente disponible."""
    sondeos({DEFAULT_MODEL: "inconclusive"})
    for _ in range(2):
        anotar_respuesta(DEFAULT_MODEL, vacia=True)
        assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    anotar_respuesta(DEFAULT_MODEL, vacia=True)
    assert modelo_servido(DEFAULT_MODEL) == FALLBACK_MODELS[1]


def test_las_vacias_que_coinciden_cuentan_como_una(sondeos) -> None:
    """Cuatro fichas a la vez en un corte de segundos no son cuatro noches caído."""
    sondeos({})
    empezaron = time.monotonic()
    for _ in range(4):
        anotar_respuesta(DEFAULT_MODEL, vacia=True, desde=empezaron)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    for _ in range(2):
        anotar_respuesta(DEFAULT_MODEL, vacia=True, desde=time.monotonic())
    assert modelo_servido(DEFAULT_MODEL) == FALLBACK_MODELS[1]


def test_una_respuesta_con_texto_pone_la_cuenta_a_cero(sondeos) -> None:
    sondeos({})
    for vacia in (True, True, False, True, True):
        anotar_respuesta(DEFAULT_MODEL, vacia=vacia)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL


def test_el_modelo_saturado_vuelve_cuando_caduca_el_sondeo(
    sondeos, monkeypatch: pytest.MonkeyPatch
) -> None:
    sondeos({DEFAULT_MODEL: "ok"})
    for _ in range(3):
        anotar_respuesta(DEFAULT_MODEL, vacia=True)
    assert modelo_servido(DEFAULT_MODEL) == FALLBACK_MODELS[1]
    monkeypatch.setattr(disponibilidad, "_TTL_SEGUNDOS", 0.0)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL


def test_sin_relevo_devuelve_el_pedido(sondeos) -> None:
    """Todos los NIM retirados y ninguna otra key: el error lo da la llamada real."""
    sondeos(dict.fromkeys(FALLBACK_MODELS, "unserved"))
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL


def test_el_relevo_nunca_sale_de_nvidia(sondeos, monkeypatch: pytest.MonkeyPatch) -> None:
    """Aunque un día haya clave de OpenAI o de Anthropic."""
    preguntados = sondeos(dict.fromkeys(FALLBACK_MODELS[:2], "unserved"))
    monkeypatch.setattr("llm.client.provider_key_available", lambda provider: True)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    assert preguntados == FALLBACK_MODELS[:2]


def test_sin_key_no_se_pregunta_nada(sondeos, monkeypatch: pytest.MonkeyPatch) -> None:
    preguntados = sondeos({})
    monkeypatch.setattr("llm.client.provider_key_available", lambda provider: False)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    assert preguntados == []
