"""Con qué programa se financia un contrato, y si hay fondos europeos.

``licitaciones.fondos_codigos`` guarda en CSV los códigos de la lista oficial
``FundingProgramCode-2.08.gc``, los que PLACSP publica tal cual en ``cac:TenderingTerms``.
Un expediente trae ``NO-EU`` o, con fondos europeos, ``EU`` y detrás el programa
(``EU,FEDER``). TED y la PSCP escriben lo mismo con otras palabras, y su conector lo
traduce a estos códigos.

``None`` es que la fuente no lo dice, y no que no los haya.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

SIN_FONDOS_UE: Final = "NO-EU"
CON_FONDOS_UE: Final = "EU"

_PROGRAMAS_UE: Final = {
    "FEDER": "FEDER (desarrollo regional)",
    "FSE": "Fondo Social Europeo",
    "FSE+": "Fondo Social Europeo Plus",
    "FEADER": "FEADER (desarrollo rural)",
    "FEMP": "FEMP (mar y pesca)",
    "PRTR": "Plan de Recuperación, Transformación y Resiliencia",
    "REU": "REACT-EU",
    "OFE": "Otros fondos europeos",
}
#: Los de la misma lista que no dicen nada de la Unión Europea.
_OTROS_PROGRAMAS: Final = {
    "NAC": "Programa nacional",
    "AUT": "Programa autonómico",
    "LOC": "Programa local",
    "CPTI": "Compra pública de tecnología innovadora",
    "CPP": "Compra pública precomercial",
}


def en_csv(codigos: Iterable[str]) -> str | None:
    """Los códigos distintos y ordenados, como los guarda ``fondos_codigos``."""
    return ",".join(sorted({c.strip() for c in codigos if c.strip()})) or None


def hay_fondos_ue(codigos: str | None) -> bool | None:
    """Si el contrato lleva fondos europeos; ``None`` si no consta."""
    suyos = set((codigos or "").split(","))
    if suyos & {CON_FONDOS_UE, *_PROGRAMAS_UE}:
        return True
    return False if SIN_FONDOS_UE in suyos else None


def nombres_de_programas(codigos: str | None) -> list[str]:
    """Los programas que nombran esos códigos, en palabras."""
    nombres = _PROGRAMAS_UE | _OTROS_PROGRAMAS
    return [nombres[c] for c in (codigos or "").split(",") if c in nombres]
