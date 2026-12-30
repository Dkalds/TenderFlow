"""Tests para scraper/atom_live.py — cliente ATOM en vivo."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from scraper import atom_live, resilience
from scraper.atom_live import (
    FetchResult,
    _entry_updated,
    _is_allowed_url,
    _parse_feed_links,
    fetch_atom_page,
    iter_live_entries,
)

# ─── Fixtures XML ─────────────────────────────────────────────────────────────

_ATOM_PAGE_1 = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>PLACSP Feed</title>
  <link rel="next" href="https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom?page=2"/>
  <entry>
    <id>urn:uuid:entry-001</id>
    <updated>2026-05-01T10:00:00Z</updated>
    <title>Licitacion SAP S/4HANA</title>
    <summary>Servicio SAP S/4HANA</summary>
  </entry>
  <entry>
    <id>urn:uuid:entry-002</id>
    <updated>2026-05-01T09:00:00Z</updated>
    <title>Licitacion SAP BW</title>
    <summary>Consultoria SAP BW</summary>
  </entry>
</feed>
"""

_ATOM_PAGE_2 = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>PLACSP Feed</title>
  <entry>
    <id>urn:uuid:entry-003</id>
    <updated>2026-05-01T08:00:00Z</updated>
    <title>Licitacion SAP Fiori</title>
    <summary>Desarrollo SAP Fiori</summary>
  </entry>
  <entry>
    <id>urn:uuid:entry-004</id>
    <updated>2026-04-30T15:00:00Z</updated>
    <title>Licitacion SAP MM</title>
    <summary>Implantacion SAP MM</summary>
  </entry>
</feed>
"""

# ─── Helpers ──────────────────────────────────────────────────────────────────


class TestParseLinks:
    def test_extracts_next(self):
        from lxml import etree

        root = etree.fromstring(_ATOM_PAGE_1)
        assert _parse_feed_links(root) == (
            "https://contrataciondelsectorpublico.gob.es/sindicacion/"
            "sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom?page=2"
        )

    def test_no_next(self):
        from lxml import etree

        root = etree.fromstring(_ATOM_PAGE_2)
        assert _parse_feed_links(root) is None

    def test_accepts_contrataciondelestado_domain(self):
        """PLACE también sirve paginación bajo el dominio histórico."""
        from lxml import etree

        xml = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <link rel="next" href="https://contrataciondelestado.es/sindicacion/sindicacion_643/licitacionesPerfilesContratanteCompleto3_20260708_203728.atom"/>
</feed>"""
        root = etree.fromstring(xml)
        assert _parse_feed_links(root) == (
            "https://contrataciondelestado.es/sindicacion/sindicacion_643/"
            "licitacionesPerfilesContratanteCompleto3_20260708_203728.atom"
        )

    def test_rejects_external_domain(self):
        """SSRF protection: rechaza URLs de dominios externos."""
        from lxml import etree

        xml = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <link rel="next" href="https://evil.example.com/steal?data=1"/>
</feed>"""
        root = etree.fromstring(xml)
        assert _parse_feed_links(root) is None

    def test_rejects_file_scheme(self):
        """SSRF protection: rechaza esquemas file://."""
        from lxml import etree

        xml = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <link rel="next" href="file:///etc/passwd"/>
