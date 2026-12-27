"""Cuándo toca volver a avisar, según la frecuencia que eligió la persona.

Lo comparten las reglas de watchlist (``watchlist_rules_alerts``) y la
vigilancia de empresas (``competitor_alerts``).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from shared.dates import instante_utc

# Intervalo mínimo entre avisos (``immediate`` no espera).
_INTERVALO = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}


def toca_avisar(ultimo_aviso: object, frecuencia: object, ahora: datetime) -> bool:
    """¿Pasó ya el intervalo de ``frecuencia`` desde ``ultimo_aviso``?

    Sin aviso previo, o con una marca ilegible, toca. Una frecuencia ausente o
    desconocida es ``daily``.
    """
    ultimo = instante_utc(ultimo_aviso)
    if ultimo is None or frecuencia == "immediate":
        return True
    return ahora - ultimo >= _INTERVALO.get(str(frecuencia), _INTERVALO["daily"])
