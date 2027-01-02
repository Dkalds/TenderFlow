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

El feed lo descarga la pasada de PLACSP y este carril lee lo mismo
(:func:`compartir_pasada`). La lectura propia (:func:`ejecutar`) es el respaldo.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import requests

from observability import get_logger
from observability.ops_events import record_event
from scraper.connectors.base import ParsedTender, RawNotice, _contar_error
from scraper.connectors.placsp import SOURCE_ID as PLACSP_SOURCE_ID
from scraper.resilience import status_de
from services.normalization import nif_espanol_malformado, normalize_nif

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from lxml.etree import _Element

    from scraper.atom_live import PasadaAtom
    from scraper.connectors.base import ConnectorRunResult

log = get_logger(__name__)

SOURCE_ID = "placsp_watched_company_awards"
ANALYSIS_UNIVERSE = "watched_company_awards_observed"
INCLUSION_REASON = "watched_company_award_nif_match"
#: Segundos para recorrer el feed: su step dura 5 min y hay que dejar sitio para
#: escribir (ver ``scraper.atom_live.PRESUPUESTO_S``).
PRESUPUESTO_ATOM_S = 3 * 60.0
#: Ámbito en la DLQ de un tramo sin leer, seguido de la fecha en que termina.
AMBITO_HUECO = "hueco:"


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
        self._hueco: dict[str, str] | None = None
        self._del_zip = False
        self._sin_organo = 0

    @property
    def source_id(self) -> str:
        return self._source_id

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Emite entradas nuevas del ATOM, sin descargar nada si no hay NIFs."""
        if not self._watched_nifs:
            log.info("watched_company_awards_no_watched_nifs")
            return

        for entry_elem, updated_str in self._leer_feed(cursor or {}):
            yield RawNotice(
                natural_id=updated_str or "unknown",
                payload=(entry_elem, updated_str),
            )

    def _leer_feed(self, cursor: Mapping[str, str | None]) -> list[tuple[_Element, str]]:
        """Las entradas de esta pasada: el hueco pendiente si lo hay, y si no lo más nuevo.

        Un hueco que no cabe en ``PRESUPUESTO_ATOM_S`` se lee por tramos: cada
        pasada sigue en la página donde se cortó la anterior (:meth:`new_cursor`).
        """
        from scraper.atom_live import PAGINA_RETIRADA, cursor_de_partida, iter_live_entries

        cursor = cursor_de_partida(cursor, fuente_del_feed=PLACSP_SOURCE_ID)
        last_seen_updated = str(cursor.get("last_seen_updated") or "") or None
        self._last_seen_updated = last_seen_updated
        if pendiente := cursor.get("last_entry_id"):
            self._hueco = json.loads(pendiente)
            try:
                entries, self._meta = iter_live_entries(
                    last_seen_updated=last_seen_updated,
                    start_url=self._hueco["siguiente"],
                    presupuesto_s=PRESUPUESTO_ATOM_S,
                )
                return entries
            except requests.HTTPError as exc:
                if status_de(exc) not in PAGINA_RETIRADA:
                    raise
                # Lo que quedaba del hueco ya no está en el feed, y desde lo más
                # nuevo se volvería a esta misma página: se cierra y se avisa.
                log.warning(
                    "watched_company_awards_hueco_perdido", cursor=last_seen_updated, **self._hueco
                )
                record_event(
                    "watched_company_awards_hueco_perdido",
                    detail=f"cursor={last_seen_updated};pagina={self._hueco['siguiente']}",
                )
                return []
        # El etag y el last_modified que guardó `cursor_siguiente`: con ellos un
        # 304 termina la pasada sin descargar la primera página.
        entries, self._meta = iter_live_entries(
            last_seen_updated=last_seen_updated,
            etag=cursor.get("etag"),
            last_modified=cursor.get("last_modified"),
            presupuesto_s=PRESUPUESTO_ATOM_S,
        )
        return entries

    def _ya_hay_version_mas_nueva(self, id_externo: str, updated: str) -> bool:
        """¿Una pasada anterior ya escribió una versión posterior del expediente?

        Solo importa al leer un hueco o el ZIP de un mes: traen versiones más viejas
        que las ya escritas, y ``run_connector`` solo compara la recencia dentro del run.
        """
        if self._hueco is None and not self._del_zip:
            return False
        from db.repositories.licitaciones import LicitacionRepository
        from scraper.atom_live import _posterior

        fila = LicitacionRepository().get_by_id(id_externo) or {}
        return _posterior(str(fila.get("fecha_actualizacion_fuente") or ""), updated)

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        """Persiste solo si alguna adjudicación coincide por NIF normalizado."""
        from scraper.codice_parser import (
            acotar_por_organo,
            parse_adjudicaciones,
            parse_entry_unfiltered,
            parse_resultados_sin_adjudicar,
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
        if self._ya_hay_version_mas_nueva(
            persisted_id, updated_str or lic.fecha_actualizacion_fuente or ""
        ):
            return None
        lic.fuente = self.source_id
        lic.analysis_universe = ANALYSIS_UNIVERSE
        lic.inclusion_reason = INCLUSION_REASON
        if updated_str:
            lic.fecha_actualizacion_fuente = updated_str

        persisted_awards = [
            replace(adjudicacion, licitacion_id=persisted_id) for adjudicacion in adjudicaciones
        ]
        return ParsedTender(
            licitacion=lic,
            adjudicaciones=persisted_awards,
            sin_adjudicar=parse_resultados_sin_adjudicar(entry_elem, persisted_id),
        )

    def clave_de_aviso(self, raw: RawNotice) -> str | None:
        """``id_externo`` del aviso, para reconocerlo en la DLQ si no parsea."""
        from scraper.codice_parser import clave_de_entry

        entry, _ = raw.payload
        return clave_de_entry(entry, prefijo=SOURCE_ID)

    def contadores_de_descarte(self) -> dict[str, int]:
        """Entradas con NIF vigilado descartadas por no traer órgano."""
        return {f"{SOURCE_ID}_sin_identificador_de_organo": self._sin_organo}

    def new_cursor(self) -> dict[str, Any] | None:
        """Cursor propio de este carril, separado del radar tecnológico.

        Con un hueco a medias, ``last_seen_updated`` no se mueve y
        ``last_entry_id`` guarda por dónde seguir (``siguiente``) y a qué fecha
        saltará el cursor al cerrarlo (``hasta``, lo más nuevo de la primera
        pasada). Lo publicado entretanto se lee después de cerrar el hueco.
        """
        from scraper.atom_live import cursor_siguiente

        hasta = self._hueco["hasta"] if self._hueco else self._meta.get("newest_updated")
        if siguiente := self._meta.get("next_url"):
            return {
                "last_seen_updated": self._last_seen_updated,
                "last_entry_id": json.dumps({"siguiente": siguiente, "hasta": hasta}),
            }
        if self._hueco:
            # Sin etag: el de esta pasada es de una página de archivo, no de la primera.
            return {"last_seen_updated": hasta or self._last_seen_updated}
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
        self._ultima = ""

    def cubre(self, hasta: str) -> bool:
        """¿Lo leído del ZIP llega hasta *hasta*? De un mes anterior basta con que exista.

        El ZIP del mes en curso se regenera de madrugada y llega hasta ayer.
        """
        from scraper.atom_live import _posterior

        return bool(self._ultima) and (
            f"{self.year}-{self.month:02d}" < hasta[:7] or not _posterior(hasta, self._ultima)
        )

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Descarga el ZIP mensual solo cuando existe al menos un NIF vigilado."""
        if not self._watched_nifs:
            log.info("watched_company_awards_no_watched_nifs")
            return

        from scraper.atom_live import _entry_updated, _posterior
        from scraper.bulk_downloader import download_month, iter_xml_files
        from scraper.connectors.placsp import _iter_atom_entries

        self._del_zip = True

        zip_path = download_month(self.year, self.month, force=self.force)
        if zip_path is None:
            log.info("watched_company_awards_bulk_not_published", year=self.year, month=self.month)
            return
        for _filename, content in iter_xml_files(zip_path):
            for entry_elem, _ in _iter_atom_entries(content):
                updated = _entry_updated(entry_elem)
                if updated and (not self._ultima or _posterior(updated, self._ultima)):
                    self._ultima = updated
                yield RawNotice(
                    natural_id=f"{self.year}{self.month:02d}", payload=(entry_elem, None)
                )

    def new_cursor(self) -> dict[str, Any] | None:
        return None