</feed>"""
        root = etree.fromstring(xml)
        assert _parse_feed_links(root) is None

    @pytest.mark.parametrize(
        "url",
        [
            pytest.param("https://evilcontrataciondelestado.es/a.atom", id="mismo-sufijo"),
            pytest.param("https://contrataciondelestado.es.evil.com/a.atom", id="como-subdominio"),
            pytest.param("https://evil.com/contrataciondelestado.es", id="en-la-ruta"),
            pytest.param("https://contrataciondelestado.es@evil.com/a.atom", id="como-usuario"),
        ],
    )
    def test_un_host_parecido_al_oficial_no_se_sigue(self, url):
        """SSRF: el feed lo escriben terceros y el parecido es lo que engaña al filtro."""
        assert _is_allowed_url(url) is False


class TestEntryUpdated:
    def test_extracts_updated(self):
        from lxml import etree

        root = etree.fromstring(_ATOM_PAGE_1)
        ns = "http://www.w3.org/2005/Atom"
        entry = root.find(f"{{{ns}}}entry")
        assert _entry_updated(entry) == "2026-05-01T10:00:00Z"


# ─── fetch_atom_page ─────────────────────────────────────────────────────────


class TestFetchAtomPage:
    @patch("scraper.atom_live.requests.get")
    def test_normal_200(self, mock_get):
        resp = MagicMock()
        resp.status_code = 200
        resp.content = _ATOM_PAGE_1
        resp.headers = {"ETag": '"abc"', "Last-Modified": "Thu, 01 May 2026 10:00:00 GMT"}
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp

        result = fetch_atom_page("https://example.com/feed")
        assert result.status_code == 200
        assert result.content == _ATOM_PAGE_1
        assert result.etag == '"abc"'

    @patch("scraper.atom_live.requests.get")
    def test_304_not_modified(self, mock_get):
        resp = MagicMock()
        resp.status_code = 304
        resp.content = b""
        resp.headers = {}
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp

        result = fetch_atom_page("https://example.com/feed", etag='"old"')
        assert result.status_code == 304
        assert result.content is None

    @patch("scraper.atom_live.requests.get")
    def test_sends_conditional_headers(self, mock_get):
        resp = MagicMock()
        resp.status_code = 200
        resp.content = _ATOM_PAGE_1
        resp.headers = {}
        resp.raise_for_status = MagicMock()
        mock_get.return_value = resp

        fetch_atom_page(
            "https://example.com/feed",
            etag='"my-etag"',
            last_modified="Thu, 01 May 2026",
        )
        call_kwargs = mock_get.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers")
        assert headers["If-None-Match"] == '"my-etag"'
        assert headers["If-Modified-Since"] == "Thu, 01 May 2026"


# ─── iter_live_entries ────────────────────────────────────────────────────────


class TestIterLiveEntries:
    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")  # skip delays
    def test_bootstrap_only_first_page(self, mock_sleep, mock_fetch):
        """Sin cursor (bootstrap) solo procesa la primera página."""
        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200)

        entries, meta = iter_live_entries(last_seen_updated=None, start_url="https://x.com/feed")

        assert meta["pages_fetched"] == 1
        assert meta["stopped_reason"] == "bootstrap"
        assert len(entries) == 2

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_cursor_stops_at_seen_updated(self, mock_sleep, mock_fetch):
        """Con cursor, corta cuando entry.updated <= cursor."""
        # Página 1 tiene entries con updated 10:00 y 09:00
        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200)

        entries, meta = iter_live_entries(
            last_seen_updated="2026-05-01T09:30:00Z",
            start_url="https://x.com/feed",
        )

        # Solo la entry con 10:00 debería pasar (> 09:30)
        assert len(entries) == 1
        assert entries[0][1] == "2026-05-01T10:00:00Z"
        assert meta["stopped_reason"] == "cursor_reached"

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_paginates_with_next_link(self, mock_sleep, mock_fetch):
        """Con cursor viejo, pagina múltiples páginas."""
        page2_url = (
            "https://contrataciondelsectorpublico.gob.es/sindicacion/"
            "sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom?page=2"
        )
        pages = {
            "https://x.com/feed": FetchResult(content=_ATOM_PAGE_1, status_code=200),
            page2_url: FetchResult(content=_ATOM_PAGE_2, status_code=200),
        }
        mock_fetch.side_effect = lambda url, **kw: pages[url]

        entries, meta = iter_live_entries(
            last_seen_updated="2026-04-30T00:00:00Z",
            start_url="https://x.com/feed",
        )

        assert meta["pages_fetched"] == 2
        assert len(entries) == 4  # 2 per page

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_304_stops_immediately(self, mock_sleep, mock_fetch):
        """304 Not Modified = nada nuevo."""
        mock_fetch.return_value = FetchResult(content=None, status_code=304)

        entries, meta = iter_live_entries(
            last_seen_updated="2026-05-01T09:00:00Z",
            start_url="https://x.com/feed",
        )

        assert len(entries) == 0
        assert meta["stopped_reason"] == "not_modified"

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_max_pages_respected(self, mock_sleep, mock_fetch):
        """No sobrepasa max_pages."""
        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200)

        _entries, meta = iter_live_entries(
            last_seen_updated="2026-01-01T00:00:00Z",
            start_url="https://x.com/feed",
            max_pages=1,
        )

        assert meta["pages_fetched"] == 1

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_newest_updated_tracked(self, mock_sleep, mock_fetch):
        """meta['newest_updated'] refleja el timestamp más reciente."""
        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200)

        _, meta = iter_live_entries(
            last_seen_updated="2026-04-30T00:00:00Z",
            start_url="https://x.com/feed",
            max_pages=1,
        )

        assert meta["newest_updated"] == "2026-05-01T10:00:00Z"

    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_cambio_de_hora_compara_instantes_no_texto(self, mock_sleep, mock_fetch):
        """PLACE publica ``<updated>`` en hora local con offset.

        Al volver al horario de invierno, ``02:10+01:00`` (01:10 UTC) es
        posterior a un cursor ``02:50+02:00`` (00:50 UTC), aunque como texto
        vaya antes: comparar texto cortaba ahí y perdía la entry.
        """
        pagina = b"""\
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><id>a</id><updated>2026-10-25T02:10:00.5+01:00</updated></entry>
  <entry><id>b</id><updated>2026-10-25T02:55:00+02:00</updated></entry>
  <entry><id>c</id><updated>2026-10-25T02:50:00+02:00</updated></entry>
