"""Conectores PLACSP sobre el contrato Connector (ADR-009, F2).

Dos conectores independientes que comparten _PlacspParseCore:

- PlacspAtomConnector  : feed ATOM en vivo (incremental por cursor etag/updated)
- PlacspBulkConnector  : descarga ZIPs mensuales (paramétrico por mes, cursor=None)

``id_externo = placsp:<órgano>:<ContractFolderID>`` (RFC
``2026-10-24-rfc-identidad-placsp-organo-expediente``, fase B; ADR-038): el
número de expediente lo teclea cada órgano y se repite entre órganos, así que
la clave lo acota con el ``ID_PLATAFORMA`` del órgano (respaldo ``NIF`` y
``DIR3``). El prefijo es de la familia, no del carril: el feed vivo y el ZIP
escriben la **misma** fila, y ``fuente = "placsp"`` o ``"bulk_YYYYMM"`` dice
cuál la refrescó por última vez (misma convención que pipeline.py). Una entrada
sin órgano se descarta y se cuenta (``placsp_sin_identificador_de_organo``).
Hasta la fase B la clave era el ``ContractFolderID`` sin prefijo y dos órganos
con el mismo número se pisaban; ``v164_identidad_placsp_rekey`` llevó las filas
escritas a la clave nueva.
"""

from __future__ import annotations

from collections import Counter
from itertools import batched
from typing import TYPE_CHECKING, Any

from db.upsert import Adjudicacion, DocumentoReferencia, Licitacion, Lote
from observability import get_logger
from scraper.connectors.base import ParsedTender, RawNotice
from scraper.resilience import PlazoAgotadoError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from scraper.atom_live import PasadaAtom

log = get_logger(__name__)

SOURCE_ID = "placsp"


# ── Núcleo de parseo compartido ───────────────────────────────────────────────


