"""Base conservadora para feeds RSS autonómicos de contratación.

Los RSS se tratan como cobertura de descubrimiento, no como un censo de
mercado: solo se persisten avisos con señal tecnológica y se conserva el
origen/fecha publicada para que el SLA pueda declarar esa limitación.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import requests
from lxml import etree

from config.keywords import KEYWORDS_DE_TRAMITACION, etiquetas_con_senal_firme
from db.database import now_utc_iso
from db.upsert import Licitacion
from scraper.connectors.base import ParsedTender, RawNotice, correr_cli
from scraper.filters import matches_technology
from scraper.resilience import leer_cuerpo_acotado, pedir_con_reintentos
from services.classification import normalizar_estado
from services.tecnologias_diccionario import sin_automaticos
from shared.dates import to_iso_date, to_iso_datetime
from shared.identidad_placsp import CARPETA_EUSKADI_EN_URL_RE
from shared.numeric import importes_en_texto
from shared.procedimientos import codigo_tipo_contrato

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_TIMEOUT = 45
_MAX_FEED_BYTES = 5 * 1024 * 1024
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?:\s+(\d{1,2}):(\d{2}))?")
_ID_RE = re.compile(r"(?:\bID\s*:\s*|[?&]N=)([A-Za-z0-9._/-]+)", re.IGNORECASE)
_CARPETA_EUSKADI_RE = re.compile(CARPETA_EUSKADI_EN_URL_RE)
_MADRID = ZoneInfo("Europe/Madrid")


def _parser_seguro() -> etree.XMLParser:
    """Parser XML sin expansión de entidades ni resolución por red.

    Hasta 2026-09 el feed se parseaba con ``xml.etree.ElementTree``, que
    Semgrep marca (``use-defused-xml``) porque el módulo de la stdlib expande
    entidades por defecto; es una de las alertas abiertas desde el 2026-07-30
    que mantienen ``security.yml`` en rojo. ``defusedxml`` **no** es
    dependencia de producción (solo aparece en ``requirements-dev.txt``), así
    que la mitigación es la que ya usan ``scraper/codice_parser.py`` y
    ``scraper/atom_live.py``: el parser endurecido de lxml.

    - ``resolve_entities=False`` + ``load_dtd=False``: sin expansión de
      entidades, así que ni «billion laughs» ni XXE por entidad externa.
    - ``no_network=True``: ninguna referencia externa se resuelve por red.
    - ``huge_tree=False``: conserva los límites de tamaño/profundidad de
      libxml2 (es el default; explícito para que se lea la intención).

    ``recover`` se queda en su default (``False``) a propósito: un feed
    malformado debe fallar y acabar en la DLQ —que es lo que hacía
    ``ET.fromstring``— en vez de ingerirse a medias en silencio.
    """
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        huge_tree=False,
        load_dtd=False,
    )


def _plain(value: str | None) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", value or ""))).strip()


def _date(value: str | None) -> str | None:
    """Fecha ISO sin pretender interpretar el locale del ``pubDate`` RSS.

    Una fecha que no existe es ``None``, y con una hora imposible queda solo el día.
    """
    match = _DATE_RE.search(value or "")
    if not match:
        return None
    day, month, year, hour, minute = match.groups()
    dia = to_iso_date(f"{day:0>2}/{month:0>2}/{year}")
    if dia is None or not hour or int(hour) > 23 or int(minute) > 59:
        return dia
    return f"{dia}T{int(hour):02d}:{int(minute):02d}:00+00:00"


def _plazo(value: str | None) -> str | None:
    """El fin de plazo, cuya hora es la peninsular que escribió el órgano, en UTC."""
    iso = _date(value)
    return to_iso_datetime(iso, iso[11:16]) if iso else None


def _fecha_rfc822(value: str) -> str | None:
    """``pubDate`` RFC 822 en inglés (``Tue, 01 Dec 2026 11:41:17 GMT``), en ISO UTC."""
    try:
        fecha = parsedate_to_datetime(value)
        # `-0000` (zona desconocida) llega sin tzinfo: RFC 5322 la da por UTC.
        return fecha.replace(tzinfo=fecha.tzinfo or UTC).astimezone(UTC).isoformat()
    except (TypeError, ValueError, OverflowError):  # OverflowError: en UTC se sale del calendario.
        return None


def _dia_en_madrid(instante: str) -> str:
    """El día peninsular de un instante ISO: a las 23:30 UTC ya es el día siguiente."""
    return datetime.fromisoformat(instante).astimezone(_MADRID).date().isoformat()


def _tipo_de_categorias(categorias: object) -> str | None:
    """La ``<category>`` que es un tipo de contrato, tal como la escribe el feed.

    Euskadi no pone el tipo en la descripción: lo mezcla en las categorías con
    los organismos. Solo vale la que :func:`codigo_tipo_contrato` reconoce como
    texto; un número suelto no es un tipo.
    """
    if not isinstance(categorias, list):
        return None
    return next(
        (
            c
            for c in categorias
            if isinstance(c, str) and not c.isdigit() and codigo_tipo_contrato(c)
        ),
        None,
    )


def _amount(value: str) -> float | None:
    importes = importes_en_texto(value)
    return importes[0] if importes else None


#: «sin IVA» en castellano, gallego («sen IVE»/«sen IVA»), catalán («sense IVA»)
#: y euskera («BEZ gabe»), más las fórmulas «IVA excluido/excluído».
_SIN_IVA_RE = re.compile(
    r"\b(?:sin|sen|sense)\s+(?:IVA|IVE)\b|\b(?:IVA|IVE)\s+exclu[ií]d[oa]\b|\bBEZ\s+gabe\b",
    re.IGNORECASE,
)
#: «con IVA», «IVA incluido», «con IVE», «amb IVA», «BEZ barne».
_CON_IVA_RE = re.compile(
    r"\b(?:con|co|amb)\s+(?:IVA|IVE)\b|\b(?:IVA|IVE)\s+inclu[ií]d[oa]\b|\bBEZ\s+barne\b",
    re.IGNORECASE,
)


def _tipo_de_importe(description: str, importe: float | None) -> str | None:
    """La base del importe que publica el feed (ADR-032, D21).

    Los RSS autonómicos no tienen campos: el importe sale de la prosa de la
    descripción (``Importe: 2.364.210,48 €``) y solo a veces la acompañan de
    «sin IVA» o «IVA incluido». Si lo dicen, se declara; si no lo dicen, la
    base es ``desconocido`` — adivinarla metería el IVA en las bajas, que es
    justo el error que ADR-032 vino a cerrar. ``None`` cuando no hay importe.
    """
    if importe is None:
        return None
    sin_iva = bool(_SIN_IVA_RE.search(description))
    con_iva = bool(_CON_IVA_RE.search(description))
    if sin_iva and not con_iva:
        return "sin_iva"
    if con_iva and not sin_iva:
        return "con_iva"
    return "desconocido"


#: Donde empieza la etiqueta siguiente. Con su texto entero: el nombre de un órgano
#: puede llevar «Sistema» o «Compra» («Consorcio … do Sistema Universitario …»).
_ETIQUETA_SIGUIENTE = (
    r"\b(?:Estado|[ÓO]rgano(?: de contrataci[óo]n)?|Sistema(?: de contrataci[óo]n)?"
    r"|Compra p[úu]blica estrat[ée](?:x|g)ica|Tipo(?: de \w+)?|Importe|Selo"
    r"|(?:Data|Fecha)(?: de publicaci[óo]n(?: (?:na|en la) plataforma)?"
    r"|(?: (?:e|y) hora)? l[íi]mite(?: de presentaci[óo]n(?: de ofertas)?)?)?"
    r"|Lugar(?: de presentaci[óo]n(?: de ofertas)?)?)\s*:"
)


def _label(text: str, labels: tuple[str, ...]) -> str | None:
    # Cada valor viene tras ``<b>Etiqueta:</b> valor </p>``.  El corte por
    # etiquetas conocidas evita inventar una estructura DOM que los feeds no
    # prometen mantener.
    for label in labels:
        match = re.search(
            rf"{re.escape(label)}\s*:\s*(.+?)(?={_ETIQUETA_SIGUIENTE}|$)",
            text,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip().strip("-;").strip() or None
    return None


def _publicada_en(descripcion: etree._Element | None) -> str | None:
    """La fecha que la descripción rotula como publicación.

    Solo esa: el título, el órgano o el plazo también pueden llevar una fecha, y
    esta decide desde dónde lee la pasada siguiente.
    """
    if descripcion is None:
        return None
    return _date(
        _label(
            _plain("".join(descripcion.itertext())),
            ("Data de publicación na plataforma", "Fecha de publicación en la plataforma"),
        )
    )


def _sin_tramitacion_fuera_del_titulo(
    matches: dict[str, list[str]], titulo: str
) -> dict[str, list[str]]:
    """Quita el vocabulario de tramitación que solo sale de la descripción.

    La descripción del RSS es prosa fija del portal: el SERGAS pone en todos
    sus avisos «se licitará a través del sistema de licitación electrónica de
    la Xunta (SILEX)», y con eso entraban como ADMIN_ELECTRONICA furgonetas,
    lácteos o climatización (21 de las 30 filas de ``galicia_rss`` el
    2026-11-09). Es la regla que la señal de pliegos ya aplica a
    :data:`KEYWORDS_DE_TRAMITACION`: en el título nombra lo que se compra; en el
    resto del texto, no.
    """
    _, en_titulo = matches_technology(titulo)
    del_titulo = {kw for kws in en_titulo.values() for kw in kws}
    return {
        tec: firmes
        for tec, kws in matches.items()
        if (
            firmes := [
                kw for kw in kws if kw in del_titulo or kw.casefold() not in KEYWORDS_DE_TRAMITACION
            ]
        )
    }


class RegionalRssConnector:
    """Implementación común para un RSS oficial con id namespaceado."""

    source_id: str
    feed_url: str
    ccaa: str
    analysis_universe: str
    #: El ``pubDate`` es un instante RFC 822 y es la fecha del aviso (Euskadi).
    #: Galicia no lo declara: el suyo es la última modificación del item, y su
    #: fecha de publicación sale de la descripción.
    pubdate_rfc822: bool = False

    def __init__(
        self, *, feed_url: str | None = None, session: requests.Session | None = None
    ) -> None:
        self._feed_url = feed_url or self.feed_url
        self._session = session or requests.Session()
        self._max_seen: str | None = None

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        response = pedir_con_reintentos(
            lambda: self._session.get(self._feed_url, timeout=_TIMEOUT, stream=True)
        )
        content = leer_cuerpo_acotado(
            response,
            max_bytes=_MAX_FEED_BYTES,
            descripcion="El feed regional",
        )
        lowered = content.lower()
        if b"<!doctype" in lowered or b"<!entity" in lowered:
            raise ValueError("El feed regional contiene declaraciones XML no permitidas.")
        # Tamaño acotado + DTD/entidades rechazadas arriba, y aun así el parseo
        # va con el parser endurecido (ver ``_parser_seguro``): defensa en
        # profundidad, no una u otra.
        root = etree.fromstring(content, parser=_parser_seguro())
        ahora = now_utc_iso()
        previous = str((cursor or {}).get("last_seen_updated") or "")
        # Un cursor futuro no dice qué se ha leído: se relee el feed, que es idempotente.
        if previous > ahora:
            previous = ""
        for item in root.findall("./channel/item"):
            title = _plain(item.findtext("title"))
            link = _plain(item.findtext("link"))
            description = "".join(item.itertext()) if item.find("description") is not None else ""
            pub_date = _plain(item.findtext("pubDate"))
            rfc822 = _fecha_rfc822(pub_date) if self.pubdate_rfc822 else None
            published = rfc822 or _date(pub_date) or _publicada_en(item.find("description"))
            natural_id = self._natural_id(title, link, _plain(item.findtext("guid")))
            if not natural_id:
                continue
            if published and previous and published < previous:
                continue
            # La hora de Galicia es peninsular y va como UTC: un aviso recién publicado
            # parece futuro. Entra igual, y mueve el cursor en la pasada siguiente.
            if published and published <= ahora:
                self._max_seen = max(published, self._max_seen or "")
            yield RawNotice(
                natural_id=natural_id,
                payload={
                    "title": title,
                    "link": link,
                    "description": description,
                    "published": published,
                    "categories": [_plain(c.text) for c in item.findall("category")],
                },
            )

    @staticmethod
    def _natural_id(title: str, link: str, guid: str) -> str | None:
        for value in (link, guid, title):
            query = parse_qs(urlparse(value).query)
            if query.get("N"):
                return query["N"][0]
            match = _ID_RE.search(value) or _CARPETA_EUSKADI_RE.search(value)
            if match:
                return match.group(1)
        return None

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        payload = raw.payload
        title = str(payload["title"])
        description = _plain(str(payload.get("description") or ""))
        # Algunos feeds añaden " - ID: nnn" al título: no es parte del objeto.
        tender_title = re.sub(r"\s*-\s*ID\s*:\s*\S+\s*$", "", title, flags=re.IGNORECASE).strip()
        if not tender_title:
            return None
        _, matches = matches_technology(f"{tender_title} {description}", None)
        # Un término añadido solo se midió en títulos y aquí no hay CPV que lo
        # corrobore: no puede meter un aviso.
        matches = sin_automaticos(matches)
        matches = _sin_tramitacion_fuera_del_titulo(matches, tender_title)
        if not matches:
            return None
        matches = etiquetas_con_senal_firme(matches)
        technologies = sorted(matches)
        keywords = sorted({keyword for values in matches.values() for keyword in values})
        published = payload.get("published")
        importe = _amount(description)
        importe_tipo = _tipo_de_importe(description, importe)
        lic = Licitacion(
            id_externo=f"{self.source_id}:{raw.natural_id}",
            titulo=tender_title[:500],
            organo_contratacion=_label(
                description, ("Órgano de contratación", "Organo de contratacion", "Órgano")
            ),
            importe=importe,
            importe_base_sin_iva=importe if importe_tipo == "sin_iva" else None,
            importe_con_iva=importe if importe_tipo == "con_iva" else None,
            importe_tipo=importe_tipo,
            tipo_contrato=_label(description, ("Tipo de contrato",))
            or _tipo_de_categorias(payload.get("categories")),
            # `Estado:` llega como prosa ("En licitación", "Adjudicada"…), no
            # como código: se normaliza igual que la fase de PSCP para que las
            # dos fuentes hablen el mismo vocabulario.
            estado=normalizar_estado(_label(description, ("Estado",))),
            fecha_publicacion=(
                None
                if not isinstance(published, str)
                else _dia_en_madrid(published)
                if self.pubdate_rfc822
                else published[:10]
            ),
            fecha_limite=_plazo(
                _label(
                    description,
                    (
                        "Data e hora límite de presentación de ofertas",
                        "Fecha y hora límite de presentación de ofertas",
                        "Fecha límite",
                    ),
                )
            ),
            url=str(payload.get("link") or "") or None,
            raw_keywords=",".join(keywords) or None,
            tecnologia=",".join(technologies) or None,
            ccaa=self.ccaa,
            inclusion_reason="regional_rss_technology_match",
            analysis_universe=self.analysis_universe,
            fecha_actualizacion_fuente=published if isinstance(published, str) else None,
            fuente=self.source_id,
        )
        return ParsedTender(licitacion=lic)

    def new_cursor(self) -> dict[str, Any] | None:
        return {"last_seen_updated": self._max_seen} if self._max_seen else None


def main_rss(ejecutar: Callable[..., object], argv: list[str] | None) -> int:
    """CLI común de los RSS autonómicos: una pasada incremental de *ejecutar*."""
    import argparse

    parser = argparse.ArgumentParser(description=ejecutar.__doc__)
    parser.add_argument("--url", help="URL RSS alternativa para diagnostico o backfill")
    args = parser.parse_args(argv)
    return correr_cli(lambda: ejecutar(feed_url=args.url))
