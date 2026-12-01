"""Parsing contracts for the official Galicia and Euskadi regional RSS feeds."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from scraper.connectors.base import ConnectorRunResult, RawNotice
from scraper.connectors.euskadi import EuskadiRssConnector
from scraper.connectors.galicia import GaliciaRssConnector

_FIXTURES = Path(__file__).parent / "fixtures"


class _Response:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None


class _Session:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append((url, kwargs))
        return _Response(self.content)


_GALICIA_RSS = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<rss version="2.0"><channel><item>
<title><![CDATA[AXI-2026-0028: Servizo de mantemento SAP - ID: 828765]]></title>
<link>https://www.contratosdegalicia.gal/licitacion?N=828765</link>
<description><![CDATA[<p><b>Estado:</b> En curso</p><p><b>&Oacute;rgano de contrataci&oacute;n:</b> Axencia Galega</p><p><b>Tipo de contrato:</b> Servizos</p><p><b>Importe:</b> 2.364.210,48 &euro;</p><p><b>Data de publicaci&oacute;n na plataforma:</b> 29-07-2026 07:53</p><p><b>Data e hora l&iacute;mite de presentaci&oacute;n de ofertas:</b> 07-09-2026 23:59</p>]]></description>
<guid>https://www.contratosdegalicia.gal/licitacion?N=828765</guid><pubDate>29-07-2026 07:53</pubDate>
</item></channel></rss>"""


def test_galicia_rss_fetches_and_parses_an_official_shape() -> None:
    session = _Session(_GALICIA_RSS)
    connector = GaliciaRssConnector(session=session)

    notices = list(connector.fetch(None))
    parsed = connector.parse(notices[0])

    assert session.calls[0][0] == connector.feed_url
    assert notices[0].natural_id == "828765"
    assert parsed is not None
    assert parsed.licitacion.id_externo == "galicia_rss:828765"
    assert parsed.licitacion.ccaa == "Galicia"
    assert parsed.licitacion.importe == 2364210.48
    assert parsed.licitacion.fecha_limite == "2026-09-07T23:59:00+00:00"
    assert connector.new_cursor() == {"last_seen_updated": "2026-07-29T07:53:00+00:00"}


def _leer(connector: Any, fichero: str, cursor: dict[str, Any] | None = None) -> list[RawNotice]:
    connector._session = _Session((_FIXTURES / fichero).read_bytes())
    return list(connector.fetch(cursor))


#: Recorte del RSS real de Euskadi del 2026-12-01 (tres de sus 50 items, bytes
#: intactos): sus enlaces no llevan ``?N=`` ni ``ID:``, el ``pubDate`` es RFC 822
#: y la ``description`` repite el título sin más.
_EUSKADI_ES = "euskadi/rss_es_2026-12-01.xml"


def test_euskadi_real_emite_cada_anuncio_con_la_carpeta_como_id() -> None:
    connector = EuskadiRssConnector()

    notices = _leer(connector, _EUSKADI_ES)

    assert [n.natural_id for n in notices] == [
        "expcm553288",
        "exposakisap2026002204",
        "expjaso767673",
    ]
    assert notices[0].payload["published"] == "2026-12-01T09:09:05+00:00"
    assert connector.new_cursor() == {"last_seen_updated": "2026-12-01T11:41:17+00:00"}


def test_euskadi_el_mismo_anuncio_en_euskera_tiene_el_mismo_id() -> None:
    """``es_doc`` y ``eu_doc`` cuelgan de la misma carpeta: el id no depende del idioma."""
    (euskera,) = _leer(EuskadiRssConnector(), "euskadi/rss_eu_2026-12-01.xml")

    assert euskera.natural_id == "expcm553288"


def test_euskadi_una_segunda_pasada_no_reemite_lo_ya_visto() -> None:
    connector = EuskadiRssConnector()

    notices = _leer(connector, _EUSKADI_ES, {"last_seen_updated": "2026-12-01T11:41:09+00:00"})

    assert [n.natural_id for n in notices] == ["exposakisap2026002204", "expjaso767673"]