class _PlacspParseCore:
    """Parseo CODICE/UBL y fallback ML — compartido por Atom y Bulk.

    No tiene estado de cursor propio. Solo transforma un ``entry`` lxml en
    un ``ParsedTender`` (o None si no es relevante).

    El fallback ML (``_ml_classify_entry``) vive aquí; el contrato de
    ``parse()`` no cambia si el ML no está disponible.

    Una entry que la puerta tecnológica descarta se ingiere igual, entera, si
    algún aviso TED enlaza su expediente (``esperadas``; ver
    :class:`EsperadasPorTed`): TED ya la dio por tecnología por su CPV, y sin
    la fila de PLACSP el contrato solo se veía con lo poco que publica TED. Vale
    también cuando el CPV principal de PLACSP es de otro sector y el de TED no: la
    fila de TED se esconde detrás de la de PLACSP, y sin ella no quedaría ninguna.

    La clave acotada por órgano se pone aquí, antes de copiar el id a las
    hijas (``scraper.codice_parser.acotar_por_organo``). ``prefijo`` y
    ``esquemas`` cambian para agregadas (``placsp_agregadas``, ``ID_OC_PLAT``).
    """

    def __init__(
        self,
        *,
        prefijo: str = SOURCE_ID,
        esquemas: tuple[str, ...] | None = None,
    ) -> None:
        from scraper.codice_parser import ESQUEMAS_ORGANO_PLACSP

        self.esperadas = EsperadasPorTed()
        self.prefijo = prefijo
        self.esquemas = esquemas or ESQUEMAS_ORGANO_PLACSP
        #: Descartes por falta de órgano y claves hechas con un esquema de
        #: respaldo; el conector los expone en ``contadores_de_descarte``.
        self.contadores: Counter[str] = Counter()

    def contadores_de_descarte(self) -> dict[str, int]:
        """Lo descartado, y cuántas claves se hicieron con cada esquema de respaldo."""
        return {
            f"{self.prefijo}_sin_identificador_de_organo": self.contadores["sin_organo"],
            f"{self.prefijo}_cpv_de_otro_sector": self.contadores["otro_sector"],
            **{
                f"{self.prefijo}_organo_por_respaldo_{esquema.lower()}": self.contadores[esquema]
                for esquema in self.esquemas[1:]
            },
        }

    def clave_de_aviso(self, raw: RawNotice) -> str | None:
        """``id_externo`` del aviso, para reconocerlo en la DLQ si no parsea."""
        from scraper.codice_parser import clave_de_entry

        entry, _ = raw.payload
        return clave_de_entry(entry, prefijo=self.prefijo, esquemas=self.esquemas)

    def parse_entry_elem(
        self,
        entry_elem: Any,
        *,
        fuente: str,
        updated_str: str | None = None,
    ) -> ParsedTender | None:
        """Parsea un elemento lxml ``<entry>`` ATOM.

        Retorna un ``ParsedTender`` si la entry es relevante, o ``None`` para
        descartarla: ni la puerta tecnológica ni su CPV la dan por informática, o el
        CPV principal es de otro sector y nada la sostiene: ni otro CPV, ni un aviso TED
        del radar, ni una persona.
        """
        from scraper.codice_parser import (
            NS,
            acotar_por_organo,
            adscripcion_de_entry,
            cpvs_del_proyecto,
            parse_adjudicaciones,
            parse_document_references,
            parse_entry,
            parse_entry_unfiltered,
            parse_lotes,
            parse_modificaciones,
            parse_resultados_sin_adjudicar,
        )
        from scraper.lineage import current_filter_version
        from scraper.pipeline import (
            INCLUSION_KEYWORD,
            INCLUSION_ML_RESCUE,
            INCLUSION_REFERENCIA_TED,
            _ml_classify_entry,
        )
        from scraper.puerta_tecnologica import MOTIVO_OTRO_CPV_TI, es_de_otro_sector, tiene_cpv_ti
        from scraper.reglas_guardadas import se_queda

        try:
            lic: Licitacion | None = parse_entry(entry_elem)
            inclusion_reason = INCLUSION_KEYWORD
            if lic is None:
                # Entradas TI sin keywords: quedan como universo CPV, o como
                # rescate si el multi-tecnología reconoce una práctica activa.
                lic = _ml_classify_entry(entry_elem)
                if lic is not None:
                    inclusion_reason = lic.inclusion_reason or INCLUSION_ML_RESCUE
            enlaces = entry_elem.xpath("./atom:link/@href", namespaces=NS)
            enlace = str(enlaces[0]) if enlaces else None
            if lic is None:
                if not self.esperadas.espera(enlace):
                    return None
                # Un aviso TED la espera: entera, con lotes, criterios e importes,
                # para que el emparejamiento por `idEvl` la haga canónica.
                lic = parse_entry_unfiltered(entry_elem)
                if lic is None:
                    return None
                inclusion_reason = INCLUSION_REFERENCIA_TED
            # La clave va antes de parsear adjudicaciones y lotes, que heredan el id.
            organo = acotar_por_organo(
                lic, entry_elem, prefijo=self.prefijo, esquemas=self.esquemas
            )
            if es_de_otro_sector(lic.cpv, lic.titulo):
                if inclusion_reason != INCLUSION_REFERENCIA_TED and tiene_cpv_ti(
                    " ".join(cpvs_del_proyecto(entry_elem))
                ):
                    inclusion_reason = MOTIVO_OTRO_CPV_TI
                elif not (self.esperadas.espera(enlace) or se_queda(lic.id_externo)):
                    self.contadores["otro_sector"] += 1
                    return None
            if organo is None:
                self.contadores["sin_organo"] += 1
                log.warning(
                    "placsp_sin_identificador_de_organo",
                    prefijo=self.prefijo,
                    expediente=lic.id_externo,
                    organo=lic.organo_contratacion,
                )
                return None
            if organo.esquema != self.esquemas[0]:
                self.contadores[organo.esquema] += 1
            lic.filter_version = current_filter_version()
            lic.inclusion_reason = inclusion_reason
            lic.analysis_universe = "technology_observed"

            # Anotar fecha_actualizacion_fuente desde el <updated> del feed
            if updated_str:
                lic.fecha_actualizacion_fuente = updated_str

            # La fuente se sobreescribe para que coincida con el conector
            lic.fuente = fuente

            adjs: list[Adjudicacion] = parse_adjudicaciones(entry_elem, lic.id_externo)
            docs: list[DocumentoReferencia] = parse_document_references(entry_elem)
            # El plazo común se resuelve al leer: si se rectifica no queda una copia obsoleta.
            lotes: list[Lote] = parse_lotes(entry_elem, lic.id_externo)
            return ParsedTender(
                licitacion=lic,
                adjudicaciones=adjs,
                sin_adjudicar=parse_resultados_sin_adjudicar(entry_elem, lic.id_externo),
                documentos=docs,
                lotes=lotes,
                modificaciones=parse_modificaciones(entry_elem, lic.id_externo),
                adscripcion=adscripcion_de_entry(entry_elem, organo.valor, esquemas=self.esquemas),
            )

        except Exception as exc:
            log.debug("placsp_parse_entry_failed", error=str(exc))
            raise  # el caller (run_connector) lo envía a DLQ


