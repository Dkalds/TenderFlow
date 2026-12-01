"""RSS oficial de anuncios de contratación de Euskadi.

La API REST de KontratazioA existe, pero su documentación no ofrece en este
momento un contrato de paginación estable para este cliente. Se usa el RSS
oficial publicado por Open Data Euskadi como descubrimiento reciente; no se
presenta como cobertura exhaustiva ni histórica.

El RSS mezcla contratos menores, fuera del alcance (D16), y no lo dice: 9 de 10
fichas muestreadas el 2026-12-01 lo eran. Por eso cada aviso con señal
tecnológica —uno de cada cincuenta ese día— se contrasta con su ficha, y solo
eso: el resto de lo que la ficha da (órgano, importe, expediente) lo trae la
agregada de PLACSP, que acaba siendo la canónica (``docs/regional-source-coverage.md``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from scraper.connectors.regional_rss import RegionalRssConnector, _plain
from scraper.resilience import pedir_con_reintentos
from shared.identidad_placsp import FUENTE_EUSKADI

if TYPE_CHECKING:
    from scraper.connectors.base import ConnectorRunResult, ParsedTender, RawNotice

#: La ficha en el host de contratación: ``www.euskadi.eus`` redirige aquí, y su
#: ``robots.txt`` no excluye las fichas.
_FICHA_URL = (
    "https://www.contratacion.euskadi.eus/webkpe00-kpeperfi/es/contenidos/"
    "anuncio_contratacion/{carpeta}/es_doc/index.html"
)
_FICHA_TIMEOUT = 30
_FICHA_MAX_BYTES = 2 * 1024 * 1024
_CONTRATO_MENOR_RE = re.compile(r"\bContrato menor\s+(Sí|No)\b")


class EuskadiRssConnector(RegionalRssConnector):
    source_id = FUENTE_EUSKADI
    feed_url = (
        "https://www.euskadi.eus/r01hSearchResultWar/r01hPresentationRSS.jsp?"
        "r01kLang=es&r01kQry=tC%3Aeuskadi%3BtT%3Aanuncio_contratacion%3B"
        "m%3AdocumentLanguage.EQ.es%3Bpp%3Ar01PageSize.100"
    )
    ccaa = "País Vasco"
    analysis_universe = "euskadi_rss_recent_technology_observed"
    pubdate_rfc822 = True

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        parsed = super().parse(raw)
        if parsed is None or self._es_contrato_menor(raw.natural_id):
            return None
        return parsed

    def _es_contrato_menor(self, carpeta: str) -> bool:
        """Lo que dice la fila «Contrato menor» de la ficha.

        Sin ese dato la ficha cambió de forma o no cargó, y se lanza: el aviso
        acaba en la DLQ en vez de colar un menor. No se pierde un contrato que
        cuente: si no es menor, la agregada de PLACSP lo trae igual.
        """
        url = _FICHA_URL.format(carpeta=carpeta)
        respuesta = pedir_con_reintentos(lambda: self._session.get(url, timeout=_FICHA_TIMEOUT))
        contenido = respuesta.content[:_FICHA_MAX_BYTES].decode("utf-8", errors="replace")
        encontrado = _CONTRATO_MENOR_RE.search(_plain(contenido))
        if encontrado is None:
            raise ValueError(f"La ficha de {carpeta} no dice si es contrato menor: {url}")
        return encontrado.group(1) == "Sí"


def ejecutar(*, feed_url: str | None = None) -> ConnectorRunResult:
    """Una pasada incremental del RSS de Euskadi.

    La usan ``main`` y el carril diario del worker
    (``scheduler/jobs/daily_atom.py``). No abre ni cierra la BD: el worker
    comparte el pool con la cola, y ``close_pool()`` se la llevaría por delante.
    """
    from scraper.connectors.base import run_connector

    return run_connector(EuskadiRssConnector(feed_url=feed_url))


def main(argv: list[str] | None = None) -> int:
    """Ejecuta la ingesta incremental del RSS oficial de Euskadi."""
    import argparse

    parser = argparse.ArgumentParser(description="Ingesta RSS de contratacion de Euskadi")
    parser.add_argument("--url", help="URL RSS alternativa para diagnostico o backfill")
    args = parser.parse_args(argv)

    from db.database import close_pool, init_db

    init_db()
    try:
        result = ejecutar(feed_url=args.url)
    finally:
        close_pool()
    # El resumen de la pasada ya lo deja `run_connector` en el log
    # (`connector_run_done`, con las mismas cifras).
    return 0 if result.errores == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