class PlacspWatchedCompanyAwardsCompartidoConnector(PlacspWatchedCompanyAwardsConnector):
    """La misma ingesta sobre lo que ya descargó la pasada de PLACSP."""

    def __init__(self, watched_nifs: Iterable[str], pasada: PasadaAtom) -> None:
        super().__init__(watched_nifs)
        self._pasada = pasada

    def fetch(self, cursor: Mapping[str, str | None] | None) -> Iterator[RawNotice]:
        """Emite las entradas de la pasada y encola los meses que no cubre."""
        from scraper.atom_live import cursor_de_partida

        partida = cursor_de_partida(cursor, fuente_del_feed=PLACSP_SOURCE_ID)
        self._last_seen_updated = str(partida.get("last_seen_updated") or "") or None
        if not self._watched_nifs:
            return
        if self.new_cursor():
            self._encolar_lo_anterior_a_la_pasada()
        for entry_elem, updated_str in self._pasada.entradas:
            yield RawNotice(natural_id=updated_str or "unknown", payload=(entry_elem, updated_str))

    def _encolar_lo_anterior_a_la_pasada(self) -> None:
        """Deja en la DLQ los meses entre este cursor y el punto del que partió la pasada.

        El cursor va a saltar ese tramo. Los reintenta ``scrape-bulk.yml`` desde
        el ZIP del mes; el carril diario, no (``scheduler/dlq_retry.py``).
        """
        from db.dlq import record_failure
        from scraper.atom_live import _posterior

        propio, desde = self._last_seen_updated, self._pasada.desde
        if not propio or not desde or not _posterior(desde, propio):
            return
        log.warning("watched_company_awards_hueco_encolado", cursor=propio, hasta=desde)
        mes, ultimo = datetime.fromisoformat(propio).date().replace(day=1), desde[:7]
        while f"{mes:%Y-%m}" <= ultimo:
            if not record_failure(
                None,
                f"{SOURCE_ID}_bulk_{mes:%Y%m}",
                RuntimeError(f"tramo del feed sin leer: de {propio} a {desde}"),
                scope=f"{AMBITO_HUECO}{desde}",
            ):
                raise RuntimeError("tramo sin encolar en la DLQ: el cursor no puede saltarlo")
            mes = (mes + timedelta(days=31)).replace(day=1)

    def new_cursor(self) -> dict[str, object] | None:
        """El que deja la pasada; ``None`` si avanzar daría por leído algo que no lo está.

        No avanza si la pasada no llegó a su cursor, si no partía de ninguno
        (leyó una sola página) o si el propio ya va por delante.
        """
        from scraper.atom_live import _posterior, cursor_siguiente

        siguiente = cursor_siguiente(self._pasada.meta, self._pasada.desde)
        if siguiente is None or self._pasada.incompleta:
            return None
        propio = self._last_seen_updated
        if propio and (
            self._pasada.desde is None
            or _posterior(propio, str(siguiente["last_seen_updated"] or ""))
        ):
            return None
        return siguiente