class EsperadasPorTed:
    """Expedientes de PLACSP que algún aviso TED enlaza por ``idEvl``.

    TED entra por cualquier CPV 48/72 del aviso; PLACSP, por el principal y las
    palabras clave. Así que un aviso TED puede enlazar un expediente que la
    puerta de PLACSP descarta, y sin esa fila el contrato se quedaba con la
    versión de TED: sin lotes, sin criterios, sin importes por lote. PLACSP
    re-emite la entry al registrar el anuncio en el DOUE (93 de 94 pares
    medidos se actualizaron el día del anuncio TED o después), así que basta
    con reconocerla cuando pasa.

    Cuenta también los avisos ya emparejados: la fila de PLACSP que entró así
    tiene que seguir refrescándose (adjudicación, rectificaciones) cuando su
    entry vuelve a pasar.

    El mapa se carga una vez, perezosamente, con la primera entry descartada:
    un run sin descartes —o un test que parsea una entry suelta— no toca la BD.
    Si la carga falla queda vacío para el resto de la pasada; nunca tumba el
    parseo.
    """

    def __init__(self, cargar: Callable[[], Iterable[str]] | None = None) -> None:
        self._cargar = cargar or _urls_ted_con_id_evl
        self._id_evls: frozenset[str] | None = None

    def espera(self, url_entry: str | None) -> bool:
        """``True`` si algún aviso TED enlaza la entry de *url_entry*."""
        from services.dedupe import id_evl_de_url

        evl = id_evl_de_url(url_entry)
        if evl is None:
            return False
        if self._id_evls is None:
            try:
                self._id_evls = frozenset(
                    e for url in self._cargar() if (e := id_evl_de_url(url)) is not None
                )
            except Exception as e:
                log.warning("placsp_esperadas_por_ted_no_disponible", error=str(e))
                self._id_evls = frozenset()
        return evl in self._id_evls


def _urls_ted_con_id_evl() -> list[str]:
    from db.repositories import dedupe as dedupe_repo

    return dedupe_repo.urls_ted_con_id_evl()


# ── Conector ATOM live ────────────────────────────────────────────────────────


