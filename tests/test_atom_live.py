"""Tests para scraper/atom_live.py — cliente ATOM en vivo."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from lxml import etree

from scraper import atom_live, resilience
from scraper.atom_live import (
    EVENTO_TOPE_SIN_CURSOR,
    FetchResult,
    _entry_updated,
    _parse_feed_links,
    cursor_siguiente,
    fetch_atom_page,
    iter_live_entries,
)
from scraper.connectors.placsp import PlacspAtomConnector
from scraper.connectors.sindicacion_placsp import FeedSindicacionPlacsp
from tests.escenarios import sembrar_licitacion

_FEED_URL = "https://x.com/feed"
_PAGE2_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/"
    "sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom?page=2"
)
_CURSOR_VIEJO = "2026-04-01T00:00:00Z"
#: Lo que se guarda si queda un hueco: ni avanza ni deja que un 304 lo tape.
_SIN_AVANZAR = {"last_seen_updated": _CURSOR_VIEJO, "etag": None, "last_modified": None}


def _atom(*updated: str, siguiente: str | None = None) -> bytes:
    enlace = f'<link rel="next" href="{siguiente}"/>' if siguiente else ""
    entradas = "".join(
        f"<entry><id>e{i}</id><updated>{u}</updated></entry>" for i, u in enumerate(updated)
    )
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{enlace}{entradas}</feed>'.encode()


_ATOM_PAGE_1 = _atom("2026-05-01T10:00:00Z", "2026-05-01T09:00:00Z", siguiente=_PAGE2_URL)
_ATOM_PAGE_2 = _atom("2026-05-01T08:00:00Z", "2026-04-30T15:00:00Z")


class _Reloj:
    """``time`` falso de ``atom_live`` y ``resilience``: solo avanza si se lo piden."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def monotonic(self) -> float:
        return self.ahora

    def sleep(self, segundos: float) -> None:
        self.ahora += segundos


@pytest.fixture(autouse=True)
def reloj(monkeypatch: pytest.MonkeyPatch) -> _Reloj:
    falso = _Reloj()
    monkeypatch.setattr(atom_live, "time", falso)
    monkeypatch.setattr(resilience, "time", falso)
    return falso


@pytest.fixture(autouse=True)
def eventos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(atom_live, "record_event", doble)
    return doble


