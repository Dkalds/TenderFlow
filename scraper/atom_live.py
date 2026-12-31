"""Cliente para el feed ATOM en vivo paginado de PLACE.

Consume el feed de sindicación oficial con paginación ``rel="next"`` y
soporte para ``ETag`` / ``If-Modified-Since`` (caché condicional).
Reutiliza el circuit breaker y retry de ``scraper.resilience``.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple, cast

import requests
from lxml import etree

from config import (
    PLACE_LIVE_ATOM_URL,
    USER_AGENT,
    settings,
)
from db.upsert import set_cursor, ultima_version_guardada
from observability.logging import get_logger
from observability.ops_events import record_event
from scraper.resilience import (
    PlazoAgotadoError,
    http_retry,
    leer_cuerpo_acotado,
    placsp_breaker,
    status_de,
)
from shared.dates import instante_utc

log = get_logger(__name__)

ATOM_NS = "http://www.w3.org/2005/Atom"

#: Segundos para recorrer el feed. El step que lo lee en ``scrape-daily.yml``
#: muere a los 45 min, y al morir ni guarda el cursor ni escribe lo leído: la
#: pasada siguiente empieza por el mismo punto (2026-12-10 y 12-11). Los 10 que
#: sobran son para escribir (5 medidos con 42 páginas). Menos no: una página de
#: 500 entradas tarda de 43 a 64 s y ponerse al día ha costado 31 min.
#: ``test_el_recorrido_del_atom_acaba_antes_que_su_step`` lo ata al workflow.
PRESUPUESTO_S = 35 * 60.0

#: ``stopped_reason`` de una pasada que se quedó a medio camino del cursor, por
#: tope de páginas o de tiempo, o porque el feed enlaza una página que ya no está.
_SIN_LLEGAR_AL_CURSOR = ("exhausted", "time_budget", "page_gone")

#: Lo que se relee por detrás de lo último guardado si el cursor es futuro. PLACSP
#: genera el feed una vez al día y algún festivo ninguna: algo de fecha anterior pudo
#: salir después.
RELECTURA_CURSOR_FUTURO = timedelta(days=4)

#: Códigos con los que PLACSP dice que una página ya no existe.
PAGINA_RETIRADA = (404, 410)


@dataclass
class FetchResult:
    """Resultado de una petición a una página del feed ATOM."""

    content: bytes | None  # None si 304 Not Modified
    status_code: int
    etag: str | None = None
    last_modified: str | None = None


@placsp_breaker
@http_retry
def fetch_atom_page(
    url: str,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    limite: float | None = None,
) -> FetchResult:
    """Descarga una página del feed ATOM con caché condicional.

    *limite*: instante de ``time.monotonic()`` tras el que se abandona el
    cuerpo con ``PlazoAgotadoError``.
    """
    headers: dict[str, str] = {"User-Agent": USER_AGENT}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    resp = requests.get(url, headers=headers, timeout=settings.REQUEST_TIMEOUT, stream=True)
    try:
        resp.raise_for_status()

        if resp.status_code == 304:
            log.info("atom_page_not_modified", url=url)
            return FetchResult(
                content=None,
                status_code=304,
                etag=etag,
                last_modified=last_modified,
            )

        content = leer_cuerpo_acotado(
            resp,
            max_bytes=settings.MAX_XML_SIZE_BYTES,
            descripcion="Página ATOM",
            # El plazo se mira entre trozos, y un trozo no llega hasta llenarse.
            chunk_size=8_192,
            limite=limite,
        )
        return FetchResult(
            content=content,
            status_code=resp.status_code,
            etag=resp.headers.get("ETag"),
            last_modified=resp.headers.get("Last-Modified"),
        )
    finally:
        resp.close()


def _parse_feed_links(root: etree._Element) -> str | None:
    """Extrae la URL ``rel="next"`` de un documento ATOM.

    Solo acepta URLs bajo el dominio oficial de PLACE para prevenir SSRF.
    """
    for link in root.findall(f"{{{ATOM_NS}}}link"):
        if link.get("rel") == "next":
            href = link.get("href")
            if href and _is_allowed_url(href):
                return cast(str, href)
            log.warning("atom_next_link_rejected", href=href)
            return None
    return None


# PLACE sirve el feed ATOM bajo el dominio .gob.es pero los links de
# paginación rel="next" pueden apuntar al dominio histórico
# contrataciondelestado.es: ambos son dominios oficiales de la plataforma.
_ALLOWED_HOSTS = ("contrataciondelsectorpublico.gob.es", "contrataciondelestado.es")


def _is_allowed_url(url: str) -> bool:
    """Valida que la URL pertenezca a un dominio oficial de PLACE."""
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").lower()
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in _ALLOWED_HOSTS)


def _entry_updated(entry: etree._Element) -> str | None:
    """Extrae el valor ``<updated>`` de una entry ATOM."""
    el = entry.find(f"{{{ATOM_NS}}}updated")
    if el is not None and el.text:
        return cast(str, el.text.strip())
    return None


def _posterior(a: str, b: str) -> bool:
    """``a`` es estrictamente posterior a ``b``, como instantes y no como texto.

    PLACE da ``<updated>`` en hora local con offset: al volver al horario de
    invierno, ``02:10+01:00`` va después de ``02:50+02:00`` aunque como texto
    vaya antes.
    """
    try:
        return datetime.fromisoformat(a) > datetime.fromisoformat(b)
    except (ValueError, TypeError):  # no ISO, o naive contra aware: orden de texto
        return a > b


def cursor_de_partida(
    cursor: Mapping[str, str | None] | None, *, fuente_del_feed: str | None = None
) -> dict[str, str | None]:
    """El cursor guardado, o de dónde partir si su fecha es posterior a ahora.

    Un cursor futuro no dice hasta dónde se leyó; lo último guardado de su fuente, sí:
    se parte de :data:`RELECTURA_CURSOR_FUTURO` antes. Sin nada guardado, de cuando se
    escribió la fila, que cada pasada renueva aunque no lea. Sin ``etag``: un 304 daría
    ese tramo por leído.

    Una fuente que solo guarda parte del feed pasa en ``fuente_del_feed`` la que lo
    guarda entero: lo último suyo puede ser de meses antes de lo último que leyó.

    El punto se guarda al calcularlo: si la pasada se corta tras escribir lo más nuevo
    del feed, la siguiente parte del mismo sitio.
    """
    partida = dict(cursor or {})
    ultimo = str(partida.get("last_seen_updated") or "")
    ahora = datetime.now(UTC)
    if not _posterior(ultimo, ahora.isoformat()):
        return partida
    fuente = partida.get("source")
    referencia = fuente_del_feed or fuente
    leido = instante_utc(ultima_version_guardada(referencia)) if referencia else None
    leido = leido or instante_utc(partida.get("updated_at")) or ahora
    desde = (leido - RELECTURA_CURSOR_FUTURO).isoformat()
    log.warning("atom_live_cursor_futuro", fuente=fuente, cursor=ultimo, desde=desde)
    if fuente:
        set_cursor(fuente, last_seen_updated=desde, last_entry_id=partida.get("last_entry_id"))
    return {**partida, "last_seen_updated": desde, "etag": None, "last_modified": None}


def iter_live_entries(
    *,
    last_seen_updated: str | None = None,
    max_pages: int | None = None,
    start_url: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
    presupuesto_s: float | None = None,
) -> tuple[list[tuple[etree._Element, str]], dict[str, Any]]:
    """Pagina el feed ATOM en vivo y devuelve entries más recientes que el cursor.

    Args:
        last_seen_updated: ISO timestamp del cursor. Solo se devuelven entries
            con ``<updated>`` estrictamente posterior. ``None`` = primera ejecución
            (solo primera página como bootstrap conservador).
        max_pages: Límite de páginas a recorrer (default: ``DAILY_MAX_PAGES``).
        start_url: URL de la primera página (default: ``PLACE_LIVE_ATOM_URL``).
        etag, last_modified: los del cursor anterior. Solo viajan con la primera
            página: un 304 dice que la cabecera del feed no cambió y la pasada
            termina sin leer nada (``stopped_reason="not_modified"``).
        presupuesto_s: Segundos para todo el recorrido (default:
            ``PRESUPUESTO_S``); quien corra en un step más corto pasa el suyo.
            Agotado, la página a medias se descarta y se devuelven las ya leídas
            con ``stopped_reason="time_budget"``. Igual si PLACSP ha retirado
            una página que no es la primera (``"page_gone"``).

    Raises:
        PlazoAgotadoError: se acabó el tiempo sin completar ni la primera
            página. No hay nada que escribir, así que es un fallo de descarga.

    Returns:
        Tupla ``(entries, meta)`` donde:
        - ``entries`` es lista de ``(entry_element, updated_str)`` ordenada
          de más nueva a más vieja.
        - ``meta`` es dict con ``newest_updated``, ``pages_fetched``,
          ``entries_seen``, ``etag``, ``last_modified`` y ``next_url``: la
          primera página sin leer si un tope cortó la pasada antes del cursor.
    """
    url: str | None = start_url or PLACE_LIVE_ATOM_URL
    limit = max_pages or settings.DAILY_MAX_PAGES
    is_bootstrap = last_seen_updated is None

    collected: list[tuple[etree._Element, str]] = []
    meta: dict[str, Any] = {
        "newest_updated": None,
        "pages_fetched": 0,
        "entries_seen": 0,
        "etag": None,
        "last_modified": None,
        "stopped_reason": "exhausted",
        "next_url": None,
    }

    first_page = True
    stop = False
    ahora = datetime.now(UTC).isoformat()
    limite = time.monotonic() + (PRESUPUESTO_S if presupuesto_s is None else presupuesto_s)

    for _ in range(limit):
        if url is None or stop:
            break

        inicio = time.monotonic()
        try:
            result = fetch_atom_page(
                url,
                etag=etag if first_page else None,
                last_modified=last_modified if first_page else None,
                limite=limite,
            )
        except (PlazoAgotadoError, requests.RequestException) as exc:
            # Los reintentos no miran el plazo: si el servidor enmudece cerca del
            # final, lo que llega aquí con el tiempo agotado es su error de red.
            retirada = isinstance(exc, requests.HTTPError) and status_de(exc) in PAGINA_RETIRADA
            if first_page or not (retirada or time.monotonic() >= limite):
                raise
            meta["stopped_reason"] = "page_gone" if retirada else "time_budget"
            log.warning(
                "atom_live_page_cut",
                page=meta["pages_fetched"] + 1,
                duration_s=round(time.monotonic() - inicio, 1),
                error=f"{type(exc).__name__}: {exc}",
            )
            break
        duracion_s = round(time.monotonic() - inicio, 1)
        meta["pages_fetched"] += 1

        if first_page:
            meta["etag"] = result.etag
            meta["last_modified"] = result.last_modified
            first_page = False

        if result.content is None:
            # 304 Not Modified — nada nuevo
            meta["stopped_reason"] = "not_modified"
            break

        parser = etree.XMLParser(
            huge_tree=False, recover=True, resolve_entities=False, no_network=True
        )
        root = etree.fromstring(result.content, parser=parser)
        entradas = root.findall(f"{{{ATOM_NS}}}entry")
        log.info(
            "atom_live_page",
            page=meta["pages_fetched"],
            entries=len(entradas),
            bytes=len(result.content),
            duration_s=duracion_s,
        )

        for entry in entradas:
            updated = _entry_updated(entry)
            meta["entries_seen"] += 1

            if updated is None:
                # Sin <updated> — incluir pero no usar como cursor
                collected.append((entry, ""))
                continue

            # Lo más nuevo visto. Una fecha posterior a ahora entra sin contar: desde
            # ella no se leería nada de lo que se publique hasta entonces.
            if not _posterior(updated, ahora) and (
                meta["newest_updated"] is None or _posterior(updated, meta["newest_updated"])
            ):
                meta["newest_updated"] = updated

            # Comprobar si la entry es anterior al cursor
            if last_seen_updated and not _posterior(updated, last_seen_updated):
                stop = True
                meta["stopped_reason"] = "cursor_reached"
                break

            collected.append((entry, updated))

        if stop:
            break

        # En modo bootstrap (sin cursor), solo procesar la primera página
        if is_bootstrap:
            meta["stopped_reason"] = "bootstrap"
            break

        url = _parse_feed_links(root)
        if url is None:
            meta["stopped_reason"] = "no_next_link"

        # Delay entre páginas para no saturar PLACE
        if url:
            time.sleep(settings.REQUEST_DELAY_SECONDS)

    if meta["stopped_reason"] in _SIN_LLEGAR_AL_CURSOR and last_seen_updated:
        # Tope de páginas o de tiempo sin llegar al cursor: entre la última
        # página leída y el cursor queda un hueco que esta pasada no ha visto.
        # Ver :func:`cursor_siguiente`, que por eso no avanza el cursor.
        meta["next_url"] = url
        mas_viejo = next((u for _, u in reversed(collected) if u), None)
        log.warning(
            "atom_live_tope_sin_cursor",
            stopped=meta["stopped_reason"],
            pages=meta["pages_fetched"],
            cursor=last_seen_updated,
            mas_viejo_leido=mas_viejo,
            start_url=start_url or PLACE_LIVE_ATOM_URL,
        )
        record_event(
            EVENTO_TOPE_SIN_CURSOR,
            value=meta["pages_fetched"],
            detail=(
                f"stopped={meta['stopped_reason']};cursor={last_seen_updated};"
                f"mas_viejo_leido={mas_viejo}"
            ),
        )

    log.info(
        "atom_live_iteration_done",
        pages=meta["pages_fetched"],
        entries_seen=meta["entries_seen"],
        entries_collected=len(collected),
        newest=meta["newest_updated"],
        stopped=meta["stopped_reason"],
    )

    return collected, meta


class PasadaAtom(NamedTuple):
    """Una pasada de :func:`iter_live_entries` ya descargada, para que la lea otro carril."""

    entradas: Sequence[tuple[etree._Element, str]]
    meta: Mapping[str, object]
    #: Cursor del que partió; ``None`` en la primera ejecución.
    desde: str | None

    @property
    def incompleta(self) -> bool:
        """No llegó a su cursor: quien la hizo no lo mueve y la próxima la relee."""
        return self.desde is not None and self.meta.get("stopped_reason") in _SIN_LLEGAR_AL_CURSOR


#: Evento de ``ops_events`` de una pasada que agotó un tope sin llegar al cursor.
EVENTO_TOPE_SIN_CURSOR = "atom_live_tope_sin_cursor"


def cursor_siguiente(
    meta: Mapping[str, object], last_seen_updated: str | None
) -> dict[str, object] | None:
    """El cursor que deja una pasada de :func:`iter_live_entries`.

    El feed va de más nuevo a más viejo. Si la pasada agota ``DAILY_MAX_PAGES``
    (``stopped_reason="exhausted"``) o su presupuesto de tiempo
    (``"time_budget"``), o topa con una página retirada (``"page_gone"``), sin
    llegar al cursor, avanzar al
    ``newest_updated`` daba por leído el hueco entre la última página y el
    cursor viejo, y nadie volvía a pedirlo. Se conserva entonces el cursor
    anterior —sin ``etag``, para que la próxima pasada no se quede en un 304—:
    lo leído ya está escrito (el upsert es idempotente) y, en el feed de
    ``placsp``, un cursor que no avanza es justo lo que dispara el respaldo al
    ZIP mensual (``scheduler/respaldo_zip_placsp.py``).
    """
    if meta.get("stopped_reason") in _SIN_LLEGAR_AL_CURSOR and last_seen_updated:
        return {"last_seen_updated": last_seen_updated, "etag": None, "last_modified": None}
    newest = meta.get("newest_updated") or last_seen_updated
    if newest is None and not meta.get("etag"):
        return None
    return {
        "last_seen_updated": newest,
        "etag": meta.get("etag"),
        "last_modified": meta.get("last_modified"),
    }