</feed>
"""
        mock_fetch.return_value = FetchResult(content=pagina, status_code=200)

        entries, meta = iter_live_entries(
            last_seen_updated="2026-10-25T02:50:00+02:00",
            start_url="https://x.com/feed",
        )

        assert [u for _, u in entries] == [
            "2026-10-25T02:10:00.5+01:00",
            "2026-10-25T02:55:00+02:00",
        ]
        assert meta["stopped_reason"] == "cursor_reached"
        assert meta["newest_updated"] == "2026-10-25T02:10:00.5+01:00"


# ─── Tope de páginas y caché condicional ──────────────────────────────────────

_PAGE2_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/"
    "sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom?page=2"
)


class TestTopeDePaginas:
    """Agotar ``max_pages`` sin llegar al cursor no puede dar el hueco por leído."""

    @patch("scraper.atom_live.record_event")
    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_exhausted_con_cursor_conserva_el_cursor(self, mock_sleep, mock_fetch, mock_event):
        from scraper.atom_live import EVENTO_TOPE_SIN_CURSOR, cursor_siguiente

        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200, etag='"e1"')
        cursor_viejo = "2026-04-01T00:00:00Z"

        _, meta = iter_live_entries(
            last_seen_updated=cursor_viejo, start_url="https://x.com/feed", max_pages=1
        )

        assert meta["stopped_reason"] == "exhausted"
        assert meta["next_url"] == _PAGE2_URL
        assert cursor_siguiente(meta, cursor_viejo) == {
            "last_seen_updated": cursor_viejo,
            "etag": None,
            "last_modified": None,
        }
        assert mock_event.call_args.args[0] == EVENTO_TOPE_SIN_CURSOR

    @patch("scraper.atom_live.record_event")
    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_cursor_alcanzado_avanza_al_mas_nuevo(self, mock_sleep, mock_fetch, mock_event):
        from scraper.atom_live import cursor_siguiente

        mock_fetch.return_value = FetchResult(content=_ATOM_PAGE_1, status_code=200, etag='"e1"')

        _, meta = iter_live_entries(
            last_seen_updated="2026-05-01T09:30:00Z", start_url="https://x.com/feed"
        )

        assert meta["next_url"] is None
        assert cursor_siguiente(meta, "2026-05-01T09:30:00Z") == {
            "last_seen_updated": "2026-05-01T10:00:00Z",
            "etag": '"e1"',
            "last_modified": None,
        }
        mock_event.assert_not_called()


# ─── Presupuesto de tiempo ────────────────────────────────────────────────────

_FEED_URL = "https://x.com/feed"
_CURSOR_VIEJO = "2026-04-01T00:00:00Z"


class _Reloj:
    """``time`` falso de ``atom_live`` y ``resilience``: solo avanza si se lo piden."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def monotonic(self) -> float:
        return self.ahora

    def sleep(self, segundos: float) -> None:
        self.ahora += segundos


