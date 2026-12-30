"""Reproceso dirigido: los expedientes de PLACSP que esperan los avisos TED sin pareja.

Uso::

  python -m scraper.reproceso_ted --desde 2026-09 --hasta 2026-10            # cuenta
  python -m scraper.reproceso_ted --desde 2026-09 --hasta 2026-10 --aplicar  # escribe

Desde el 2026-11-04 el conector de PLACSP ingiere entera la entry que la puerta
tecnológica descartaría si un aviso TED enlaza su ``idEvl``
(``scraper.connectors.placsp.EsperadasPorTed``). Eso solo alcanza a lo que el
ATOM publica a partir de ese día: los avisos TED anteriores cuyo expediente
PLACSP ya no vuelve a publicar se quedaban sin él. Este reproceso los busca en
los ZIP mensuales.

De cada ZIP solo se parsean las entries cuyo ``idEvl`` enlaza un aviso TED sin
pareja (``db.repositories.dedupe.ted_sin_pareja_con_id_evl``), y se escriben
con el mismo camino que el bulk (``run_connector``: licitación, lotes,
adjudicaciones, documentos y el cierre del lote). Tras el último mes,
``reemparejar_ted_por_id_evl`` las hace canónicas.

**Nunca pisa una fila que ya existe.** La versión del ZIP mensual puede ser más
vieja que la que ya trajo el ATOM, y aquí solo interesa lo que falta: una entry
cuyo expediente ya está en la BD se salta. Los meses se recorren del más
nuevo al más viejo: la primera versión que se escribe es la más reciente, y los
meses anteriores la encuentran ya escrita. Repetir el reproceso no cambia nada.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from observability import configure_logging, get_logger
from scraper import bulk_downloader
from scraper.connectors.placsp import PlacspBulkConnector
from scraper.reproceso_lotes import meses_entre
from scraper.resilience import PlazoAgotadoError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from scraper.connectors.base import ParsedTender, RawNotice

log = get_logger(__name__)

_TAMANO_LOTE_EXISTENCIA = 500


def id_evls_esperados() -> frozenset[str]:
    """``idEvl`` de los avisos TED que siguen sin pareja."""
    from db.repositories import dedupe as dedupe_repo
    from services.dedupe import id_evl_de_url

    return frozenset(
        evl
        for fila in dedupe_repo.ted_sin_pareja_con_id_evl()
        if (evl := id_evl_de_url(fila.get("url"))) is not None
    )


def _ya_existe(id_externo: str) -> bool:
    from scraper.connectors.placsp import ids_existentes_en_bd

    return bool(ids_existentes_en_bd([id_externo]))


_YA_EXISTE_DEFECTO = _ya_existe


class BulkEsperadasPorTed(PlacspBulkConnector):
    """El ZIP de un mes, reducido a las entries que espera un aviso TED sin pareja."""

    def __init__(
        self,
        year: int,
        month: int,
        objetivo: frozenset[str],
        *,
        ya_existe: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__(year, month)
        self._objetivo = objetivo
        self._ya_existe = ya_existe or _ya_existe
        self._existencia_cache: dict[str, bool] = {}
        self.candidatas = 0
        self.ya_existian = 0
        self.escribibles = 0

    @property
    def pasada_id(self) -> str:
        """Lee unas decenas de avisos del mes: su verde no es el del mes."""
        return f"ted_{self.source_id}"

    def _usa_lookup_por_lote(self) -> bool:
        return self._ya_existe is _YA_EXISTE_DEFECTO and _ya_existe is _YA_EXISTE_DEFECTO

    def _es_objetivo(self, raw: RawNotice) -> bool:
        from scraper.codice_parser import NS
        from services.dedupe import id_evl_de_url

        entry, _ = raw.payload
        enlaces = entry.xpath("./atom:link/@href", namespaces=NS)
        return id_evl_de_url(str(enlaces[0]) if enlaces else None) in self._objetivo

    def _precargar_existencia(self, candidatas: Sequence[RawNotice]) -> None:
        if not candidatas or not self._usa_lookup_por_lote():
            return
        from scraper.codice_parser import clave_de_entry
        from scraper.connectors.placsp import ids_existentes_en_bd

        pendientes: list[str] = []
        vistos: set[str] = set()
        for aviso in candidatas:
            entry, _ = aviso.payload
            clave = clave_de_entry(entry)
            if clave is None or clave in self._existencia_cache or clave in vistos:
                continue
            vistos.add(clave)
            pendientes.append(clave)
        if not pendientes:
            return
        presentes = ids_existentes_en_bd(pendientes, tamano_lote=_TAMANO_LOTE_EXISTENCIA)
        for clave in pendientes:
            self._existencia_cache[clave] = clave in presentes

    def _existe(self, id_externo: str) -> bool:
        if not self._usa_lookup_por_lote():
            comprobador = (
                self._ya_existe if self._ya_existe is not _YA_EXISTE_DEFECTO else _ya_existe
            )
            return comprobador(id_externo)
        cached = self._existencia_cache.get(id_externo)
        if cached is not None:
            return cached
        from scraper.connectors.placsp import ids_existentes_en_bd

        existe = id_externo in ids_existentes_en_bd([id_externo])
        self._existencia_cache[id_externo] = existe
        return existe

    def fetch(self, cursor: dict[str, object] | None) -> Iterator[RawNotice]:
        if not self._usa_lookup_por_lote():
            yield from super().fetch(cursor)
            return
        lote: list[RawNotice] = []
        for raw in super().fetch(cursor):
            try:
                es_candidata = self._es_objetivo(raw)
            except Exception:
                # Un aviso malformado pasa a ``parse()`` para ir a la DLQ en vez de cortar ``fetch``.
                yield raw
                continue
            if not es_candidata:
                yield raw
                continue
            lote.append(raw)
            if len(lote) >= _TAMANO_LOTE_EXISTENCIA:
                self._precargar_existencia(lote)
                yield from lote
                lote.clear()
        if lote:
            self._precargar_existencia(lote)
            yield from lote

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        if not self._es_objetivo(raw):
            return None
        self.candidatas += 1
        parsed = super().parse(raw)
        if parsed is None:
            return None
        if self._existe(parsed.licitacion.id_externo):
            self.ya_existian += 1
            return None
        self.escribibles += 1
        return parsed

    def contadores_de_descarte(self) -> dict[str, int]:
        return {
            "reproceso_ted_candidatas": self.candidatas,
            "reproceso_ted_ya_existian": self.ya_existian,
            **super().contadores_de_descarte(),
        }


class MesesSinLeerError(RuntimeError):
    """El ZIP de estos meses no se pudo leer entero."""


@dataclass
class ResumenReprocesoTed:
    objetivo: int = 0
    meses: int = 0
    candidatas: int = 0
    ya_existian: int = 0
    escribibles: int = 0
    nuevas: int = 0
    emparejadas: int = 0


def reprocesar(desde: str, hasta: str, *, aplicar: bool) -> ResumenReprocesoTed:
    """Recorre el rango, del mes más nuevo al más viejo; con ``aplicar`` escribe.

    Si algún mes no se pudo leer entero, lanza :class:`MesesSinLeerError` al
    acabar los demás: ``run_connector`` captura el fallo y, sin mirarlo, el
    reproceso se daba por hecho sin haber leído nada.
    """
    from scraper.connectors.base import run_connector

    sin_leer: list[str] = []
    objetivo = id_evls_esperados()
    resumen = ResumenReprocesoTed(objetivo=len(objetivo))
    log.info("reproceso_ted_inicio", desde=desde, hasta=hasta, objetivo=len(objetivo))
    if not objetivo:
        return resumen

    for year, month in reversed(meses_entre(desde, hasta)):
        conector = BulkEsperadasPorTed(year, month, objetivo)
        if aplicar:
            # El ZIP queda en disco para el conector, que apuntaría como fallo de la
            # fuente un corte que es de quien llama. Los demás fallos los apunta él, que
            # vuelve a pedir el ZIP.
            try:
                bulk_downloader.download_month(year, month)
            except PlazoAgotadoError:
                raise
            except Exception:
                log.debug("reproceso_ted_zip_no_descargado", exc_info=True)
            resultado = run_connector(conector)
            resumen.nuevas += resultado.nuevas
            if resultado.fetch_failed:
                sin_leer.append(f"{year}-{month:02d}")
        else:
            for raw in conector.fetch(None):
                conector.parse(raw)
        resumen.meses += 1
        resumen.candidatas += conector.candidatas
        resumen.ya_existian += conector.ya_existian
        resumen.escribibles += conector.escribibles
        log.info(
            "reproceso_ted_mes",
            year=year,
            month=month,
            candidatas=conector.candidatas,
            ya_existian=conector.ya_existian,
            escribibles=conector.escribibles,
            aplicar=aplicar,
        )

    if aplicar and resumen.escribibles:
        from services.dedupe import reemparejar_ted_por_id_evl

        resumen.emparejadas = reemparejar_ted_por_id_evl().confirmados
    if sin_leer:
        raise MesesSinLeerError(", ".join(sin_leer))
    return resumen


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    p.add_argument("--desde", required=True, help="Primer mes, YYYY-MM")
    p.add_argument("--hasta", required=True, help="Último mes, YYYY-MM (incluido)")
    p.add_argument("--aplicar", action="store_true", help="Escribir en la BD (sin él solo cuenta)")
    args = p.parse_args(argv)
    configure_logging()
    resumen = reprocesar(args.desde, args.hasta, aplicar=args.aplicar)
    log.info("reproceso_ted_fin", aplicar=args.aplicar, **vars(resumen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
