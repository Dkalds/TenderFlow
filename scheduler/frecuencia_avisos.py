"""Cuándo toca volver a avisar, según la frecuencia que eligió la persona.

Lo comparten las reglas de watchlist (``watchlist_rules_alerts``) y la
vigilancia de empresas (``competitor_alerts``).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from shared.dates import hoy_peninsular, instante_utc

# Días de aviso entre dos avisos (``immediate`` no espera).
_DIAS = {"daily": 1, "weekly": 7}

#: Hora peninsular en que empieza el día de avisos. Una antes de que se abra la
#: ventana del resumen (``pipeline_pasos_impl._VENTANA_ENTREGA_HORAS``): la
#: pasada que evalúa a las 5:50 puede enviar pasadas las 6.
_HORA_DE_CORTE = 5


def _dia_de_avisos(instante: datetime) -> date:
    return hoy_peninsular(instante - timedelta(hours=_HORA_DE_CORTE))


def toca_avisar(ultimo_aviso: object, frecuencia: object, ahora: datetime) -> bool:
    """¿Pasaron ya los días de ``frecuencia`` desde ``ultimo_aviso``?

    Cuenta días y no horas, como el turno del resumen. Con 22 h corridas, tras
    un día que se evaluó por la tarde el resumen de la mañana salía antes de
    reevaluar, y sus coincidencias llegaban siempre un día tarde.

    Sin aviso previo, o con una marca ilegible, toca. Una frecuencia ausente o
    desconocida es ``daily``.
    """
    ultimo = instante_utc(ultimo_aviso)
    if ultimo is None or frecuencia == "immediate":
        return True
    dias = (_dia_de_avisos(ahora) - _dia_de_avisos(ultimo)).days
    return dias >= _DIAS.get(str(frecuencia), 1)