class _Pagina:
    """Respuesta en streaming que tarda ``segundos`` en dar cada uno de sus trozos."""

    status_code = 200

    def __init__(self, reloj: _Reloj, cuerpo: bytes, *, segundos: float, trozos: int) -> None:
        self.headers = {"ETag": '"e1"'}
        self._reloj = reloj
        self._segundos = segundos
        paso = -(-len(cuerpo) // trozos)
        self._trozos = [cuerpo[i : i + paso] for i in range(0, len(cuerpo), paso)]
        self.leidos = 0
        self.chunk_size = 0

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        self.chunk_size = chunk_size
        for trozo in self._trozos:
            self._reloj.sleep(self._segundos)
            self.leidos += 1
            yield trozo

    def close(self) -> None:
        return None


@pytest.fixture()
def reloj(monkeypatch: pytest.MonkeyPatch) -> _Reloj:
    falso = _Reloj()
    monkeypatch.setattr(atom_live, "time", falso)
    monkeypatch.setattr(resilience, "time", falso)
    return falso


def _servir(monkeypatch: pytest.MonkeyPatch, paginas: dict[str, _Pagina]) -> None:
    monkeypatch.setattr(atom_live.requests, "get", lambda url, **kw: paginas[url])


def _segunda_pagina_muda(reloj: _Reloj, *, segundos: float) -> Callable[..., FetchResult]:
    """``fetch_atom_page`` que sirve la primera y agota los reintentos en la segunda."""

    def fetch(url: str, **_: Any) -> FetchResult:
        if url == _FEED_URL:
            return FetchResult(content=_ATOM_PAGE_1, status_code=200)
        reloj.sleep(segundos)
        raise requests.ReadTimeout("sin respuesta")

    return fetch


class TestPresupuestoDeTiempo:
    """Los runs 48509296983 y 48724842349: 45 min leyendo el feed y GitHub mata el step.

    Pasan por el ``fetch_atom_page`` real porque el tope tiene que cortar una
    página a medias: ``REQUEST_TIMEOUT`` es por lectura de socket, y una página
    que gotea no lo agota nunca.
    """

    def test_agotado_a_media_pagina_conserva_lo_leido_y_no_avanza_el_cursor(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        eventos: list[tuple[str, dict[str, Any]]] = []
        monkeypatch.setattr(atom_live, "record_event", lambda t, **kw: eventos.append((t, kw)))
        lenta = _Pagina(reloj, _ATOM_PAGE_2, segundos=30, trozos=10)
        _servir(
            monkeypatch,
            {
                _FEED_URL: _Pagina(reloj, _ATOM_PAGE_1, segundos=10, trozos=2),
                _PAGE2_URL: lenta,
            },
        )

        entries, meta = iter_live_entries(
            last_seen_updated=_CURSOR_VIEJO, start_url=_FEED_URL, presupuesto_s=100
        )

        assert [u for _, u in entries] == ["2026-05-01T10:00:00Z", "2026-05-01T09:00:00Z"]
        assert meta["pages_fetched"] == 1
        assert meta["stopped_reason"] == "time_budget"
        # La página cortada se descarta, así que es la primera sin leer.
        assert meta["next_url"] == _PAGE2_URL
        assert lenta.leidos < 10
        # ``iter_content`` no devuelve nada hasta llenar el trozo: uno grande
        # deja sin mirar el plazo justo en la página que gotea.
        assert lenta.chunk_size <= 8_192
        assert atom_live.cursor_siguiente(meta, _CURSOR_VIEJO) == {
            "last_seen_updated": _CURSOR_VIEJO,
            "etag": None,
            "last_modified": None,
        }
        assert [t for t, _ in eventos] == [atom_live.EVENTO_TOPE_SIN_CURSOR]
        assert "stopped=time_budget" in eventos[0][1]["detail"]

    def test_agotado_sin_una_sola_pagina_es_un_fallo_de_descarga(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Cero páginas leídas no es una pasada corta: darla por buena saldría en verde."""
        _servir(monkeypatch, {_FEED_URL: _Pagina(reloj, _ATOM_PAGE_1, segundos=30, trozos=10)})
        resilience.placsp_breaker.close()

        with pytest.raises(resilience.PlazoAgotadoError):
            iter_live_entries(
                last_seen_updated=_CURSOR_VIEJO, start_url=_FEED_URL, presupuesto_s=100
            )

        # El plazo es de quien llama: ni abre el circuito ni se reintenta.
        assert resilience.placsp_breaker.fail_counter == 0
        assert reloj.ahora < 1000 + 100 + 30 + 1

    def test_servidor_mudo_con_el_plazo_vencido_conserva_lo_leido(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Los reintentos de una página no miran el plazo: se lo pueden comer ellos."""
        registro = MagicMock()
        monkeypatch.setattr(atom_live, "log", registro)
        monkeypatch.setattr(atom_live, "record_event", MagicMock())
        monkeypatch.setattr(atom_live, "fetch_atom_page", _segunda_pagina_muda(reloj, segundos=120))

        entries, meta = iter_live_entries(
            last_seen_updated=_CURSOR_VIEJO, start_url=_FEED_URL, presupuesto_s=100
        )

        assert len(entries) == 2
        assert meta["stopped_reason"] == "time_budget"
        cortada = [c for c in registro.warning.call_args_list if c.args == ("atom_live_page_cut",)]
        assert [c.kwargs for c in cortada] == [
            {"page": 2, "duration_s": 120.0, "error": "ReadTimeout: sin respuesta"}
        ]

    def test_una_pagina_intermedia_retirada_conserva_lo_leido(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Con tiempo de sobra: el 404 de la página 2 no tira la 1."""
        retirada = requests.Response()
        retirada.status_code = 404
        monkeypatch.setattr(atom_live, "record_event", MagicMock())
        monkeypatch.setattr(
            atom_live,
            "fetch_atom_page",
            MagicMock(
                side_effect=[
                    FetchResult(content=_ATOM_PAGE_1, status_code=200, etag='"e1"'),
                    requests.HTTPError("404", response=retirada),
                ]
            ),
        )

        entries, meta = iter_live_entries(
            last_seen_updated=_CURSOR_VIEJO, start_url=_FEED_URL, presupuesto_s=100
        )

        assert len(entries) == 2
        assert (meta["stopped_reason"], meta["next_url"]) == ("page_gone", _PAGE2_URL)
        # Queda hueco: el cursor no puede saltar a lo más nuevo.
        assert atom_live.cursor_siguiente(meta, _CURSOR_VIEJO) == {
            "last_seen_updated": _CURSOR_VIEJO,
            "etag": None,
            "last_modified": None,
        }

    def test_servidor_mudo_con_tiempo_de_sobra_sigue_siendo_un_fallo(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(atom_live, "fetch_atom_page", _segunda_pagina_muda(reloj, segundos=50))

        with pytest.raises(requests.ReadTimeout):
            iter_live_entries(
                last_seen_updated=_CURSOR_VIEJO, start_url=_FEED_URL, presupuesto_s=100
            )

    def test_con_tiempo_de_sobra_llega_al_cursor(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _servir(
            monkeypatch,
            {
                _FEED_URL: _Pagina(reloj, _ATOM_PAGE_1, segundos=10, trozos=2),
                _PAGE2_URL: _Pagina(reloj, _ATOM_PAGE_2, segundos=10, trozos=2),
            },
        )

        _, meta = iter_live_entries(
            last_seen_updated="2026-05-01T07:00:00Z", start_url=_FEED_URL, presupuesto_s=100
        )

        assert meta["pages_fetched"] == 2
        assert meta["stopped_reason"] == "cursor_reached"

    def test_cada_pagina_deja_su_numero_sus_entradas_y_su_duracion(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Sin esto, un cuelgue y una página lenta son el mismo silencio de 45 min."""
        registro = MagicMock()
        monkeypatch.setattr(atom_live, "log", registro)
        _servir(
            monkeypatch,
            {
                _FEED_URL: _Pagina(reloj, _ATOM_PAGE_1, segundos=10, trozos=2),
                _PAGE2_URL: _Pagina(reloj, _ATOM_PAGE_2, segundos=15, trozos=2),
            },
        )

        iter_live_entries(
            last_seen_updated="2026-05-01T07:00:00Z", start_url=_FEED_URL, presupuesto_s=100
        )

        paginas = [c.kwargs for c in registro.info.call_args_list if c.args == ("atom_live_page",)]
        assert paginas == [
            {"page": 1, "entries": 2, "bytes": len(_ATOM_PAGE_1), "duration_s": 20.0},
            {"page": 2, "entries": 2, "bytes": len(_ATOM_PAGE_2), "duration_s": 30.0},
        ]


class TestCacheCondicional:
    @patch("scraper.atom_live.fetch_atom_page")
    @patch("scraper.atom_live.time.sleep")
    def test_etag_y_last_modified_solo_en_la_primera_pagina(self, mock_sleep, mock_fetch):
        pages = {
            "https://x.com/feed": FetchResult(content=_ATOM_PAGE_1, status_code=200),
            _PAGE2_URL: FetchResult(content=_ATOM_PAGE_2, status_code=200),
        }
        mock_fetch.side_effect = lambda url, **kw: pages[url]

        iter_live_entries(
            last_seen_updated="2026-04-01T00:00:00Z",
            start_url="https://x.com/feed",
            etag='"prev"',
            last_modified="Sat, 05 Jul 2026 10:00:00 GMT",
        )

        primera, segunda = mock_fetch.call_args_list
        assert primera.kwargs["etag"] == '"prev"'
        assert primera.kwargs["last_modified"] == "Sat, 05 Jul 2026 10:00:00 GMT"
        assert segunda.kwargs["etag"] is None
        assert segunda.kwargs["last_modified"] is None
        # Un solo plazo para todo el recorrido, no uno por página.
        assert segunda.kwargs["limite"] == primera.kwargs["limite"]

    def test_conector_placsp_pasa_el_etag_del_cursor(self):
        from scraper.connectors.placsp import PlacspAtomConnector

        meta = {
            "newest_updated": None,
            "etag": '"prev"',
            "last_modified": "lm",
            "stopped_reason": "not_modified",
        }
        with patch("scraper.atom_live.iter_live_entries", return_value=([], meta)) as mock_iter:
            conector = PlacspAtomConnector()
            cursor = {
                "last_seen_updated": "2026-07-04T00:00:00Z",
                "etag": '"prev"',
                "last_modified": "lm",
            }
            assert list(conector.fetch(cursor)) == []

        assert mock_iter.call_args.kwargs["etag"] == '"prev"'
        assert mock_iter.call_args.kwargs["last_modified"] == "lm"
        assert conector.new_cursor() == {
            "last_seen_updated": "2026-07-04T00:00:00Z",
            "etag": '"prev"',
            "last_modified": "lm",
        }
