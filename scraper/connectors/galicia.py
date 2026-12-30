"""RSS oficial de la Plataforma de Contratos Públicos de Galicia.

Cobertura: publicaciones recientes del RSS, no histórico completo ni cambios
posteriores de una licitación. El runner registra frescura por ``galicia_rss``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from scraper.connectors.regional_rss import RegionalRssConnector, main_rss

if TYPE_CHECKING:
    from scraper.connectors.base import ConnectorRunResult


class GaliciaRssConnector(RegionalRssConnector):
    source_id = "galicia_rss"
    feed_url = "https://www.contratosdegalicia.gal/rss/ultimas-publicacions.rss"
    ccaa = "Galicia"
    analysis_universe = "galicia_rss_recent_technology_observed"


def ejecutar(*, feed_url: str | None = None) -> ConnectorRunResult:
    """Una pasada incremental del RSS de Galicia (``scheduler/jobs/daily_atom.py``)."""
    from scraper.connectors.base import run_connector

    return run_connector(GaliciaRssConnector(feed_url=feed_url))


def main(argv: list[str] | None = None) -> int:
    return main_rss(ejecutar, argv)


if __name__ == "__main__":
    raise SystemExit(main())
