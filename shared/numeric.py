"""Igualdad de valores insensible al ruido de precisión de la BD.

``licitaciones.importe`` fue ``real`` (float4) hasta v156 y lo que se guardó
entonces no coincide exactamente con lo que traen los conectores (float8).
Comparar con ``!=`` convierte ese ruido en un cambio de dato falso, así que
todo detector de diffs sobre columnas numéricas compara a través de
``values_equal``: con :data:`FLOAT_REL_TOL` contra la fila viva y con
:data:`FLOAT_REL_TOL_HISTORIAL` contra un snapshot del historial.

Consumidores: ``db.upsert`` (historial de licitaciones), y
``services.contract_events`` y ``services.avisos`` (leen ese historial).

También viven aquí :func:`importes_en_texto`, el único lector de importes
escritos en prosa española, y :func:`formatear_euros`, el formato común para
escribirlos. Los dos tenían antes copias que ya divergían.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import TypeIs

# Cota del ruido entre un importe leído de la BD y el que trae el conector.
#
# Desde v156 (2026-11-06) las columnas son ``double precision``. Un expediente
# no reingerido desde entonces guarda el valor float4 promovido a float8 tal
# cual: 24 bits de mantisa, ≤6e-8 de desvío relativo. 1e-7 cubre eso y ve
# cualquier cambio de más de 1 € en un contrato de 10 M€ (1 € justo es la
# frontera: ``math.isclose`` compara con ``<=`` y lo da por igual). No es 0 por
# esas filas.
FLOAT_REL_TOL = 1e-7

# Cota cuando uno de los dos valores sale de un snapshot de
# ``licitaciones_history`` escrito mientras la columna era ``real``: el motor
# devolvía un ``real`` con 6 cifras significativas (1 000 004 → 1 000 000),
# hasta ~5e-6 de desvío relativo (medido el 2026-08-16 en 635 filas de un
# backfill de TED: máximo 4,96e-6, ningún cambio real). 1e-5 deja ~2x de margen.
# shortcut: comparar snapshots siempre con esta cota ciega cambios por debajo
# del 0,001 % también en filas nuevas: un cambio real entre 1e-7 y 1e-5 deja
# fila de historial (el upsert usa FLOAT_REL_TOL) pero no evento de contrato ni
# aviso. Pasar sus lectores a FLOAT_REL_TOL cuando el historial anterior a v156
# esté limpio (limpiar_ruido_importe_historial.py).
FLOAT_REL_TOL_HISTORIAL = 1e-5

# Suelo absoluto: la tolerancia relativa exige igualdad exacta alrededor de
# cero (rel_tol * 0 == 0), así que sin esto un 0.0 comparado con un residuo
# numérico volvería a contar como cambio.
FLOAT_ABS_TOL = 1e-9


#: ``numeric(14,2)`` admite hasta 999.999.999.999,99. Un importe mayor no es un
#: contrato: es un error de parseo (unidades en céntimos, un NIF leído como
#: cifra). Tampoco hay duración, peso ni recuento que se le acerque.
TOPE_NUMERO = 10**12

#: El mayor valor de una columna ``integer``.
_TOPE_ENTERO = 2**31 - 1


def numero_publicado(valor: str | int | float) -> float | None:
    """El número que publica una fuente, o ``None`` si no se puede usar como tal.

    Lo que sale es finito y menor que :data:`TOPE_NUMERO`: se puede sumar y guardar.
    """
    try:
        numero = float(valor)
    except (ValueError, OverflowError):
        return None
    # ``NaN`` no es menor que nada, así que tampoco pasa.
    return numero if abs(numero) < TOPE_NUMERO else None


def entero_publicado(numero: float | None) -> int | None:
    """La parte entera de :func:`numero_publicado`, o ``None`` si no cabe en ``integer``."""
    if numero is None or abs(numero) > _TOPE_ENTERO:
        return None
    return int(numero)


def _is_number(value: object) -> TypeIs[int | float | Decimal]:
    """True si el valor entra en la comparación numérica con tolerancia.

    ``bool`` queda fuera a propósito: es subclase de ``int`` en Python y
    aplicarle tolerancia no tiene sentido para un campo de dos estados.
    """
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def values_equal(old: object, new: object, *, rel_tol: float = FLOAT_REL_TOL) -> bool:
    """Compara dos valores de una misma columna tolerando el ruido de float4.

    Dos números son iguales si su diferencia relativa cabe dentro de
    ``rel_tol``. Para cualquier otro par (texto, fechas ISO, ``None``) es la
    igualdad exacta de Python: la tolerancia se aplica sólo donde el motor pudo
    haber perdido precisión, nunca sobre estados o fechas.
    """
    if old is None or new is None:
        return old is None and new is None
    if _is_number(old) and _is_number(new):
        return math.isclose(float(old), float(new), rel_tol=rel_tol, abs_tol=FLOAT_ABS_TOL)
    return bool(old == new)


# Un importe en euros en prosa española: «2.364.210,48 €», «1.500 euros»,
# «12,5 EUR». Con un solo punto y una o dos cifras detrás («1.5 €», «12.50 €»)
# el punto es decimal: leerlo como de miles daba 15 y 1250. El lookbehind
# impide empezar a mitad de un número cuya forma no encaja («1.2345 €»).
_IMPORTE_EN_TEXTO_RE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"\s*(?:€|&euro;|eur(?:os)?\b)",
    flags=re.IGNORECASE,
)
_MILES_RE = re.compile(r"\d{1,3}(?:\.\d{3})+")


#: Los signos con que un pliego escribe el apóstrofo: recto, tipográficos, tilde suelta y prima.
_APOSTROFO_RE = re.compile("(?<=\\d)['\u2018\u2019\u00b4`\u2032](\\d{1,3})(?!\\d)")


def sin_apostrofos(texto: str) -> str:
    """El apóstrofo de una cifra, con la coma o el punto que vale: «12'5» → «12,5»."""
    return _APOSTROFO_RE.sub(lambda m: ("." if len(m[1]) == 3 else ",") + m[1], texto)


