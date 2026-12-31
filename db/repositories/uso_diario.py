"""Totales diarios de uso: eventos de la web y correos enviados (tabla ``uso_diario``).

Los contadores de Prometheus se pierden al reiniciar y en Render nadie los
recoge; los correos, además, salen de otro proceso. Aquí queda **cuántas** veces
pasó cada cosa en un día, nunca quién: sin usuario, organización ni sesión.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from db.database import connect, connect_read
from observability.logging import get_logger
from shared.dates import hoy_peninsular

log = get_logger(__name__)


def sumar(evento: str, dimensiones: Sequence[tuple[str, str]] = ()) -> None:
    """Suma uno al total de hoy de ``evento`` y a cada ``(propiedad, valor)``.

    Nunca lanza: perder una cuenta no puede tumbar la petición ni el envío que
    se estaba contando.
    """
    # Ordenadas: dos peticiones simultáneas bloquean las filas en el mismo orden.
    filas = sorted({("", ""), *dimensiones})
    try:
        with connect() as c:
            c.execute(
                "INSERT INTO uso_diario (dia, evento, propiedad, valor, n) "
                "SELECT %s, %s, d.propiedad, d.valor, 1 "
                "FROM unnest(%s::text[], %s::text[]) AS d(propiedad, valor) "
                "ON CONFLICT (dia, evento, propiedad, valor) "
                "DO UPDATE SET n = uso_diario.n + EXCLUDED.n",
                (hoy_peninsular(), evento, [p for p, _ in filas], [v for _, v in filas]),
            )
    except Exception:
        log.warning("uso_diario_no_contado", evento=evento, exc_info=True)


def totales_por_dia(
    eventos: Sequence[str], desde: date
) -> tuple[date | None, dict[tuple[date, str], int]]:
    """``(primer día contado, {(día, evento): n})`` desde ``desde``.

    Antes del primer día no hay un cero: aún no se contaba.
    """
    with connect_read() as c:
        (primero,) = c.execute(
            "SELECT min(dia) FROM uso_diario WHERE evento = ANY(%s)", (list(eventos),)
        ).fetchone()
        filas = c.execute(
            "SELECT dia, evento, n FROM uso_diario "
            "WHERE dia >= %s AND evento = ANY(%s) AND propiedad = '' AND valor = ''",
            (desde, list(eventos)),
        ).fetchall()
    return primero, {(dia, str(evento)): int(n) for dia, evento, n in filas}
