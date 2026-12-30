"""Totales diarios de uso: eventos de la web y correos enviados (tabla ``uso_diario``).

Los contadores de Prometheus se pierden al reiniciar y en Render nadie los
recoge; los correos, además, salen de otro proceso. Aquí queda **cuántas** veces
pasó cada cosa en un día, nunca quién: sin usuario, organización ni sesión.
"""

from __future__ import annotations

from collections.abc import Sequence

from db.database import connect
from observability.logging import get_logger
from shared.dates import hoy_peninsular

log = get_logger(__name__)


def sumar(evento: str, dimensiones: Sequence[tuple[str, str]] = (), *, n: int = 1) -> None:
    """Suma ``n`` al total de hoy de ``evento`` y a cada ``(propiedad, valor)``.

    Nunca lanza: perder una cuenta no puede tumbar la petición ni el envío que
    se estaba contando.
    """
    if n <= 0:
        return
    # Ordenadas: dos peticiones simultáneas bloquean las filas en el mismo orden.
    filas = sorted({("", ""), *dimensiones})
    try:
        with connect() as c:
            c.execute(
                "INSERT INTO uso_diario (dia, evento, propiedad, valor, n) "
                "SELECT %s, %s, d.propiedad, d.valor, %s "
                "FROM unnest(%s::text[], %s::text[]) AS d(propiedad, valor) "
                "ON CONFLICT (dia, evento, propiedad, valor) "
                "DO UPDATE SET n = uso_diario.n + EXCLUDED.n",
                (hoy_peninsular(), evento, n, [p for p, _ in filas], [v for _, v in filas]),
            )
    except Exception:
        log.warning("uso_diario_no_contado", evento=evento, exc_info=True)
