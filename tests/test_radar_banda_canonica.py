"""Las bandas del Radar se declaran una sola vez: ``shared.dto.RadarBanda``.

``typing.Literal`` compara y hashea por conjunto: con dos declaraciones en
distinto orden, el enumerado del contrato salía en el orden de quien se
importase antes y el «Codegen Drift Check» fallaba al azar.
"""

from __future__ import annotations

import re
from pathlib import Path

import services.watchlist_rules as watchlist_rules
from shared.dto import RadarBanda

RAIZ = Path(__file__).resolve().parents[1]
PAQUETES = ("api", "services", "shared", "db", "scheduler", "scraper", "observability")
_LITERAL = re.compile(r"Literal\[([^\]]*)\]", re.DOTALL)
_BANDAS = ("Caliente", "Atractiva", "Tibia", "Descarte")


def test_las_bandas_solo_se_declaran_en_el_dto() -> None:
    declaraciones = [
        str(ruta.relative_to(RAIZ))
        for paquete in PAQUETES
        for ruta in (RAIZ / paquete).rglob("*.py")
        if "alembic" not in ruta.parts
        for literal in _LITERAL.findall(ruta.read_text(encoding="utf-8"))
        if all(f'"{banda}"' in literal for banda in _BANDAS)
    ]
    assert declaraciones == ["shared/dto/pursuits.py"], "Importa `RadarBanda` de shared.dto"


def test_watchlist_rules_usa_el_alias() -> None:
    assert set(watchlist_rules.ORDEN_BANDAS) == set(RadarBanda.__args__)
    anotacion = watchlist_rules.WatchlistRule.model_fields["banda_min"].annotation
    assert anotacion == RadarBanda | None