def _numero_es(crudo: str) -> float:
    if "," in crudo:
        return float(crudo.replace(".", "").replace(",", "."))
    if _MILES_RE.fullmatch(crudo):
        return float(crudo.replace(".", ""))
    return float(crudo)


def importes_con_posicion(texto: str) -> list[tuple[float, int, int]]:
    """``(importe, desde, hasta)`` de cada importe en euros del texto, en su orden."""
    # `sin_apostrofos` cambia un signo por otro: las posiciones son las del original.
    leidos = _IMPORTE_EN_TEXTO_RE.finditer(sin_apostrofos(texto))
    return [
        (importe, m.start(), m.end())
        for m in leidos
        if (importe := _numero_es(m.group(1))) < TOPE_NUMERO
    ]


def importes_en_texto(texto: str) -> list[float]:
    """Los importes en euros que cita un texto, en el orden en que aparecen."""
    return [importe for importe, _, _ in importes_con_posicion(texto)]


_SEPARADORES_ES = str.maketrans(",.", ".,")


def formatear_numero(numero: float, *, decimales: int) -> str:
    """Con separadores españoles: «1.234.567,50»."""
    return f"{numero:,.{decimales}f}".translate(_SEPARADORES_ES)


def formatear_euros(valor: object, *, decimales: int = 0) -> str:
    """Un importe como lo lee una persona: «1.234.567,50 €», o «—» si no es un número.

    ``object`` porque llega tal cual de la fila: ``numeric`` es ``Decimal`` y un
    snapshot del historial puede traer texto o ``None``.
    """
    if not isinstance(valor, int | float | str | Decimal):
        return "—"
    try:
        numero = float(valor)
    except ValueError:
        return "—"
    return f"{formatear_numero(numero, decimales=decimales)} €"