class PlacspAtomConnector:
    """Conector incremental sobre el feed ATOM en vivo de PLACE.

    Implementa el contrato ``Connector`` (ADR-009).

    ``source_id = "placsp"`` — mismo que usaba el pipeline legacy para el
    cursor diario. El runner genérico (``run_connector``) avanza el cursor
    con ``new_cursor()`` solo si la ejecución termina sin error fatal.

    ``presupuesto_s`` acorta el recorrido del feed; ``None`` es el de
    ``scraper.atom_live``. ``plazo_agotado`` dice si se acabó sin completar ni la
    primera página: la pasada falla, pero el feed no está caído. ``pasada`` es lo
    descargado, antes del filtro de tecnología: lo lee también el carril de
    empresas vigiladas (``watched_company_awards.compartir_pasada``).
    """

    source_id: str = SOURCE_ID

    def __init__(self, *, presupuesto_s: float | None = None) -> None:
        self._presupuesto_s = presupuesto_s
        self.plazo_agotado = False
        self.pasada: PasadaAtom | None = None
        self._meta: dict[str, Any] = {}
        self._last_seen_updated: str | None = None
        self._core = _PlacspParseCore()

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Pagina el feed ATOM y emite entries como ``RawNotice``.

        El ``payload`` de cada ``RawNotice`` es una tupla
        ``(entry_lxml_elem, updated_str)`` para que ``parse`` pueda
        anotar ``fecha_actualizacion_fuente``.
        """
        from scraper.atom_live import PasadaAtom, cursor_de_partida, iter_live_entries

        cursor = cursor_de_partida(cursor)
        last_seen_updated = self._last_seen_updated = cursor.get("last_seen_updated")

        # El etag y el last_modified del cursor van con la primera página: un 304
        # termina la pasada sin leer nada y los devuelve en ``meta``.
        try:
            entries, self._meta = iter_live_entries(
                last_seen_updated=last_seen_updated,
                etag=cursor.get("etag"),
                last_modified=cursor.get("last_modified"),
                presupuesto_s=self._presupuesto_s,
            )
        except PlazoAgotadoError:
            self.plazo_agotado = True
            raise
        self.pasada = PasadaAtom(entries, self._meta, last_seen_updated)

        for entry_elem, updated_str in entries:
            yield RawNotice(
                natural_id=updated_str or "unknown",
                payload=(entry_elem, updated_str),
            )

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        entry_elem, updated_str = raw.payload
        return self._core.parse_entry_elem(
            entry_elem,
            fuente=SOURCE_ID,
            updated_str=updated_str or None,
        )

    def clave_de_aviso(self, raw: RawNotice) -> str | None:
        return self._core.clave_de_aviso(raw)

    def contadores_de_descarte(self) -> dict[str, int]:
        """Entradas sin órgano y claves por esquema de respaldo (ver ``_PlacspParseCore``)."""
        return self._core.contadores_de_descarte()

    def new_cursor(self) -> dict[str, Any] | None:
        """Cursor con el timestamp más nuevo visto + etag/last_modified.

        No avanza si la pasada agotó el tope de páginas o de tiempo sin llegar al
        cursor (ver :func:`scraper.atom_live.cursor_siguiente`).
        """
        from scraper.atom_live import cursor_siguiente

        return cursor_siguiente(self._meta, self._last_seen_updated)


# ── Conector Bulk mensual ─────────────────────────────────────────────────────


class PlacspBulkConnector:
    """Conector para descarga de ZIPs mensuales de PLACE.

    Implementa el contrato ``Connector`` (ADR-009) en modo "no-cursor":
    ``new_cursor()`` devuelve ``None`` porque el bulk es idempotente por diseño
    (el upsert absorbe re-ejecuciones) y la parametrización es por mes, no por
    cursor incremental.

    Args:
        year: Año del mes a descargar.
        month: Mes (1-12) a descargar.
        force: Si True, re-descarga aunque el ZIP ya esté cacheado.
        solo_cpv: Prefijos CPV; si se dan, solo se parsean las entries con algún
            CPV del proyecto que empiece por uno de ellos. Es para el backfill
            de una familia que acaba de entrar en el universo (la 32, el
            2026-10-30): reingerir el mes entero pasa de dos horas y vuelve a
            escribir lo que ya estaba. Lo que pasa el filtro sigue la regla de
            siempre, así que no entra nada que la ingesta viva no admitiría.
        solo_existentes: Relee el mes para corregir lo guardado, sin meter expedientes
            que no estén en la base (``scraper.connectors.base._es_relectura``).
    """

    def __init__(
        self,
        year: int,
        month: int,
        *,
        force: bool = False,
        solo_cpv: tuple[str, ...] = (),
        solo_existentes: bool = False,
    ) -> None:
        if not (1 <= month <= 12):
            raise ValueError(f"month must be 1-12, got {month}")
        if year < 2000:
            raise ValueError(f"year must be >= 2000, got {year}")
        self.year = year
        self.month = month
        self.force = force
        self.solo_cpv = solo_cpv
        self.relectura = self.solo_existentes = solo_existentes
        self._core = _PlacspParseCore()

    #: Un mes se relee cuando el ATOM ya pudo traer algo posterior
    #: (``scraper.connectors.base._LoteDeIngesta._quitar_las_ya_superadas``).
    conserva_version_mas_nueva = True

    @property
    def source_id(self) -> str:
        return f"bulk_{self.year}{self.month:02d}"

    @property
    def pasada_id(self) -> str:
        """Con ``solo_cpv`` la pasada no lee el mes entero, y se apunta aparte."""
        parte = f"cpv_{'_'.join(self.solo_cpv)}_" if self.solo_cpv else ""
        return f"{parte}{self.source_id}"

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Descarga el ZIP y emite entries XML como ``RawNotice``.

        El cursor se ignora (el bulk es paramétrico, no incremental).
        El anti ZIP-bomb de ``iter_xml_files`` permanece intacto.
        """
        from scraper.bulk_downloader import download_month, iter_xml_files

        zip_path = download_month(self.year, self.month, force=self.force)
        if zip_path is None:
            log.info(
                "placsp_bulk_not_published",
                year=self.year,
                month=self.month,
            )
            return

        for filename, content in iter_xml_files(zip_path):
            log.debug("placsp_bulk_xml_start", filename=filename)
            try:
                for indice, (entry_elem, _) in enumerate(_iter_atom_entries(content)):
                    yield RawNotice(
                        natural_id=_natural_id_en_xml(filename, entry_elem, indice),
                        payload=(entry_elem, None),
                    )
            except Exception as exc:
                log.warning(
                    "placsp_bulk_xml_parse_error",
                    filename=filename,
                    error=str(exc),
                )
                raise

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        entry_elem, updated_str = raw.payload
        if self.solo_cpv:
            from scraper.codice_parser import cpvs_del_proyecto

            if not any(c.startswith(self.solo_cpv) for c in cpvs_del_proyecto(entry_elem)):
                return None
        fuente = self.source_id
        return self._core.parse_entry_elem(
            entry_elem,
            fuente=fuente,
            updated_str=updated_str,
        )

    def clave_de_aviso(self, raw: RawNotice) -> str | None:
        return self._core.clave_de_aviso(raw)

    def contadores_de_descarte(self) -> dict[str, int]:
        """Entradas sin órgano y claves por esquema de respaldo (ver ``_PlacspParseCore``)."""
        return self._core.contadores_de_descarte()

    def new_cursor(self) -> dict[str, Any] | None:
        """Bulk no avanza cursor — la parametrización es por mes."""
        return None