def compartir_pasada(pasada: PasadaAtom) -> None:
    """Busca las empresas vigiladas en lo que la pasada de PLACSP acaba de descargar.

    El feed trae unas seis páginas al día y a la lectura propia de este carril le
    cabía una por pasada: no se ponía al día (2026-12-24). La llama quien mueve el
    cursor de ``placsp``. Corre también sin empresas vigiladas, para que el cursor
    avance y la primera que se vigile no encole los meses en que no hubo ninguna.

    Nunca lanza: la ingesta de PLACSP ya terminó. Si falla, la lectura propia
    (:func:`ejecutar`) ve su cursor por detrás y lee el feed.
    """
    from db.repositories.watched_companies import WatchedCompanyRepository
    from scraper.connectors.base import run_connector

    try:
        nifs = WatchedCompanyRepository().list_canonical_nifs()
        run_connector(PlacspWatchedCompanyAwardsCompartidoConnector(nifs, pasada))
    except Exception:
        _contar_error("pasada_compartida")
        log.warning("watched_company_awards_pasada_compartida_fallida", exc_info=True)


def _al_dia_con_placsp() -> bool:
    """¿La pasada compartida ya dejó este cursor donde el de PLACSP, o más allá?"""
    from db.database import get_cursor
    from scraper.atom_live import _posterior, cursor_de_partida

    partida = cursor_de_partida(get_cursor(SOURCE_ID), fuente_del_feed=PLACSP_SOURCE_ID)
    propio = partida.get("last_seen_updated")
    placsp = cursor_de_partida(get_cursor(PLACSP_SOURCE_ID)).get("last_seen_updated")
    return bool(propio and placsp) and not _posterior(str(placsp), str(propio))


def ejecutar() -> ConnectorRunResult | None:
    """Una pasada con lectura propia del feed; ``None`` si no hace falta.

    Es el respaldo de :func:`compartir_pasada`: sin NIF vigilados, o con el cursor
    ya al día, no se descarga nada. La usan ``main`` y el carril diario del worker
    (``scheduler/jobs/daily_atom.py``). No abre ni cierra la BD: el worker
    comparte el pool con la cola, y ``close_pool()`` se la llevaría por delante.
    """
    from db.repositories.watched_companies import WatchedCompanyRepository
    from scraper.connectors.base import run_connector

    watched_nifs = WatchedCompanyRepository().list_canonical_nifs()
    if not watched_nifs or _al_dia_con_placsp():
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

    from db.repositories.watched_companies import WatchedCompanyRepository
    from scraper.connectors.base import correr_cli, run_connector

    def pasada() -> ConnectorRunResult | None:
        if args.bulk:
            nifs = WatchedCompanyRepository().list_canonical_nifs()
            year, month = args.bulk
            bulk = PlacspWatchedCompanyAwardsBulkConnector(year, month, nifs, force=args.force)
            resultado = run_connector(bulk) if nifs else None
        else:
            resultado = ejecutar()
        if resultado is None:
            log.info(
                "watched_company_awards_nada_que_leer",
                motivo="0 NIF canónicos vigilados, o ya leído en la pasada de PLACSP",
            )
        return resultado

    return correr_cli(pasada)


if __name__ == "__main__":
    raise SystemExit(main())
