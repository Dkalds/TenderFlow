"""Ingesta prospectiva de adjudicaciones PLACSP para empresas vigiladas.

Este carril no aplica el filtro tecnológico del radar. Recorre el feed ATOM
oficial y conserva únicamente expedientes cuya adjudicación incluya uno de los
NIF canónicos vigilados. Su namespace evita que una observación de empresa
sobrescriba la misma licitación ya persistida por el radar de tecnología.

Clave: ``placsp_watched_company_awards:<órgano>:<ContractFolderID>``, acotada por
el ``ID_PLATAFORMA`` del órgano como la del feed principal (RFC
``2026-10-24-rfc-identidad-placsp-organo-expediente``, fase B): el número de
expediente se repite entre órganos. Una entrada sin órgano se descarta y se
cuenta (``placsp_watched_company_awards_sin_identificador_de_organo``).

No es una búsqueda por NIF en PLACSP ni pretende cubrir el histórico completo:
la cobertura empieza cuando se ejecuta el conector y se limita a las entradas
que todavía estén disponibles desde su cursor en el feed.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from observability import get_logger
from scraper.connectors.base import ParsedTender, RawNotice
from services.normalization import nif_espanol_malformado, normalize_nif

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from scraper.connectors.base import ConnectorRunResult

log = get_logger(__name__)

SOURCE_ID = "placsp_watched_company_awards"
ANALYSIS_UNIVERSE = "watched_company_awards_observed"
INCLUSION_REASON = "watched_company_award_nif_match"
#: Segundos para recorrer el feed: su step dura 5 min y hay que dejar sitio para
#: escribir (ver ``scraper.atom_live.PRESUPUESTO_S``).
PRESUPUESTO_ATOM_S = 3 * 60.0


class PlacspWatchedCompanyAwardsConnector:
    """Conector incremental ATOM de adjudicaciones para NIF vigilados."""

    def __init__(self, watched_nifs: Iterable[str]) -> None:
        self._source_id = SOURCE_ID
        normalizados = [
            normalized for nif in watched_nifs if (normalized := normalize_nif(nif)) is not None
        ]
        # Un NIF vigilado con la letra de control mal nunca va a casar con una
        # adjudicación real: se descarta y se dice, en vez de vigilar en
        # silencio algo que no existe (2026-09-14). Los identificadores
        # extranjeros se conservan: TED los publica tal cual.
        invalidos = sorted({nif for nif in normalizados if nif_espanol_malformado(nif)})
        if invalidos:
            log.warning("watched_company_awards_nif_invalido", nifs=invalidos)
        self._watched_nifs = frozenset(nif for nif in normalizados if nif not in invalidos)
        self._meta: dict[str, Any] = {}
        self._last_seen_updated: str | None = None
        self._sin_organo = 0

    @property
    def source_id(self) -> str:
        return self._source_id

    @property
    def watched_nif_count(self) -> int:
        """Número de NIF distintos que delimitan la ingesta de esta ejecución."""
        return len(self._watched_nifs)

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Emite entradas nuevas del ATOM, sin descargar nada si no hay NIFs."""
        if not self._watched_nifs:
            log.info("watched_company_awards_no_watched_nifs")
            return

        from scraper.atom_live import iter_live_entries

        last_seen_updated = str((cursor or {}).get("last_seen_updated") or "") or None
        self._last_seen_updated = last_seen_updated
        # El etag y el last_modified que guardó `cursor_siguiente`: con ellos un
        # 304 termina la pasada sin descargar la primera página.
        entries, self._meta = iter_live_entries(
            last_seen_updated=last_seen_updated,
            etag=(cursor or {}).get("etag"),
            last_modified=(cursor or {}).get("last_modified"),
            presupuesto_s=PRESUPUESTO_ATOM_S,
        )
        for entry_elem, updated_str in entries:
            yield RawNotice(
                natural_id=updated_str or "unknown",
                payload=(entry_elem, updated_str),
            )

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        """Persiste solo si alguna adjudicación coincide por NIF normalizado."""
        from scraper.codice_parser import (
            acotar_por_organo,
            parse_adjudicaciones,
            parse_entry_unfiltered,
        )

        entry_elem, updated_str = raw.payload
        lic = parse_entry_unfiltered(entry_elem)
        if lic is None:
            return None

        adjudicaciones = parse_adjudicaciones(entry_elem, lic.id_externo)
        if not any(normalize_nif(adj.nif) in self._watched_nifs for adj in adjudicaciones):
            return None

        if acotar_por_organo(lic, entry_elem, prefijo=SOURCE_ID) is None:
            # Sin órgano no hay clave que no pueda pisar a otro expediente.
            self._sin_organo += 1
            return None
        persisted_id = lic.id_externo
        lic.fuente = self.source_id
        lic.analysis_universe = ANALYSIS_UNIVERSE
        lic.inclusion_reason = INCLUSION_REASON
        if updated_str:
            lic.fecha_actualizacion_fuente = updated_str

        persisted_awards = [
            replace(adjudicacion, licitacion_id=persisted_id) for adjudicacion in adjudicaciones
        ]
        return ParsedTender(licitacion=lic, adjudicaciones=persisted_awards)

    def contadores_de_descarte(self) -> dict[str, int]:
        """Entradas con NIF vigilado descartadas por no traer órgano."""
        return {f"{SOURCE_ID}_sin_identificador_de_organo": self._sin_organo}

    def new_cursor(self) -> dict[str, Any] | None:
        """Cursor propio de este carril, separado del radar tecnológico."""
        from scraper.atom_live import cursor_siguiente

        return cursor_siguiente(self._meta, self._last_seen_updated)