@pytest.fixture()
def fetch(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """``fetch_atom_page`` sustituido: sirve la primera página y la segunda."""
    paginas = {_FEED_URL: _ATOM_PAGE_1, _PAGE2_URL: _ATOM_PAGE_2}
    doble = MagicMock(
        side_effect=lambda url, **_: FetchResult(content=paginas[url], status_code=200, etag='"e1"')
    )
    monkeypatch.setattr(atom_live, "fetch_atom_page", doble)
    return doble


def _iterar(cursor: str | None, **kwargs: Any) -> tuple[list[str], dict[str, Any]]:
    """``(updated de cada entrada, meta)`` de un recorrido desde ``_FEED_URL``."""
    entries, meta = iter_live_entries(last_seen_updated=cursor, start_url=_FEED_URL, **kwargs)
    return [updated for _, updated in entries], meta


@pytest.mark.parametrize(
    ("siguiente", "aceptada"),
    [
        (_PAGE2_URL, True),
        # PLACE también sirve paginación bajo el dominio histórico.
        ("https://contrataciondelestado.es/sindicacion/sindicacion_643/x_20260708.atom", True),
        (None, False),
        # SSRF: ni dominios externos ni otros esquemas.
        ("https://evil.example.com/steal?data=1", False),
        ("file:///etc/passwd", False),
        # Un host parecido al oficial es lo que engaña a un filtro por texto.
        ("https://evilcontrataciondelestado.es/a.atom", False),
        ("https://contrataciondelestado.es.evil.com/a.atom", False),
        ("https://evil.com/contrataciondelestado.es", False),
        ("https://contrataciondelestado.es@evil.com/a.atom", False),
    ],
)
def test_parse_feed_links_solo_sigue_enlaces_de_place(siguiente: str | None, aceptada: bool):
    root = etree.fromstring(_atom(siguiente=siguiente))
    assert _parse_feed_links(root) == (siguiente if aceptada else None)


def test_entry_updated():
    entry = etree.fromstring(_ATOM_PAGE_1).find("{http://www.w3.org/2005/Atom}entry")
    assert _entry_updated(entry) == "2026-05-01T10:00:00Z"


class TestFetchAtomPage:
    def test_200_manda_las_cabeceras_condicionales_y_lee_el_etag(self):
        resp = MagicMock(status_code=200, headers={"ETag": '"abc"'})
        resp.iter_content.return_value = [_ATOM_PAGE_1]
        with patch("scraper.atom_live.requests.get", return_value=resp) as get:
            result = fetch_atom_page(_FEED_URL, etag='"my-etag"', last_modified="Thu, 01 May 2026")

        assert (result.status_code, result.content) == (200, _ATOM_PAGE_1)
        assert result.etag == '"abc"'
        headers = get.call_args.kwargs["headers"]
        assert headers["If-None-Match"] == '"my-etag"'
        assert headers["If-Modified-Since"] == "Thu, 01 May 2026"

    def test_304_not_modified(self):
        resp = MagicMock(status_code=304, content=b"", headers={})
        with patch("scraper.atom_live.requests.get", return_value=resp):
            result = fetch_atom_page(_FEED_URL, etag='"old"')
        assert (result.status_code, result.content) == (304, None)


class TestIterLiveEntries:
    def test_sin_cursor_solo_procesa_la_primera_pagina(self, fetch):
        entries, meta = _iterar(None)

        assert meta["pages_fetched"] == 1
        assert meta["stopped_reason"] == "bootstrap"
        assert len(entries) == 2

    def test_corta_al_llegar_al_cursor_y_avanza_al_mas_nuevo(self, fetch, eventos):
        cursor = "2026-05-01T09:30:00Z"
        entries, meta = _iterar(cursor)

        assert entries == ["2026-05-01T10:00:00Z"]
        assert meta["stopped_reason"] == "cursor_reached"
        assert meta["next_url"] is None
        assert cursor_siguiente(meta, cursor) == {
            "last_seen_updated": "2026-05-01T10:00:00Z",
            "etag": '"e1"',
            "last_modified": None,
        }
        eventos.assert_not_called()

    def test_pagina_y_solo_la_primera_lleva_cabeceras_condicionales(self, fetch):
        lm = "Sat, 05 Jul 2026 10:00:00 GMT"
        entries, meta = _iterar(_CURSOR_VIEJO, etag='"prev"', last_modified=lm)

        assert meta["pages_fetched"] == 2
        assert len(entries) == 4
        primera, segunda = (c.kwargs for c in fetch.call_args_list)
        assert (primera["etag"], primera["last_modified"]) == ('"prev"', lm)
        assert (segunda["etag"], segunda["last_modified"]) == (None, None)
        # Un solo plazo para todo el recorrido, no uno por página.
        assert segunda["limite"] == primera["limite"]

    def test_304_no_trae_nada(self, fetch):
        fetch.side_effect = [FetchResult(content=None, status_code=304)]
        entries, meta = _iterar("2026-05-01T09:00:00Z")

        assert entries == []
        assert meta["stopped_reason"] == "not_modified"

    def test_agotar_max_pages_conserva_el_cursor(self, fetch, eventos):
        """Sin haber llegado al cursor no se puede dar el hueco por leído."""
        _, meta = _iterar(_CURSOR_VIEJO, max_pages=1)

        assert meta["pages_fetched"] == 1
        assert meta["stopped_reason"] == "exhausted"
        assert meta["newest_updated"] == "2026-05-01T10:00:00Z"
        assert meta["next_url"] == _PAGE2_URL
        assert cursor_siguiente(meta, _CURSOR_VIEJO) == _SIN_AVANZAR
        assert eventos.call_args.args[0] == EVENTO_TOPE_SIN_CURSOR

    def test_cambio_de_hora_compara_instantes_no_texto(self, fetch):
        """Al volver al horario de invierno, ``02:10+01:00`` es posterior a
        ``02:50+02:00``, aunque como texto vaya antes."""
        posteriores = ["2026-10-25T02:10:00.5+01:00", "2026-10-25T02:55:00+02:00"]
        cursor = "2026-10-25T02:50:00+02:00"
        fetch.side_effect = [FetchResult(content=_atom(*posteriores, cursor), status_code=200)]

        entries, meta = _iterar(cursor)

        assert entries == posteriores
        assert meta["stopped_reason"] == "cursor_reached"
        assert meta["newest_updated"] == posteriores[0]


class _Pagina:
    """Respuesta en streaming que tarda ``segundos`` en dar cada uno de sus trozos."""

    status_code = 200

    def __init__(self, reloj: _Reloj, cuerpo: bytes, *, segundos: float, trozos: int = 2) -> None:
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


def _servir(monkeypatch: pytest.MonkeyPatch, *paginas: _Pagina) -> None:
    por_url = dict(zip((_FEED_URL, _PAGE2_URL), paginas, strict=False))
    monkeypatch.setattr(atom_live.requests, "get", lambda url, **kw: por_url[url])


def _segunda_pagina_muda(reloj: _Reloj, *, segundos: float) -> Callable[..., FetchResult]:
    """``fetch_atom_page`` que sirve la primera y agota los reintentos en la segunda."""

    def fetch(url: str, **_: Any) -> FetchResult:
        if url == _FEED_URL:
            return FetchResult(content=_ATOM_PAGE_1, status_code=200)
        reloj.sleep(segundos)
        raise requests.ReadTimeout("sin respuesta")

    return fetch


class TestPresupuestoDeTiempo:
    """Sin tope, una lectura del feed que gotea dura hasta que GitHub mata el step.

    Pasan por el ``fetch_atom_page`` real porque el tope tiene que cortar una
    página a medias: ``REQUEST_TIMEOUT`` es por lectura de socket, y una página
    que gotea no lo agota nunca.
    """

    def test_agotado_a_media_pagina_conserva_lo_leido_y_no_avanza_el_cursor(
        self, reloj: _Reloj, eventos: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lenta = _Pagina(reloj, _ATOM_PAGE_2, segundos=30, trozos=10)
        _servir(monkeypatch, _Pagina(reloj, _ATOM_PAGE_1, segundos=10), lenta)

        entries, meta = _iterar(_CURSOR_VIEJO, presupuesto_s=100)

        assert entries == ["2026-05-01T10:00:00Z", "2026-05-01T09:00:00Z"]
        assert meta["pages_fetched"] == 1
        assert meta["stopped_reason"] == "time_budget"
        # La página cortada se descarta, así que es la primera sin leer.
        assert meta["next_url"] == _PAGE2_URL
        assert lenta.leidos < 10
        # ``iter_content`` no devuelve nada hasta llenar el trozo: uno grande
        # deja sin mirar el plazo justo en la página que gotea.
        assert lenta.chunk_size <= 8_192
        assert cursor_siguiente(meta, _CURSOR_VIEJO) == _SIN_AVANZAR
        eventos.assert_called_once()
        assert eventos.call_args.args[0] == EVENTO_TOPE_SIN_CURSOR
        assert "stopped=time_budget" in eventos.call_args.kwargs["detail"]

    def test_agotado_sin_una_sola_pagina_es_un_fallo_de_descarga(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Cero páginas leídas no es una pasada corta: darla por buena saldría en verde."""
        _servir(monkeypatch, _Pagina(reloj, _ATOM_PAGE_1, segundos=30, trozos=10))
        resilience.placsp_breaker.close()

        with pytest.raises(resilience.PlazoAgotadoError):
            _iterar(_CURSOR_VIEJO, presupuesto_s=100)

        # El plazo es de quien llama: ni abre el circuito ni se reintenta.
        assert resilience.placsp_breaker.fail_counter == 0
        assert reloj.ahora < 1000 + 100 + 30 + 1

    def test_servidor_mudo_con_el_plazo_vencido_conserva_lo_leido(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Los reintentos de una página no miran el plazo: se lo pueden comer ellos."""
        registro = MagicMock()
        monkeypatch.setattr(atom_live, "log", registro)
        monkeypatch.setattr(atom_live, "fetch_atom_page", _segunda_pagina_muda(reloj, segundos=120))

        entries, meta = _iterar(_CURSOR_VIEJO, presupuesto_s=100)

        assert len(entries) == 2
        assert meta["stopped_reason"] == "time_budget"
        cortada = [c for c in registro.warning.call_args_list if c.args == ("atom_live_page_cut",)]
        assert [c.kwargs for c in cortada] == [
            {"page": 2, "duration_s": 120.0, "error": "ReadTimeout: sin respuesta"}
        ]

    def test_una_pagina_intermedia_retirada_conserva_lo_leido(self, fetch: MagicMock) -> None:
        """Con tiempo de sobra: el 404 de la página 2 no tira la 1."""
        retirada = requests.Response()
        retirada.status_code = 404
        fetch.side_effect = [
            FetchResult(content=_ATOM_PAGE_1, status_code=200, etag='"e1"'),
            requests.HTTPError("404", response=retirada),
        ]

        entries, meta = _iterar(_CURSOR_VIEJO, presupuesto_s=100)

        assert len(entries) == 2
        assert (meta["stopped_reason"], meta["next_url"]) == ("page_gone", _PAGE2_URL)
        # Queda hueco: el cursor no puede saltar a lo más nuevo.
        assert cursor_siguiente(meta, _CURSOR_VIEJO) == _SIN_AVANZAR

    def test_servidor_mudo_con_tiempo_de_sobra_sigue_siendo_un_fallo(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(atom_live, "fetch_atom_page", _segunda_pagina_muda(reloj, segundos=50))

        with pytest.raises(requests.ReadTimeout):
            _iterar(_CURSOR_VIEJO, presupuesto_s=100)

    def test_con_tiempo_de_sobra_llega_al_cursor_y_mide_cada_pagina(
        self, reloj: _Reloj, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Sin esas medidas, un cuelgue y una página lenta son el mismo silencio."""
        registro = MagicMock()
        monkeypatch.setattr(atom_live, "log", registro)
        _servir(
            monkeypatch,
            _Pagina(reloj, _ATOM_PAGE_1, segundos=10),
            _Pagina(reloj, _ATOM_PAGE_2, segundos=15),
        )

        _, meta = _iterar("2026-05-01T07:00:00Z", presupuesto_s=100)

        assert meta["pages_fetched"] == 2
        assert meta["stopped_reason"] == "cursor_reached"
        paginas = [c.kwargs for c in registro.info.call_args_list if c.args == ("atom_live_page",)]
        assert paginas == [
            {"page": 1, "entries": 2, "bytes": len(_ATOM_PAGE_1), "duration_s": 20.0},
            {"page": 2, "entries": 2, "bytes": len(_ATOM_PAGE_2), "duration_s": 30.0},
        ]


def test_conector_placsp_pasa_el_etag_del_cursor():
    cursor = {
        "last_seen_updated": "2026-07-04T00:00:00Z",
        "etag": '"prev"',
        "last_modified": "lm",
    }
    meta = {
        "newest_updated": None,
        "etag": '"prev"',
        "last_modified": "lm",
        "stopped_reason": "not_modified",
    }
    conector = PlacspAtomConnector()
    with patch("scraper.atom_live.iter_live_entries", return_value=([], meta)) as mock_iter:
        assert list(conector.fetch(cursor)) == []

    assert mock_iter.call_args.kwargs["etag"] == '"prev"'
    assert mock_iter.call_args.kwargs["last_modified"] == "lm"
    assert conector.new_cursor() == cursor


def test_una_entry_posterior_a_ahora_entra_y_no_mueve_el_cursor(fetch: MagicMock) -> None:
    futura = "2099-12-31T10:00:00+01:00"
    cursor = "2026-05-01T09:30:00Z"
    fetch.side_effect = [
        FetchResult(content=_atom(futura, "2026-05-01T10:00:00Z", cursor), status_code=200)
    ]

    entries, meta = _iterar(cursor)

    assert entries == [futura, "2026-05-01T10:00:00Z"]
    siguiente = cursor_siguiente(meta, cursor)
    assert siguiente is not None
    assert siguiente["last_seen_updated"] == "2026-05-01T10:00:00Z"


#: Un cursor posterior a ahora, y cuándo se guardó.
_CURSOR_FUTURO = {
    "last_seen_updated": "2099-12-31T10:00:00+01:00",
    "etag": '"e1"',
    "last_modified": "lm",
    "updated_at": "2026-05-01T09:30:00+00:00",
}


@pytest.mark.parametrize("paginas", [50, 1], ids=["llega", "se_corta"])
@pytest.mark.parametrize(
    "conector",
    [PlacspAtomConnector, lambda: FeedSindicacionPlacsp(_PAGE2_URL.replace("page=2", "page=1"))],
    ids=["placsp", "sindicacion"],
)
def test_un_cursor_guardado_posterior_a_ahora_relee_desde_que_se_guardo(
    fetch: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    conector: Callable[[], PlacspAtomConnector | FeedSindicacionPlacsp],
    paginas: int,
) -> None:
    """Lo publicado desde esa pasada no está leído, y un 304 lo escondería."""
    monkeypatch.setattr(atom_live.settings, "DAILY_MAX_PAGES", paginas)
    # Un feed sin tanda en un festivo largo: la segunda página es de tres días antes.
    segunda = _atom("2026-04-28T10:00:00Z", "2026-04-20T10:00:00Z")
    fetch.side_effect = lambda url, **_: FetchResult(
        content=segunda if url == _PAGE2_URL else _ATOM_PAGE_1, status_code=200, etag='"e2"'
    )
    lector = conector()

    leidas = [raw.natural_id for raw in lector.fetch(_CURSOR_FUTURO)]

    assert (
        leidas
        == ["2026-05-01T10:00:00Z", "2026-05-01T09:00:00Z", "2026-04-28T10:00:00Z"][
            : 3 if paginas > 1 else 2
        ]
    )
    assert fetch.call_args_list[0].kwargs["etag"] is None
    siguiente = lector.new_cursor()
    assert siguiente is not None
    if paginas > 1:
        assert siguiente["last_seen_updated"] == "2026-05-01T10:00:00Z"
    else:
        assert siguiente["last_seen_updated"] < "2026-04-28"


def test_un_cursor_posterior_a_ahora_relee_desde_lo_ultimo_guardado_de_su_fuente(
    tmp_db: Any, fetch: MagicMock
) -> None:
    """La fecha del cursor la renueva cada pasada, haya leído algo o no: no sirve de punto."""
    db, _ = tmp_db

    def hace(dias: int) -> str:
        return (datetime.now(UTC) - timedelta(days=dias)).isoformat()

    guardadas = [("placsp", 20), ("placsp", 40), ("placsp", -9), ("ted", 1), ("bulk_202601", 1)]
    for n, (fuente, dias) in enumerate(guardadas):
        sembrar_licitacion(f"E{n}", "A", fuente=fuente, fecha_actualizacion_fuente=hace(dias))
    db.set_cursor("placsp", **{k: v for k, v in _CURSOR_FUTURO.items() if k != "updated_at"})
    sin_leer = [hace(1), hace(10), hace(19), hace(23)]
    fetch.side_effect = lambda *_, **__: FetchResult(_atom(*sin_leer, hace(25)), 200)

    def leidas() -> list[str]:
        return [raw.natural_id for raw in PlacspAtomConnector().fetch(db.get_cursor("placsp"))]

    assert leidas() == sin_leer

    # Esa pasada se cayó tras escribir lo más nuevo: la siguiente parte del mismo sitio.
    sembrar_licitacion("E9", "A", fecha_actualizacion_fuente=hace(1))
    assert leidas() == sin_leer
