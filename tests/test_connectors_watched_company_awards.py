"""Contratos del carril PLACSP de adjudicaciones por empresa vigilada."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest
import requests
from lxml import etree
from pytest import MonkeyPatch

from db.dlq import list_unresolved
from scraper import atom_live
from scraper.atom_live import FetchResult, PasadaAtom
from scraper.connectors.base import RawNotice, run_connector
from scraper.connectors.watched_company_awards import (
    AMBITO_HUECO,
    ANALYSIS_UNIVERSE,
    INCLUSION_REASON,
    PRESUPUESTO_ATOM_S,
    SOURCE_ID,
    PlacspWatchedCompanyAwardsBulkConnector,
    PlacspWatchedCompanyAwardsConnector,
    compartir_pasada,
    ejecutar,
)

_ORGANO = "10000000000042"


def _entry(
    *,
    nif: str,
    contract_id: str = "WATCH-001",
    organo: str | None = _ORGANO,
    updated: str = "2026-07-30T09:00:00Z",
) -> tuple[Any, str]:
    party = (
        "<cacext:LocatedContractingParty><cac:Party><cac:PartyIdentification>"
        f'<cbc:ID schemeName="ID_PLATAFORMA">{organo}</cbc:ID>'
        "</cac:PartyIdentification></cac:Party></cacext:LocatedContractingParty>"
        if organo
        else ""
    )
    xml = textwrap.dedent(
        f"""\
        <feed xmlns="http://www.w3.org/2005/Atom"
              xmlns:cbc="urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2"
              xmlns:cac="urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2"
              xmlns:cacext="urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2">
          <entry>
            <id>https://contratacion.example/{contract_id}</id>
            <title>Servicio no tecnológico observado por empresa</title>
            <updated>{updated}</updated>
            <summary>Expediente de prueba</summary>
            <link href="https://contratacion.example/{contract_id}"/>
            <cacext:ContractFolderStatus>
              <cbc:ContractFolderID>{contract_id}</cbc:ContractFolderID>
              {party}
              <cac:ProcurementProject>
                <cbc:Name>Servicio no tecnológico observado por empresa</cbc:Name>
              </cac:ProcurementProject>
              <cac:TenderResult>
                <cbc:AwardDate>2026-07-29</cbc:AwardDate>
                <cac:WinningParty>
                  <cac:PartyName><cbc:Name>Empresa Vigilada S.L.</cbc:Name></cac:PartyName>
                  <cac:PartyIdentification><cbc:ID>{nif}</cbc:ID></cac:PartyIdentification>
                </cac:WinningParty>
              </cac:TenderResult>
            </cacext:ContractFolderStatus>
          </entry>
        </feed>
        """
    ).encode()
    root = etree.fromstring(xml)
    entry = root.find("{http://www.w3.org/2005/Atom}entry")
    assert entry is not None
    return entry, updated


def test_parse_unfiltered_persists_non_technology_award_for_watched_nif() -> None:
    entry, updated = _entry(nif="B-12345674")
    connector = PlacspWatchedCompanyAwardsConnector({"B12345674"})

    parsed = connector.parse(RawNotice(natural_id="notice", payload=(entry, updated)))

    assert parsed is not None
    # Acotada por el órgano, como la del feed principal (RFC de identidad PLACSP).
    assert parsed.licitacion.id_externo == f"{SOURCE_ID}:{_ORGANO}:WATCH-001"
    assert parsed.licitacion.organo_ref_fuente == _ORGANO
    assert parsed.licitacion.fuente == SOURCE_ID
    assert parsed.licitacion.tecnologia is None
    assert parsed.licitacion.analysis_universe == ANALYSIS_UNIVERSE
    assert parsed.licitacion.inclusion_reason == INCLUSION_REASON
    assert parsed.adjudicaciones[0].licitacion_id == parsed.licitacion.id_externo
    assert parsed.adjudicaciones[0].nif == "B-12345674"


def test_sin_organo_no_se_escribe_y_se_cuenta() -> None:
    entry, updated = _entry(nif="B12345674", organo=None)
    connector = PlacspWatchedCompanyAwardsConnector({"B12345674"})

    assert connector.parse(RawNotice(natural_id="notice", payload=(entry, updated))) is None
    assert connector.contadores_de_descarte() == {f"{SOURCE_ID}_sin_identificador_de_organo": 1}


def test_el_carril_bulk_escribe_la_misma_clave_que_el_vivo() -> None:
    """El prefijo es de la familia, no del carril: vivo y bulk, la misma fila."""
    entry, updated = _entry(nif="B12345674")
    vivo = PlacspWatchedCompanyAwardsConnector({"B12345674"}).parse(
        RawNotice(natural_id="n", payload=(entry, updated))
    )
    bulk = PlacspWatchedCompanyAwardsBulkConnector(2026, 7, {"B12345674"}).parse(
        RawNotice(natural_id="n", payload=(entry, updated))
    )
    assert vivo is not None and bulk is not None
    assert vivo.licitacion.id_externo == bulk.licitacion.id_externo
    assert bulk.licitacion.fuente == f"{SOURCE_ID}_bulk_202607"


def test_parse_discards_award_without_watched_nif() -> None:
    entry, updated = _entry(nif="B99999997")
    connector = PlacspWatchedCompanyAwardsConnector({"B12345674"})

    assert connector.parse(RawNotice(natural_id="notice", payload=(entry, updated))) is None


def test_empty_watchlist_does_not_download_atom_feed() -> None:
    connector = PlacspWatchedCompanyAwardsConnector([])

    with patch("scraper.atom_live.iter_live_entries") as fetch_atom:
        assert list(connector.fetch(None)) == []

    fetch_atom.assert_not_called()


def test_fetch_sends_the_cursor_etag() -> None:
    """Con el etag guardado, un 304 termina la pasada sin descargar la primera página."""
    connector = PlacspWatchedCompanyAwardsConnector({"B12345674"})
    cursor = {
        "last_seen_updated": "2026-11-01T00:00:00+01:00",
        "etag": '"w0"',
        "last_modified": "x",
    }

    with patch("scraper.atom_live.iter_live_entries", return_value=([], {})) as fetch_atom:
        assert list(connector.fetch(cursor)) == []

    fetch_atom.assert_called_once_with(
        last_seen_updated="2026-11-01T00:00:00+01:00",
        etag='"w0"',
        last_modified="x",
        presupuesto_s=PRESUPUESTO_ATOM_S,
    )


def test_runner_is_idempotent_and_uses_own_cursor(tmp_db: tuple[ModuleType, Path]) -> None:
    db_mod, _ = tmp_db
    entry, updated = _entry(nif="B12345674")
    meta = {
        "newest_updated": updated,
        "etag": '"watched"',
        "last_modified": None,
        "pages_fetched": 1,
        "entries_seen": 1,
        "stopped_reason": "exhausted",
    }

    with patch("scraper.atom_live.iter_live_entries", return_value=([(entry, updated)], meta)):
        first = run_connector(PlacspWatchedCompanyAwardsConnector({"B12345674"}))
    with patch("scraper.atom_live.iter_live_entries", return_value=([(entry, updated)], meta)):
        second = run_connector(PlacspWatchedCompanyAwardsConnector({"B12345674"}))

    assert first.nuevas == 1
    assert second.nuevas == 0
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == updated
    assert db_mod.get_cursor("placsp") is None


# ── Ponerse al día en varias pasadas ─────────────────────────────────────────

_NIF = "B12345674"  # pragma: allowlist secret
_SINDICACION = "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/"


def _pagina(*entradas: tuple[str, str], siguiente: str | None = None) -> FetchResult:
    """Página del feed con un par ``(expediente, updated)`` por entrada."""
    feed = etree.Element("{http://www.w3.org/2005/Atom}feed")
    if siguiente:
        etree.SubElement(feed, "{http://www.w3.org/2005/Atom}link", rel="next", href=siguiente)
    for contrato, updated in entradas:
        feed.append(_entry(nif=_NIF, contract_id=contrato, updated=updated)[0])
    return FetchResult(content=etree.tostring(feed), status_code=200, etag='"e1"')


def _guardadas(db_mod: ModuleType) -> dict[str, str]:
    """Expediente → ``fecha_actualizacion_fuente`` de lo que escribió el conector."""
    return _guardadas_en(db_mod, SOURCE_ID)


def _guardadas_en(db_mod: ModuleType, fuente: str) -> dict[str, str]:
    with db_mod.connect() as c:
        filas = c.execute(
            "SELECT id_externo, fecha_actualizacion_fuente FROM licitaciones WHERE fuente = %s",
            (fuente,),
        ).fetchall()
    return {str(f[0]).rsplit(":", 1)[-1]: str(f[1]) for f in filas}


def test_un_hueco_que_no_cabe_en_una_pasada_se_cierra_en_varias(
    tmp_db: tuple[ModuleType, Path], monkeypatch: MonkeyPatch
) -> None:
    """Del 2026-12-14 al 12-23 cada pasada releía lo más nuevo y el hueco no se cerraba nunca."""
    db_mod, _ = tmp_db
    p2, p3 = _SINDICACION + "feed_2.atom", _SINDICACION + "feed_3.atom"
    paginas = {
        atom_live.PLACE_LIVE_ATOM_URL: _pagina(("A", "2026-07-30T09:00:00Z"), siguiente=p2),
        # La versión vieja de A, en una página que se lee en la pasada siguiente.
        p2: _pagina(("A", "2026-07-20T09:00:00Z"), ("B", "2026-07-19T09:00:00Z"), siguiente=p3),
        p3: _pagina(("C", "2026-07-10T09:00:00Z"), ("D", "2026-07-01T09:00:00Z")),
    }
    pedidas: list[tuple[str, object]] = []

    def servir(url: str, **kw: object) -> FetchResult:
        pedidas.append((url, kw["etag"]))
        return paginas[url]

    monkeypatch.setattr(atom_live, "fetch_atom_page", servir)
    monkeypatch.setattr(atom_live.settings, "DAILY_MAX_PAGES", 1)
    monkeypatch.setattr(atom_live.time, "sleep", lambda _s: None)
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-07-05T00:00:00Z", etag='"e0"')

    for _ in range(2):
        run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))
        # El hueco sigue abierto: lo que falta por leer no se da por leído.
        assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-07-05T00:00:00Z"
    run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))

    assert pedidas == [(atom_live.PLACE_LIVE_ATOM_URL, '"e0"'), (p2, None), (p3, None)]
    assert _guardadas(db_mod) == {
        "A": "2026-07-30T09:00:00Z",
        "B": "2026-07-19T09:00:00Z",
        "C": "2026-07-10T09:00:00Z",
    }
    cursor = db_mod.get_cursor(SOURCE_ID)
    # Al más nuevo de la PRIMERA pasada, y sin el etag de una página de archivo.
    assert cursor["last_seen_updated"] == "2026-07-30T09:00:00Z"
    assert (cursor["last_entry_id"], cursor["etag"]) == (None, None)


def _cursor_con_hueco() -> dict[str, Any]:
    return {
        "last_seen_updated": "2026-07-05T00:00:00Z",
        "last_entry_id": json.dumps(
            {"siguiente": _SINDICACION + "feed_2.atom", "hasta": "2026-07-30T09:00:00Z"}
        ),
    }


def _error_http(codigo: int) -> requests.HTTPError:
    respuesta = requests.Response()
    respuesta.status_code = codigo
    return requests.HTTPError(f"{codigo}", response=respuesta)


def test_una_pagina_retirada_cierra_el_hueco_y_avisa_de_lo_perdido(
    tmp_db: tuple[ModuleType, Path], monkeypatch: MonkeyPatch
) -> None:
    """Volver a lo más nuevo recorrería la misma cadena y chocaría con la misma página siempre."""
    db_mod, _ = tmp_db
    p2, p3, p4 = (f"{_SINDICACION}feed_{n}.atom" for n in (2, 3, 4))
    paginas = {
        atom_live.PLACE_LIVE_ATOM_URL: _pagina(("A", "2026-07-30T09:00:00Z"), siguiente=p2),
        p2: _pagina(("B", "2026-07-20T09:00:00Z"), siguiente=p3),
        p3: _pagina(("C", "2026-07-10T09:00:00Z"), siguiente=p4),
    }

    def servir(url: str, **_kw: object) -> FetchResult:
        if url == p4:
            raise _error_http(404)
        return paginas[url]

    eventos: list[tuple[str, str]] = []
    monkeypatch.setattr(atom_live, "fetch_atom_page", servir)
    monkeypatch.setattr(atom_live.settings, "DAILY_MAX_PAGES", 2)
    monkeypatch.setattr(atom_live.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        "scraper.connectors.watched_company_awards.record_event",
        lambda tipo, *, detail: eventos.append((tipo, detail)),
    )
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-07-05T00:00:00Z")

    for _ in range(2):
        run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))
    # La página 3 se leyó en la misma pasada que chocó con la 4, y no se pierde.
    assert set(_guardadas(db_mod)) == {"A", "B", "C"}
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-07-05T00:00:00Z"
    assert eventos == []

    run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))

    cursor = db_mod.get_cursor(SOURCE_ID)
    assert (cursor["last_seen_updated"], cursor["last_entry_id"]) == ("2026-07-30T09:00:00Z", None)
    [(tipo, detalle)] = eventos
    assert tipo == "watched_company_awards_hueco_perdido"
    assert "2026-07-05T00:00:00Z" in detalle and p4 in detalle


def test_un_fallo_del_servidor_no_descarta_la_pagina_pendiente() -> None:
    connector = PlacspWatchedCompanyAwardsConnector({_NIF})

    with (
        patch("scraper.atom_live.iter_live_entries", side_effect=_error_http(503)) as leer,
        pytest.raises(requests.HTTPError),
    ):
        list(connector.fetch(_cursor_con_hueco()))

    leer.assert_called_once()


# ── La pasada de PLACSP, compartida ──────────────────────────────────────────


def _pasada(
    *entradas: tuple[str, str], desde: str | None, parada: str = "cursor_reached"
) -> PasadaAtom:
    return PasadaAtom(
        entradas=[_entry(nif=_NIF, contract_id=c, updated=u) for c, u in entradas],
        meta={
            "newest_updated": entradas[0][1] if entradas else None,
            "etag": '"placsp"',
            "last_modified": None,
            "stopped_reason": parada,
        },
        desde=desde,
    )


@pytest.fixture
def vigilada(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(
        "db.repositories.watched_companies.WatchedCompanyRepository.list_canonical_nifs",
        lambda self: {_NIF},
    )


@pytest.fixture
def sin_feed() -> Iterator[None]:
    with patch("scraper.atom_live.iter_live_entries") as leer:
        yield
    leer.assert_not_called()


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_la_pasada_compartida_escribe_y_avanza_sin_descargar(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-12-23T20:00:00+01:00")

    compartir_pasada(_pasada(("A", "2026-12-24T09:00:00+01:00"), desde="2026-12-23T20:00:00+01:00"))

    assert _guardadas(db_mod) == {"A": "2026-12-24T09:00:00+01:00"}
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-24T09:00:00+01:00"
    assert list_unresolved() == []


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_una_pasada_que_no_llego_a_su_cursor_escribe_pero_no_avanza(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    """PLACSP la relee entera en la siguiente; este carril, con ella."""
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-12-20T00:00:00+01:00")

    compartir_pasada(
        _pasada(
            ("A", "2026-12-24T09:00:00+01:00"),
            desde="2026-12-23T20:00:00+01:00",
            parada="time_budget",
        )
    )

    assert set(_guardadas(db_mod)) == {"A"}
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-20T00:00:00+01:00"
    assert list_unresolved() == []


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_lo_que_la_pasada_no_cubre_se_encola_por_meses(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    """El cursor de producción del 2026-12-24: hueco a medias del 14 al 21, y nada desde entonces."""
    db_mod, _ = tmp_db
    db_mod.set_cursor(
        SOURCE_ID,
        last_seen_updated="2026-11-29T20:09:30.324+01:00",
        last_entry_id=json.dumps(
            {"siguiente": _SINDICACION + "f_3.atom", "hasta": "2026-12-21T20:08:07.940+01:00"}
        ),
    )
    pasada = _pasada(("A", "2026-12-24T09:00:00+01:00"), desde="2026-12-23T20:00:00+01:00")

    compartir_pasada(pasada)
    compartir_pasada(pasada)

    assert sorted(f["fuente"] for f in list_unresolved()) == [
        f"{SOURCE_ID}_bulk_202611",
        f"{SOURCE_ID}_bulk_202612",
    ]
    cursor = db_mod.get_cursor(SOURCE_ID)
    assert (cursor["last_seen_updated"], cursor["last_entry_id"]) == (
        "2026-12-24T09:00:00+01:00",
        None,
    )


@pytest.mark.usefixtures("sin_feed")
def test_sin_empresas_el_cursor_avanza_y_no_se_encola_nada(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    """Parado, la primera empresa vigilada encolaría todos los meses en que no hubo ninguna."""
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-05-01T00:00:00+02:00")

    compartir_pasada(_pasada(("A", "2026-12-24T09:00:00+01:00"), desde="2026-12-23T20:00:00+01:00"))

    assert _guardadas(db_mod) == {}
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-24T09:00:00+01:00"
    assert list_unresolved() == []


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_el_cursor_no_retrocede_si_ya_iba_por_delante(tmp_db: tuple[ModuleType, Path]) -> None:
    """Su propia lectura pudo llegar más lejos; un 304 de PLACSP devuelve el cursor de PLACSP."""
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-12-24T10:00:00+01:00")

    compartir_pasada(_pasada(desde="2026-12-24T09:00:00+01:00", parada="not_modified"))

    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-24T10:00:00+01:00"


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_sin_cursor_de_placsp_no_salta_lo_pendiente(tmp_db: tuple[ModuleType, Path]) -> None:
    """Primera pasada de PLACSP: una sola página, y no se sabe qué queda por debajo."""
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-12-20T00:00:00+01:00")

    compartir_pasada(_pasada(("A", "2026-12-24T09:00:00+01:00"), desde=None, parada="bootstrap"))

    assert set(_guardadas(db_mod)) == {"A"}
    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-20T00:00:00+01:00"


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_si_el_tramo_no_se_pudo_encolar_el_cursor_no_salta(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    db_mod, _ = tmp_db
    db_mod.set_cursor(SOURCE_ID, last_seen_updated="2026-12-14T20:00:00+01:00")

    with patch("db.dlq.record_failure", return_value=False):
        compartir_pasada(
            _pasada(("A", "2026-12-24T09:00:00+01:00"), desde="2026-12-23T20:00:00+01:00")
        )

    assert db_mod.get_cursor(SOURCE_ID)["last_seen_updated"] == "2026-12-14T20:00:00+01:00"


@pytest.fixture
def zip_del_mes(monkeypatch: MonkeyPatch) -> dict[str, FetchResult]:
    """El ZIP de cada mes ``AAAAMM``; uno que falta es un mes sin publicar."""
    publicados: dict[str, FetchResult] = {}
    monkeypatch.setattr(
        "scraper.bulk_downloader.download_month",
        lambda y, m, force=False: Path(f"{y}{m:02d}") if f"{y}{m:02d}" in publicados else None,
    )
    monkeypatch.setattr(
        "scraper.bulk_downloader.iter_xml_files",
        lambda ruta: [("f.atom", publicados[ruta.name].content)],
    )
    return publicados


@pytest.mark.usefixtures("vigilada")
def test_la_carga_mensual_no_pisa_una_version_mas_nueva(
    tmp_db: tuple[ModuleType, Path], zip_del_mes: dict[str, FetchResult]
) -> None:
    """El ZIP llega hasta ayer; lo que el feed trajo después ya está escrito."""
    db_mod, _ = tmp_db
    compartir_pasada(
        _pasada(
            ("A", "2026-12-24T09:00:00+01:00"),
            ("B", "2026-12-10T09:00:00+01:00"),
            desde="2026-12-01T00:00:00+01:00",
        )
    )
    zip_del_mes["202612"] = _pagina(
        ("A", "2026-12-20T09:00:00+01:00"), ("B", "2026-12-15T09:00:00+01:00")
    )

    run_connector(PlacspWatchedCompanyAwardsBulkConnector(2026, 12, {_NIF}))

    assert _guardadas_en(db_mod, SOURCE_ID) == {"A": "2026-12-24T09:00:00+01:00"}
    assert _guardadas_en(db_mod, f"{SOURCE_ID}_bulk_202612") == {"B": "2026-12-15T09:00:00+01:00"}


@pytest.mark.usefixtures("vigilada", "tmp_db")
@pytest.mark.parametrize(
    ("mes", "ultima", "recuperado"),
    [
        ("202612", "2026-12-24T18:00:00+01:00", True),
        ("202612", "2026-12-23T18:00:00+01:00", False),
        ("202611", "2026-11-30T18:00:00+01:00", True),
        ("202611", None, False),
    ],
    ids=["lo_cubre", "zip_de_antes_del_fin", "mes_anterior", "sin_publicar"],
)
def test_un_tramo_encolado_solo_se_cierra_si_el_zip_lo_cubre(
    zip_del_mes: dict[str, FetchResult], mes: str, ultima: str | None, recuperado: bool
) -> None:
    """El cursor ya saltó ese tramo: darlo por resuelto sin leerlo lo pierde."""
    from scheduler.dlq_retry import dispatch_retry

    if ultima:
        zip_del_mes[mes] = _pagina(("A", ultima))

    resultado = dispatch_retry(
        f"{SOURCE_ID}_bulk_{mes}", f"{AMBITO_HUECO}2026-12-24T09:00:00+01:00", "r"
    )

    assert resultado is recuperado


@pytest.mark.usefixtures("vigilada", "tmp_db")
def test_compartir_nunca_lanza() -> None:
    """La ingesta de PLACSP ya terminó: este carril no puede tumbarla."""
    with patch("scraper.connectors.base.run_connector", side_effect=RuntimeError("x")):
        compartir_pasada(_pasada(desde=None))


@pytest.mark.usefixtures("vigilada")
@pytest.mark.parametrize(
    ("propio", "lee"),
    [
        ({"last_seen_updated": "2026-12-24T09:00:00+01:00"}, False),
        ({"last_seen_updated": "2026-12-23T09:00:00+01:00"}, True),
        (None, True),
    ],
    ids=["al_dia", "por_detras", "sin_cursor"],
)
def test_el_paso_propio_solo_lee_el_feed_si_va_por_detras(
    tmp_db: tuple[ModuleType, Path], propio: dict[str, str] | None, lee: bool
) -> None:
    db_mod, _ = tmp_db
    db_mod.set_cursor("placsp", last_seen_updated="2026-12-24T09:00:00+01:00")
    if propio:
        db_mod.set_cursor(SOURCE_ID, **propio)

    with patch("scraper.atom_live.iter_live_entries", return_value=([], {})) as leer:
        ejecutar()

    assert leer.called is lee


def test_repository_lists_unique_nonempty_canonical_nifs(tmp_db: tuple[ModuleType, Path]) -> None:
    db_mod, _ = tmp_db
    from db.repositories.watched_companies import WatchedCompanyRepository

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO empresas (nif_canonico, nombre_canonico) VALUES (%s, %s)",
            ("B12345674", "Uno"),  # pragma: allowlist secret
        )
        c.execute(
            "INSERT INTO empresas (nif_canonico, nombre_canonico) VALUES (%s, %s)",
            (None, "Sin NIF"),
        )
        first_id = c.execute(
            "SELECT empresa_id FROM empresas WHERE nombre_canonico = 'Uno'"
        ).fetchone()[0]
        empty_id = c.execute(
            "SELECT empresa_id FROM empresas WHERE nombre_canonico = 'Sin NIF'"
        ).fetchone()[0]
        c.execute(
            "INSERT INTO watchlist_empresas (user_key, empresa_id) VALUES (%s, %s)",
            ("u1", first_id),
        )
        c.execute(
            "INSERT INTO watchlist_empresas (user_key, empresa_id) VALUES (%s, %s)",
            ("u2", first_id),
        )
        c.execute(
            "INSERT INTO watchlist_empresas (user_key, empresa_id) VALUES (%s, %s)",
            ("u3", empty_id),
        )

    assert WatchedCompanyRepository().list_canonical_nifs() == {
        "B12345674"  # pragma: allowlist secret
    }


def test_cli_exits_successfully_without_watched_nifs(monkeypatch: MonkeyPatch) -> None:
    from scraper.connectors import watched_company_awards

    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        "db.repositories.watched_companies.WatchedCompanyRepository.list_canonical_nifs",
        lambda self: set(),
    )
    with patch("scraper.connectors.base.run_connector") as runner:
        assert watched_company_awards.main([]) == 0
    runner.assert_not_called()


def test_bulk_connector_is_parameterized_and_has_no_cursor() -> None:
    connector = PlacspWatchedCompanyAwardsBulkConnector(2026, 7, {"B12345674"})

    assert connector.source_id == f"{SOURCE_ID}_bulk_202607"
    assert connector.new_cursor() is None


def test_watched_nif_con_control_incorrecto_se_descarta_y_avisa() -> None:
    """Vigilar un CIF con la letra mal no casaría nunca: fuera, y dicho."""
    connector = PlacspWatchedCompanyAwardsConnector({"B12345678", "B12345674"})
    assert connector._watched_nifs == {"B12345674"}


def test_watched_identificador_extranjero_se_conserva() -> None:
    connector = PlacspWatchedCompanyAwardsConnector({"DE123456789"})
    assert connector._watched_nifs == {"DE123456789"}  # pragma: allowlist secret