class PlacspWatchedCompanyAwardsBulkConnector(PlacspWatchedCompanyAwardsConnector):
    """Backfill manual de un mes PLACSP para los NIF vigilados actuales.

    No guarda cursor porque el mes es un parámetro explícito y el runner es
    idempotente. Es una ayuda operacional, no una declaración de cobertura
    histórica completa.
    """

    def __init__(
        self,
        year: int,
        month: int,
        watched_nifs: Iterable[str],
        *,
        force: bool = False,
    ) -> None:
        if not 1 <= month <= 12:
            raise ValueError(f"month must be 1-12, got {month}")
        if year < 2000:
            raise ValueError(f"year must be >= 2000, got {year}")
        super().__init__(watched_nifs)
        self.year = year
        self.month = month
        self.force = force
        self._source_id = f"{SOURCE_ID}_bulk_{year}{month:02d}"

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Descarga el ZIP mensual solo cuando existe al menos un NIF vigilado."""
        if not self._watched_nifs:
            log.info("watched_company_awards_no_watched_nifs")
            return

        from scraper.bulk_downloader import download_month, iter_xml_files
        from scraper.connectors.placsp import _iter_atom_entries

        zip_path = download_month(self.year, self.month, force=self.force)
        if zip_path is None:
            log.info("watched_company_awards_bulk_not_published", year=self.year, month=self.month)
            return
        for _filename, content in iter_xml_files(zip_path):
            for entry_elem, _ in _iter_atom_entries(content):
                yield RawNotice(
                    natural_id=f"{self.year}{self.month:02d}", payload=(entry_elem, None)
                )

    def new_cursor(self) -> dict[str, Any] | None:
        return None


def ejecutar() -> ConnectorRunResult | None:
    """Una pasada incremental; ``None`` si no hay ningún NIF vigilado.

    Sin NIF vigilados no se descarga el feed: no hay nada que buscar en él.
    La usan ``main`` y el carril diario del worker
    (``scheduler/jobs/daily_atom.py``). No abre ni cierra la BD: el worker
    comparte el pool con la cola, y ``close_pool()`` se la llevaría por delante.
    """
    from db.repositories.watched_companies import WatchedCompanyRepository
    from scraper.connectors.base import run_connector

    watched_nifs = WatchedCompanyRepository().list_canonical_nifs()
    if not watched_nifs:
        return None
    return run_connector(PlacspWatchedCompanyAwardsConnector(watched_nifs))


def main(argv: list[str] | None = None) -> int:
    """Ejecuta la fuente incremental o un backfill mensual manual."""
    import argparse

    parser = argparse.ArgumentParser(description="Ingesta PLACSP por NIF de empresas vigiladas")
    parser.add_argument(
        "--bulk",
        nargs=2,
        type=int,
        metavar=("YEAR", "MONTH"),
        help="backfill manual de un mes; no declara cobertura histórica completa",
    )
    parser.add_argument("--force", action="store_true", help="re-descarga el ZIP mensual")
    args = parser.parse_args(argv)

    from db.database import close_pool, init_db
    from db.repositories.watched_companies import WatchedCompanyRepository
    from scraper.connectors.base import run_connector

    init_db()
    try:
        if args.bulk:
            watched_nifs = WatchedCompanyRepository().list_canonical_nifs()
            year, month = args.bulk
            result = (
                run_connector(
                    PlacspWatchedCompanyAwardsBulkConnector(
                        year, month, watched_nifs, force=args.force
                    )
                )
                if watched_nifs
                else None
            )
        else:
            result = ejecutar()
    finally:
        close_pool()
    if result is None:
        log.info("watched_company_awards_sin_nifs", motivo="0 NIF canónicos vigilados")
        return 0
    # El resumen de la pasada ya lo deja `run_connector` en el log
    # (`connector_run_done`, con las mismas cifras).
    return 0 if result.errores == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
