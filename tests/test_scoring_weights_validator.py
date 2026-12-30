"""El validador que comparten las dos puertas de los pesos: settings global y perfil de usuario."""

from __future__ import annotations

import pytest

from config.scoring_weights import validate_scoring_weights

_VALIDOS = {
    "importe": 20,
    "plazo": 15,
    "competencia": 20,
    "margen": 20,
    "afinidad": 15,
    "senal_tecnica": 10,
}


@pytest.mark.parametrize(
    "pesos",
    [
        pytest.param(_VALIDOS, id="las seis dimensiones"),
        pytest.param(
            {"importe": 30, "plazo": 20, "competencia": 30, "margen": 20}, id="sin afinidad"
        ),
        # Los perfiles guardados antes de la dimensión no se invalidan al desplegar.
        pytest.param(
            {"importe": 25, "plazo": 15, "competencia": 25, "margen": 20, "afinidad": 15},
            id="sin senal_tecnica",
        ),
    ],
)
def test_acepta(pesos: dict[str, int]):
    validate_scoring_weights(pesos)


@pytest.mark.parametrize(
    ("pesos", "error"),
    [
        # Dejaría las dimensiones reales a 0: todo a Descarte.
        pytest.param({"foo": 100}, "clave desconocida", id="inventada"),
        pytest.param(
            {**_VALIDOS, "afinidad": 5, "afinidadd": 10}, "clave desconocida", id="un dedazo"
        ),
        # Es penalización fuera de la suma, no una dimensión ponderable.
        pytest.param({"riesgo": 100}, "clave desconocida", id="riesgo"),
        pytest.param({"importe": 130, "plazo": -30}, "negativo", id="negativo"),
        pytest.param({"importe": 50, "plazo": 40}, "suma 90", id="no suma cien"),
        # Sin palabras clave en el perfil no quedaría nada que redistribuir.
        pytest.param({"afinidad": 100}, "afinidad", id="todo afinidad"),
        # El operador tiene que saber si el problema está en el ENV o en su perfil.
        pytest.param({"foo": 100}, "SCORING_WEIGHTS", id="nombra el origen"),
    ],
)
def test_rechaza(pesos: dict[str, int], error: str):
    with pytest.raises(ValueError, match=error):
        validate_scoring_weights(pesos, source="SCORING_WEIGHTS")
