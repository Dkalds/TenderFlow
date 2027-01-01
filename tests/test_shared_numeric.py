"""``shared/numeric.py``: igualdad tolerante al ruido de float4, e importes en texto."""

from __future__ import annotations

import struct
from decimal import Decimal

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from shared.numeric import (
    FLOAT_REL_TOL_HISTORIAL,
    formatear_euros,
    importes_en_texto,
    values_equal,
)


def _float4_almacenado(value: float) -> float:
    """El valor float4 promovido a float8: lo que dejó guardado el ``ALTER`` de v156."""
    almacenado: float = struct.unpack("f", struct.pack("f", value))[0]
    return almacenado


def _float4_roundtrip(value: float) -> float:
    """Lo que devolvía una columna ``real`` de Postgres para ``value`` (antes de v156).

    Suma al almacenamiento en 4 bytes la serialización a texto con 6 cifras
    significativas con la que el valor vuelve al cliente.
    """
    return float(f"{_float4_almacenado(value):.6g}")


@pytest.mark.parametrize("importe", [12_345_678.91, 87_654.32, 11_782_154.55])
def test_float4_promovido_no_cuenta_como_cambio_contra_la_fila_viva(importe):
    """Un expediente no reingerido desde v156 guarda el float4 promovido a float8."""
    guardado = _float4_almacenado(importe)
    assert guardado != importe, "no ejercita la promoción"
    assert values_equal(guardado, importe)


# 1 000 004,5 es el caso peor: mantisa justo por encima de 1, donde redondear a 6
# cifras desvía ~4,5e-6, el orden del 4,96e-6 medido en producción.
@pytest.mark.parametrize("importe", [12_345_678.91, 1_000_004.5, 87_654.32])
def test_roundtrip_float4_no_cuenta_como_cambio_contra_un_snapshot(importe):
    leido = _float4_roundtrip(importe)
    assert leido != importe, "no ejercita el round-trip"
    assert values_equal(importe, leido, rel_tol=FLOAT_REL_TOL_HISTORIAL)
    # Por eso los lectores del historial no usan la cota de la fila viva.
    assert not values_equal(importe, leido)


def test_tolerancia_cubre_el_desvio_maximo_medido_en_produccion():
    """4,96e-6: el máximo en 635 filas de historial cuyo importe no había cambiado."""
    base = 1_000_000.0
    assert values_equal(base, base * (1 + 4.96e-6), rel_tol=FLOAT_REL_TOL_HISTORIAL)


_IMPORTES = st.floats(min_value=1.0, max_value=1e10)


# Las cotas van en literal, no con la constante: un test que escala con ella no
# nota que alguien la ensanche.
@given(_IMPORTES, st.floats(min_value=1.5e-7, max_value=1.0))
def test_la_cota_de_la_fila_viva_separa_el_float4_de_un_cambio_real(importe, cambio):
    """Cualquier importe: su float4 promovido es igual; un cambio desde 1,5e-7, no."""
    assert values_equal(_float4_almacenado(importe), importe)
    assert not values_equal(importe, importe * (1 + cambio))


@given(_IMPORTES, st.floats(min_value=1.5e-5, max_value=1.0))
@example(1_000_000.0, 1.5e-5)  # 15 € sobre 1 M€: ~3x el ruido medido, ya es dato
def test_la_cota_del_historial_separa_el_roundtrip_de_un_cambio_real(importe, cambio):
    """La cota del historial deja ~2x de margen sobre el ruido, no más."""
    assert values_equal(importe, _float4_roundtrip(importe), rel_tol=FLOAT_REL_TOL_HISTORIAL)
    assert not values_equal(importe, importe * (1 + cambio), rel_tol=FLOAT_REL_TOL_HISTORIAL)


@pytest.mark.parametrize(
    ("a", "b", "iguales"),
    [
        (10_000_000.0, 10_000_001.5, False),
        (500_000.0, 510_000.0, False),  # modificación contractual típica, +2 %
        (500_000.0, 500_050.0, False),
        # NULL no es 0.
        (None, None, True),
        (None, 0.0, False),
        (1000.0, None, False),
        # En 0 la tolerancia relativa exigiría igualdad exacta: hay un suelo absoluto.
        (0.0, 0.0, True),
        (0.0, 1e-12, True),
        (0.0, 1.0, False),
        # La tolerancia es de números: estados y fechas, igualdad exacta.
        ("PUB", "PUB", True),
        ("PUB", "ADJ", False),
        ("2026-08-15T21:59:00+00:00", "2026-09-01T21:59:00+00:00", False),
        # Confundirlos ocultaría un cambio de forma del dato en el snapshot.
        (1000.0, "1000.0", False),
        # ``bool`` es subclase de ``int``; darle tolerancia no tendría sentido.
        (True, True, True),
        (True, 1.0 + 1e-12, False),
    ],
)
def test_values_equal(a, b, iguales):
    assert values_equal(a, b) is iguales


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Importe: 2.364.210,48 €", [2364210.48]),
        ("1.500 euros", [1500.0]),
        ("50000 EUR", [50000.0]),
        ("12,5 €", [12.5]),
        # Un solo punto con una o dos cifras detrás es decimal, no de miles.
        ("1.5 €", [1.5]),
        ("12.50 €", [12.5]),
        ("300.000,00 euros y 1.200.000 €", [300000.0, 1200000.0]),
        ("Importe: 7&euro;", [7.0]),
        # El apóstrofo es decimal ante una o dos cifras, y de miles ante tres.
        ("35'50 €, 1\u00b4500.000 € y 1.234\u201950 euros", [35.5, 1_500_000.0, 1234.5]),
        # Ni una forma ambigua ni un número sin moneda cuentan como importe.
        ("1.2345 €", []),
        ("expediente 2026/123", []),
        ("12 europeos", []),
        # Una cifra que ningún contrato alcanza no es un importe.
        (f"{'9' * 401} € y 7 €", [7.0]),
    ],
)
def test_importes_en_texto(texto, esperado):
    assert importes_en_texto(texto) == esperado


@pytest.mark.parametrize(
    ("valor", "decimales", "esperado"),
    [
        (1_234_567.5, 2, "1.234.567,50 €"),
        (1_234_567.5, 0, "1.234.568 €"),
        (Decimal("1500"), 0, "1.500 €"),
        ("1500", 0, "1.500 €"),
        (0, 0, "0 €"),
        (-1500, 0, "-1.500 €"),
        # Lo que no es un número no rompe el texto que lo lleva.
        (None, 2, "—"),
        ("abc", 0, "—"),
        (object(), 0, "—"),
    ],
)
def test_formatear_euros(valor, decimales, esperado):
    assert formatear_euros(valor, decimales=decimales) == esperado


@pytest.mark.parametrize("valor", [0.01, 1234.5, 987_654_321.09])
def test_formatear_euros_lo_lee_importes_en_texto(valor):
    """Lo que escribimos es lo que nuestro propio lector entiende."""
    assert importes_en_texto(formatear_euros(valor, decimales=2)) == [valor]
