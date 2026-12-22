"""``modelo_servido``: un modelo retirado se releva; una caída pasajera, no."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from llm import disponibilidad
from llm.client import DEFAULT_MODEL, FALLBACK_MODELS
from llm.disponibilidad import Sondeo, modelo_servido


@pytest.fixture
def sondeos(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Sondeo]], list[str]]:
    """Fija qué contesta cada modelo y devuelve a cuáles se ha preguntado."""
    monkeypatch.setattr(disponibilidad, "_sondeos", {})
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


def test_sin_relevo_devuelve_el_pedido(sondeos) -> None:
    """Todos los NIM retirados y ninguna otra key: el error lo da la llamada real."""
    sondeos(dict.fromkeys(FALLBACK_MODELS, "unserved"))
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL


def test_sin_key_no_se_pregunta_nada(sondeos, monkeypatch: pytest.MonkeyPatch) -> None:
    preguntados = sondeos({})
    monkeypatch.setattr("llm.client.provider_key_available", lambda provider: False)
    assert modelo_servido(DEFAULT_MODEL) == DEFAULT_MODEL
    assert preguntados == []