# ── Helpers internos ──────────────────────────────────────────────────────────

_ATOM_ID_TAG = "{http://www.w3.org/2005/Atom}id"
_CFS_ID_XPATH = "./cacext:ContractFolderStatus/cbc:ContractFolderID"


def _natural_id_en_xml(filename: str, entry_elem: object, indice: int) -> str:
    """Identificador único de un aviso dentro de un XML para la DLQ.

    Incluye el identificador del aviso (``<atom:id>`` o ``ContractFolderID``)
    o el índice de entrada cuando no se pudo leer, evitando que múltiples
    avisos fallidos del mismo XML compartan ``payload_ref`` y se pisen.
    """
    entry_id: str | None = None
    findtext = getattr(entry_elem, "findtext", None)
    if callable(findtext):
        try:
            bruto = findtext(_ATOM_ID_TAG)
            if isinstance(bruto, str) and bruto.strip():
                entry_id = bruto.strip()
        except Exception:
            entry_id = None
    if entry_id is None:
        try:
            from scraper.codice_parser import _text

            entry_id = _text(entry_elem, _CFS_ID_XPATH)
        except Exception:
            entry_id = None
    return f"{filename}#{entry_id or f'entry-{indice}'}"


def anotar_existentes(
    avisos: Iterable[RawNotice],
    clave: Callable[[RawNotice], str | None],
    existentes: dict[str, bool],
) -> Iterator[RawNotice]:
    """Reemite *avisos* tras anotar en *existentes*, por lotes, si su clave ya está en BD.

    Una clave se mira una vez: lo que escribe la propia pasada no cuenta como existente.
    """
    from db.repositories import dedupe as dedupe_repo

    for lote in batched(avisos, 500, strict=False):
        claves = {c: False for a in lote if (c := clave(a)) is not None and c not in existentes}
        if claves:
            existentes |= claves
            existentes |= {str(f["id_externo"]): True for f in dedupe_repo.filas_por_id([*claves])}
        yield from lote


def ya_existe(id_externo: str, existentes: dict[str, bool]) -> bool:
    """Lo que anotó :func:`anotar_existentes`.

    Una entry sin ``ContractFolderID`` no da clave hasta parsearla: se mira aquí.
    """
    if id_externo not in existentes:
        from db.repositories import dedupe as dedupe_repo

        existentes[id_externo] = bool(dedupe_repo.filas_por_id([id_externo]))
    return existentes[id_externo]


def _iter_atom_entries(content: bytes) -> Iterator[tuple[Any, None]]:
    """Parsea un XML ATOM y emite sus ``<entry>`` como elementos lxml.

    Elementos crudos y no ``Licitacion``: el parse lo hace el Connector.
    """
    from lxml import etree

    ATOM_NS = "http://www.w3.org/2005/Atom"
    # huge_tree=False (default): mantiene límites de profundidad y tamaño de
    # lxml para prevenir ataques XML bomb. resolve_entities=False y
    # no_network=True previenen ataques XXE (XML External Entity).
    parser = etree.XMLParser(huge_tree=False, recover=True, resolve_entities=False, no_network=True)
    root = etree.fromstring(content, parser=parser)
    for entry in root.findall(f"{{{ATOM_NS}}}entry"):
        yield entry, None