def test_euskadi_mapea_solo_lo_que_el_feed_da() -> None:
    """Título, enlace, fecha y el tipo de contrato de sus categorías; nada más.

    Las otras categorías son organismos sin rol fijo (unas veces el
    departamento va antes que la unidad, otras después): no se elige órgano.
    """
    connector = EuskadiRssConnector()
    veeam, *otros = _leer(connector, _EUSKADI_ES)

    parsed = connector.parse(veeam)

    assert parsed is not None
    lic = parsed.licitacion
    assert lic.id_externo == "euskadi_rss:expcm553288"
    assert lic.titulo == "Mantenimiento de licencias VEEAM BACKUP"
    assert lic.url == (
        "https://www.euskadi.eus/contenidos/anuncio_contratacion/expcm553288/es_doc/index.html"
    )
    assert lic.fecha_publicacion == "2026-12-01"
    assert lic.fecha_actualizacion_fuente == "2026-12-01T09:09:05+00:00"
    assert lic.tipo_contrato == "Servicios"
    assert lic.tecnologia == "CLOUD_INFRA"
    assert lic.ccaa == "País Vasco"
    assert (lic.organo_contratacion, lic.importe, lic.importe_tipo, lic.estado) == (
        None,
        None,
        None,
        None,
    )
    assert lic.fecha_limite is None
    # Crioanalgesia y equipamiento audiovisual: sin señal tecnológica.
    assert [connector.parse(n) for n in otros] == [None, None]


def test_galicia_real_sigue_fechando_por_la_descripcion() -> None:
    """Su ``pubDate`` es RFC 822 en castellano (``jue., 19 nov. 2026 …``).

    No es la fecha de publicación sino la de la última modificación del item, y
    la de verdad está en la descripción: el soporte RFC 822 que necesita Euskadi
    no puede adelantarla. ``email.utils`` no entiende los meses en castellano.
    """
    connector = GaliciaRssConnector()

    (notice,) = _leer(connector, "galicia/rss_2026-12-01.xml")
    parsed = connector.parse(notice)

    assert notice.natural_id == "829622"
    assert notice.payload["published"] == "2026-11-19T09:21:00+00:00"
    assert parsed is not None
    assert parsed.licitacion.tipo_contrato == "Servizos"
    assert parsed.licitacion.importe == 392040.0


#: Lo que el SERGAS pone en todos sus avisos (galicia_rss:829511, 2026-11-05).
_LUGAR_SILEX = (
    "Lugar de presentación de ofertas: El expediente se licitará a través del "
    "sistema de licitación electrónica de la Xunta de Galicia (SILEX)."
)


def _galicia(title: str, description: str) -> RawNotice:
    return RawNotice(
        "829511",
        {
            "title": f"{title} - ID: 829511",
            "link": "https://www.contratosdegalicia.gal//licitacion?N=829511",
            "description": description,
            "published": "2026-11-05T08:42:00+00:00",
        },
    )


def test_galicia_discards_notice_whose_only_signal_is_tramitacion_boilerplate() -> None:
    parsed = GaliciaRssConnector().parse(
        _galicia(
            "AB-ASS1-26-048. Suministro de dos vehículos de nueve plazas",
            f"Estado: En curso Tipo de contrato: Subministracións {_LUGAR_SILEX}",
        )
    )

    assert parsed is None


def test_galicia_keeps_tramitacion_keyword_when_the_title_names_it() -> None:
    parsed = GaliciaRssConnector().parse(
        _galicia("Implantación de una plataforma de licitación electrónica", _LUGAR_SILEX)
    )

    assert parsed is not None
    assert parsed.licitacion.tecnologia == "ADMIN_ELECTRONICA"


def test_galicia_keeps_firm_keyword_from_the_description() -> None:
    parsed = GaliciaRssConnector().parse(
        _galicia("CTM-2026-0011: Subministración", f"Obxecto: sistema ERP {_LUGAR_SILEX}")
    )

    assert parsed is not None
    assert parsed.licitacion.tecnologia == "ERP"
    assert parsed.licitacion.raw_keywords is not None
    assert "licitación electrónica" not in parsed.licitacion.raw_keywords


def test_euskadi_discards_notice_whose_only_signal_is_basque_tramitacion() -> None:
    parsed = EuskadiRssConnector().parse(
        RawNotice(
            "expjaso700102",
            {
                "title": "Altzarien hornidura / Suministro de mobiliario",
                "link": "https://www.euskadi.eus/contenidos/anuncio_contratacion/expjaso700102/es_doc/index.html",
                "description": "Lizitazio elektronikoa. Sinadura elektronikoa beharrezkoa.",
                "published": "2026-11-05T08:00:00+00:00",
            },
        )
    )

    assert parsed is None


def test_galicia_cli_initializes_db_and_returns_connector_status(monkeypatch: Any) -> None:
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        "scraper.connectors.base.run_connector",
        lambda connector: ConnectorRunResult(source_id=connector.source_id),
    )

    assert GaliciaRssConnector.source_id == "galicia_rss"
    from scraper.connectors.galicia import main

    assert main([]) == 0


def test_euskadi_cli_returns_nonzero_when_connector_reports_errors(monkeypatch: Any) -> None:
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        "scraper.connectors.base.run_connector",
        lambda connector: ConnectorRunResult(source_id=connector.source_id, errores=1),
    )

    from scraper.connectors.euskadi import main

    assert main([]) == 1
