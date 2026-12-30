"""Rutas deprecadas de la analítica: fecha de apagado y cabeceras (C8.1)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fastapi import Depends, Response

from api.errors import deprecate_route, sunset_anunciado

#: Retirada D19 de las tres operaciones sin consumidor (``compare-periods``,
#: ``resumen/sankey``, ``resumen/top``). La RFC las anunció el 2026-09-06 para
#: el 2026-12-04, que deja 89 días y no cabe en la ventana de 90 que fijó C8.1
#: después; el listado por offset, de la misma RFC, ya se había movido al
#: 2027-01-15 por lo mismo, y aquí se alinean con él (addendum de la RFC).
SUNSET_ANALITICA_SIN_CONSUMIDOR = sunset_anunciado(date(2027, 1, 15), anunciado=date(2026, 9, 6))
_RFC_D19 = "docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md"

#: ``forecast/retendering`` estaba deprecada desde el 2026-07-20 sin fecha. Se
#: la pone la RFC del 2026-10-23; la sucesora es ``/competitive/renovaciones``.
SUNSET_FORECAST_RETENDERING = sunset_anunciado(date(2027, 2, 1), anunciado=date(2026, 10, 23))
_RFC_2026_10 = "docs/rfc/2026-10-23-rfc-retirada-campana-antigua-y-stream.md"


def _deprecada(
    sunset: date, *, rfc: str, successor: str | None = None
) -> Callable[[Response], None]:
    """Dependencia que marca la respuesta como deprecada.

    Es una dependencia y no una llamada dentro del handler porque estas rutas
    pasan por ``cache_response``, que construye su propia ``Response`` y solo
    conserva las cabeceras que se fijaron en la respuesta temporal *antes* del
    handler (``api/cache_http.py::_respuesta_http``). En un acierto de caché el
    handler ni se ejecuta: una cabecera puesta dentro desaparecería justo ahí.
    """

    def marcar(response: Response) -> None:
        deprecate_route(response, sunset=sunset, successor=successor, rfc=rfc)

    return marcar


_DEPRECADA_D19 = Depends(_deprecada(SUNSET_ANALITICA_SIN_CONSUMIDOR, rfc=_RFC_D19))
