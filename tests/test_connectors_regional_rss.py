"""Parsing contracts for the official Galicia and Euskadi regional RSS feeds."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest
from pytest import MonkeyPatch

from scraper.connectors.base import ConnectorRunResult, RawNotice
from scraper.connectors.euskadi import EuskadiRssConnector
from scraper.connectors.galicia import GaliciaRssConnector

_FIXTURES = Path(__file__).parent / "fixtures"


class _Response:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.headers: dict[str, str] = {}

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int) -> list[bytes]:
        return [self.content]

    def close(self) -> None:
        return None


class _Session:
    """Devuelve ``content`` salvo para las URLs de ``por_url``."""

    def __init__(self, content: bytes, por_url: dict[str, bytes]) -> None:
        self.content = content
        self.por_url = por_url
        self.calls: list[str] = []

    def get(self, url: str, **_kwargs: Any) -> _Response:
        self.calls.append(url)
        return _Response(self.por_url.get(url, self.content))


def _ficha_url(carpeta: str) -> str:
    return (
        "https://www.contratacion.euskadi.eus/webkpe00-kpeperfi/es/contenidos/"
        f"anuncio_contratacion/{carpeta}/es_doc/index.html"
    )


#: Recortes de dos fichas reales del 2026-12-01: la del VEEAM dice «Contrato
#: menor: Sí»; la de ``expjaso767375`` (procedimiento abierto), «No».
_FICHA_MENOR = "euskadi/ficha_expcm553288_menor.html"
_FICHA_ABIERTO = "euskadi/ficha_expjaso767375_abierto.html"


def _leer(
    connector: Any,
    fichero: str,
    cursor: dict[str, Any] | None = None,
    *,
    ficha: str | None = None,
    cambio: tuple[bytes, bytes] = (b"", b""),
) -> list[RawNotice]:
    """Pasa ``fichero`` por ``fetch``, con ``cambio`` aplicado; ``ficha`` es la del VEEAM."""
    connector._session = _Session(
        (_FIXTURES / fichero).read_bytes().replace(*cambio),
        {_ficha_url("expcm553288"): (_FIXTURES / ficha).read_bytes()} if ficha else {},
    )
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
    cursor = {"last_seen_updated": "2026-12-01T11:41:09+00:00"}

    notices = _leer(EuskadiRssConnector(), _EUSKADI_ES, cursor)

    assert [n.natural_id for n in notices] == ["exposakisap2026002204", "expjaso767673"]


def test_euskadi_mapea_solo_lo_que_el_feed_da() -> None:
    """Título, enlace, fecha y el tipo de contrato de sus categorías; nada más.

    Las otras categorías son organismos sin rol fijo: no se elige órgano. La
    ficha se pide solo para saber si es contrato menor; aquí dice que no.
    """
    connector = EuskadiRssConnector()
    veeam, *_ = _leer(connector, _EUSKADI_ES, ficha=_FICHA_ABIERTO)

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
    assert (lic.tipo_contrato, lic.tecnologia, lic.ccaa) == (
        "Servicios",
        "CLOUD_INFRA",
        "País Vasco",
    )
    sin_dato = (lic.organo_contratacion, lic.importe, lic.importe_tipo, lic.estado)
    assert (*sin_dato, lic.fecha_limite) == (None,) * 5


def test_euskadi_descarta_el_contrato_menor_que_dice_su_ficha() -> None:
    """Los menores están fuera del alcance (D16) y el RSS no lo dice: solo la ficha."""
    connector = EuskadiRssConnector()
    veeam, *_ = _leer(connector, _EUSKADI_ES, ficha=_FICHA_MENOR)

    assert connector.parse(veeam) is None
    assert connector._session.calls[-1] == _ficha_url("expcm553288")


def test_euskadi_sin_senal_tecnologica_no_pide_la_ficha() -> None:
    """Crioanalgesia y equipamiento audiovisual: una petición por aviso descartado sería gratuita."""
    connector = EuskadiRssConnector()
    _, *otros = _leer(connector, _EUSKADI_ES)

    assert [connector.parse(n) for n in otros] == [None, None]
    assert connector._session.calls == [connector.feed_url]


def test_euskadi_una_ficha_que_no_dice_si_es_menor_falla_y_no_se_ingiere() -> None:
    """Antes la DLQ que un menor colado: la ficha cambió de forma o no cargó."""
    connector = EuskadiRssConnector()
    veeam, *_ = _leer(connector, _EUSKADI_ES)  # la «ficha» es el propio RSS

    with pytest.raises(ValueError, match="expcm553288"):
        connector.parse(veeam)


def test_euskadi_fecha_la_publicacion_en_el_dia_de_madrid() -> None:
    """A las 23:30 UTC ya es el día siguiente en Madrid, que es el que publica la agregada."""
    connector = EuskadiRssConnector()
    notices = _leer(
        connector,
        _EUSKADI_ES,
        ficha=_FICHA_ABIERTO,
        cambio=(b"Tue, 01 Dec 2026 09:09:05 GMT", b"Tue, 01 Dec 2026 23:30:00 GMT"),
    )

    parsed = connector.parse(next(n for n in notices if n.natural_id == "expcm553288"))

    assert parsed is not None
    assert parsed.licitacion.fecha_publicacion == "2026-12-02"
    assert parsed.licitacion.fecha_actualizacion_fuente == "2026-12-01T23:30:00+00:00"


_PUBDATE_GALICIA = b"jue., 19 nov. 2026 09:21:32 +0100"


@pytest.mark.parametrize(
    ("cambio", "publicada"),
    [
        ((b"", b""), "2026-11-19T09:21:00+00:00"),
        # El RFC 822 es opt-in por fuente: legible o no, sigue siendo la última modificación.
        ((_PUBDATE_GALICIA, b"Tue, 01 Dec 2026 10:00:00 +0100"), "2026-11-19T09:21:00+00:00"),
        ((_PUBDATE_GALICIA, b"20-11-2026 07:53"), "2026-11-20T07:53:00+00:00"),
        (("límite".encode("latin-1"), b"l&iacute;mite"), "2026-11-19T09:21:00+00:00"),
    ],
    ids=["real", "pubdate_en_ingles", "pubdate_numerico", "acentos_como_entidades"],
)
def test_galicia_real_se_fecha_por_la_descripcion(
    cambio: tuple[bytes, bytes], publicada: str
) -> None:
    """Su ``pubDate`` es la última modificación del item, en castellano; la
    publicación está en la descripción y el RFC 822 de Euskadi no la adelanta."""
    connector = GaliciaRssConnector()

    (notice,) = _leer(connector, "galicia/rss_2026-12-01.xml", cambio=cambio)
    parsed = connector.parse(notice)

    assert connector._session.calls == [connector.feed_url]
    assert notice.natural_id == "829622"
    assert notice.payload["published"] == publicada
    assert connector.new_cursor() == {"last_seen_updated": publicada}
    assert parsed is not None
    assert parsed.licitacion.id_externo == "galicia_rss:829622"
    assert parsed.licitacion.ccaa == "Galicia"
    assert parsed.licitacion.tipo_contrato == "Servizos"
    assert parsed.licitacion.importe == 392040.0
    # El anuncio dice 14:00, que son las de la península: con `+00:00` salía a las 15:00.
    assert parsed.licitacion.fecha_limite == "2026-12-23T13:00:00+00:00"
    assert parsed.licitacion.estado == "PUB"
    assert (
        parsed.licitacion.organo_contratacion
        == "Axencia para a Modernización Tecnolóxica de Galicia (AMTEGA)"
    )


@pytest.mark.parametrize(
    "cambio",
    [
        *(
            pytest.param((b"AMT-2027-0015: ", b"Limpeza, prazo " + fecha + b": "), id=f"titulo-{n}")
            for n, fecha in enumerate(
                (
                    b"ata o 31/12/2099",
                    b"01-02-2026",
                    b"45-67-9999",
                    "Data de publicación na plataforma: 31/12/2099".encode("latin-1"),
                )
            )
        ),
        pytest.param((b"(AMTEGA)", b"(AMTEGA) 31/12/2099"), id="otro-campo"),
    ],
)
def test_galicia_se_fecha_por_su_etiqueta_y_no_por_otra_fecha_del_aviso(
    cambio: tuple[bytes, bytes],
) -> None:
    connector = GaliciaRssConnector()

    (notice,) = _leer(connector, "galicia/rss_2026-12-01.xml", cambio=cambio)

    assert notice.payload["published"] == "2026-11-19T09:21:00+00:00"
    assert connector.new_cursor() == {"last_seen_updated": "2026-11-19T09:21:00+00:00"}


@pytest.mark.parametrize(
    ("publicada", "guardada"),
    [
        (b"31-11-2026 09:21", None),
        (b"19-11-2026 25:61", "2026-11-19"),
        # Una fecha posterior a hoy se conserva en el aviso, pero no mueve el cursor.
        (b"31-12-2099 09:21", "2099-12-31T09:21:00+00:00"),
    ],
)
def test_galicia_el_cursor_solo_avanza_con_una_fecha_que_existe_y_ha_pasado(
    publicada: bytes, guardada: str | None
) -> None:
    connector = GaliciaRssConnector()

    (notice,) = _leer(
        connector, "galicia/rss_2026-12-01.xml", cambio=(b"19-11-2026 09:21", publicada)
    )

    assert notice.payload["published"] == guardada
    assert connector.new_cursor() == (
        {"last_seen_updated": "2026-11-19"} if guardada == "2026-11-19" else None
    )


def test_galicia_un_cursor_posterior_a_hoy_no_oculta_los_avisos_y_se_corrige() -> None:
    connector = GaliciaRssConnector()

    notices = _leer(
        connector,
        "galicia/rss_2026-12-01.xml",
        {"last_seen_updated": "2099-12-31T00:00:00+00:00"},
    )

    assert [n.natural_id for n in notices] == ["829622"]
    assert connector.new_cursor() == {"last_seen_updated": "2026-11-19T09:21:00+00:00"}


def test_euskadi_un_pubdate_fuera_del_calendario_se_queda_sin_fecha_y_el_feed_se_lee() -> None:
    connector = EuskadiRssConnector()

    notices = _leer(
        connector,
        _EUSKADI_ES,
        cambio=(b"Tue, 01 Dec 2026 09:09:05 GMT", b"Fri, 31 Dec 9999 23:30:00 -0100"),
    )

    assert [n.payload["published"] for n in notices] == [
        None,
        "2026-12-01T11:41:17+00:00",
        "2026-12-01T11:41:09+00:00",
    ]


def test_euskadi_un_pubdate_posterior_a_hoy_no_mueve_el_cursor() -> None:
    connector = EuskadiRssConnector()

    _leer(
        connector,
        _EUSKADI_ES,
        cambio=(b"Tue, 01 Dec 2026 11:41:17 GMT", b"Thu, 31 Dec 2099 11:41:17 GMT"),
    )

    assert connector.new_cursor() == {"last_seen_updated": "2026-12-01T11:41:09+00:00"}


@pytest.mark.parametrize(
    ("descripcion", "campo", "valor"),
    [
        *(
            (
                f"Estado: En curso Órgano de contratación: {organo} Sistema de contratación: Non "
                "aplica Compra pública estratéxica: Motívase a excepción "
                "Tipo de procedemento: Abertos",
                "organo_contratacion",
                organo,
            )
            for organo in (
                "Consorcio Interuniversitario do Sistema Universitario de Galicia (CISUG)",
                "Axencia de Data e Innovación",
            )
        ),
        # Sin importe detrás, las fechas no se arrastran al tipo.
        (
            "Estado: En curso Tipo de contrato: Servizos Data de publicación na plataforma: "
            "29-07-2026 07:53 Data e hora límite de presentación de ofertas: 07-09-2026 23:59",
            "tipo_contrato",
            "Servizos",
        ),
    ],
    ids=["organo_con_sistema", "organo_con_data", "tipo_sin_importe"],
)
def test_galicia_corta_cada_campo_en_la_etiqueta_siguiente(
    descripcion: str, campo: str, valor: str
) -> None:
    parsed = GaliciaRssConnector().parse(_aviso("Subministración de licenzas SAP", descripcion))

    assert parsed is not None
    assert getattr(parsed.licitacion, campo) == valor


#: Lo que el SERGAS pone en todos sus avisos (galicia_rss:829511, 2026-11-05).
_LUGAR_SILEX = (
    "Lugar de presentación de ofertas: El expediente se licitará a través del "
    "sistema de licitación electrónica de la Xunta de Galicia (SILEX)."
)


def _aviso(title: str, description: str) -> RawNotice:
    return RawNotice(
        "829511",
        {
            "title": f"{title} - ID: 829511",
            "link": "https://www.contratosdegalicia.gal//licitacion?N=829511",
            "description": description,
            "published": "2026-11-05T08:42:00+00:00",
        },
    )


@pytest.mark.parametrize(
    ("connector", "titulo", "descripcion"),
    [
        (
            GaliciaRssConnector(),
            "AB-ASS1-26-048. Suministro de dos vehículos de nueve plazas",
            f"Estado: En curso Tipo de contrato: Subministracións {_LUGAR_SILEX}",
        ),
        (
            EuskadiRssConnector(),
            "Altzarien hornidura / Suministro de mobiliario",
            "Lizitazio elektronikoa. Sinadura elektronikoa beharrezkoa.",
        ),
    ],
    ids=["galicia", "euskadi"],
)
def test_discards_notice_whose_only_signal_is_tramitacion_boilerplate(
    connector: Any, titulo: str, descripcion: str
) -> None:
    assert connector.parse(_aviso(titulo, descripcion)) is None


@pytest.mark.parametrize(
    ("titulo", "descripcion", "tecnologia", "keyword_de_tramitacion"),
    [
        (
            "Implantación de una plataforma de licitación electrónica",
            _LUGAR_SILEX,
            "ADMIN_ELECTRONICA",
            True,
        ),
        ("CTM-2026-0011: Subministración", f"Obxecto: sistema ERP {_LUGAR_SILEX}", "ERP", False),
    ],
    ids=["en_el_titulo", "firme_en_la_descripcion"],
)
def test_galicia_keeps_firm_keywords(
    titulo: str, descripcion: str, tecnologia: str, keyword_de_tramitacion: bool
) -> None:
    parsed = GaliciaRssConnector().parse(_aviso(titulo, descripcion))

    assert parsed is not None
    assert parsed.licitacion.tecnologia == tecnologia
    keywords = parsed.licitacion.raw_keywords
    assert keywords is not None
    assert ("licitación electrónica" in keywords) is keyword_de_tramitacion


@pytest.mark.parametrize(("errores", "codigo"), [(0, 0), (1, 1)])
@pytest.mark.parametrize("fuente", ["galicia", "euskadi"])
def test_cli_returns_connector_status(
    monkeypatch: MonkeyPatch, fuente: str, errores: int, codigo: int
) -> None:
    vistas: list[str] = []

    def _run(connector: Any) -> ConnectorRunResult:
        vistas.append(connector.source_id)
        return ConnectorRunResult(source_id=connector.source_id, errores=errores)

    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr("scraper.connectors.base.run_connector", _run)

    assert importlib.import_module(f"scraper.connectors.{fuente}").main([]) == codigo
    assert vistas == [f"{fuente}_rss"]
