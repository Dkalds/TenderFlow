"""Los nombres estables de las reparaciones de datos guardados.

Quien detecta un dato mal guardado dice con uno de ellos quién lo arregla. Lo que hace
cada una vive en ``scheduler/reprocesos.py``, que importa de todas las capas; aquí solo
está el nombre, para que lo pueda citar cualquiera. Otro reproceso entra en esta lista
cuando algo lo cite.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

REPARACIONES: Final[Mapping[str, str]] = {
    "separar-empresas": "fichas de empresa que mezclan adjudicatarios distintos",
    "empresas": "adjudicaciones sin empresa",
    "fechas-ts": "columnas de fecha con zona que no coinciden con su texto",
    "nombres-normalizados": "nombres y NIF de adjudicatario normalizados con otra regla",
    "historial-importe": "cambios de importe del historial que solo eran redondeo",
    "eventos-plazo": "prórrogas y modificaciones que solo eran un plazo que faltaba",
    "avisos-modificacion": "avisos de modificación de TED guardados como licitación",
    "pscp-huerfanas": "fichas que PSCP ya no publica",
    "otro-sector": "avisos cuyo CPV principal es de otro sector",
    "relectura-placsp": "campos de PLACSP que el lector no guardaba",
    "relectura-ted": "campos de TED que el lector no guardaba",
    "relectura-pscp": "campos y fases de PSCP que el lector no guardaba",
}
