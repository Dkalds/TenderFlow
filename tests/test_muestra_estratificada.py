"""``repartir_cuotas``: reparto proporcional a la raíz del tamaño de cada estrato.

Los tamaños son cuadrados perfectos para que las cuentas salgan a mano.
"""

from __future__ import annotations

import pytest

from services.ml.muestra_estratificada import repartir_cuotas


@pytest.mark.parametrize(
    ("tamanos", "total", "cuotas"),
    [
        pytest.param(
            {"A": 4, "B": 900}, 400, {"A": 4, "B": 396}, id="un estrato no pasa de su tamaño"
        ),
        pytest.param(
            {"a": 1, "b": 2, "c": 1000}, 50, {"a": 1, "b": 2, "c": 47}, id="ninguno se queda a 0"
        ),
        pytest.param(
            # Uno de entrada a cada uno y 7 a razón de 3:4:5 → 1,75, 2,33 y 2,92. El
            # suelo reparte 5; los 2 que sobran van a los restos mayores, C y A.
            {"A": 9, "B": 16, "C": 25},
            10,
            {"A": 3, "B": 3, "C": 4},
            id="restos mayores",
        ),
        pytest.param({"x": 3, "y": 7}, 100, {"x": 3, "y": 7}, id="total mayor que el universo"),
        pytest.param({"x": 3, "y": 7}, 10, {"x": 3, "y": 7}, id="total igual al universo"),
        pytest.param(
            {"a": 5, "b": 50, "c": 2, "d": 9}, 2, {"b": 1, "d": 1}, id="menos cupo que estratos"
        ),
        pytest.param(
            {"Z": 9, "A": 9, "M": 9}, 5, {"A": 2, "M": 2, "Z": 1}, id="el empate lo rompe la clave"
        ),
        pytest.param(
            {"a": 0, "b": 5, "c": 0, "d": 10}, 3, {"b": 1, "d": 2}, id="los vacíos no cuentan"
        ),
    ],
)
def test_reparto(tamanos, total, cuotas):
    assert repartir_cuotas(tamanos, total) == cuotas


def test_la_suma_es_exacta():
    tamanos = {"a": 50, "b": 130, "c": 7, "d": 300}
    resultado = repartir_cuotas(tamanos, 80)
    assert sum(resultado.values()) == 80
    assert set(resultado) == set(tamanos)


@pytest.mark.parametrize("total", [0, -1])
def test_un_total_no_positivo_es_un_error(total):
    with pytest.raises(ValueError):
        repartir_cuotas({"a": 5}, total)
