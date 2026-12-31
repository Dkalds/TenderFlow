"""Contratos del carril PLACSP de adjudicaciones por empresa vigilada."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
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
from scraper.connectors import watched_company_awards
from scraper.connectors.base import ParsedTender, RawNotice, run_connector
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
from tests.escenarios import sembrar_licitacion

_ORGANO = "10000000000042"
_NIF = "B12345674"  # pragma: allowlist secret


def _entry(
    *,
    nif: str = _NIF,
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
    entry = etree.fromstring(f"""\
<entry xmlns="http://www.w3.org/2005/Atom"
       xmlns:cbc="urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2"
       xmlns:cac="urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2"
       xmlns:cacext="urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2">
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
</entry>""")
    return entry, updated


def _parsear(
    connector: PlacspWatchedCompanyAwardsConnector, **campos: str | None
) -> ParsedTender | None:
    entrada = _entry(**campos)  # type: ignore[arg-type]  # `None` solo lo recibe `organo`
    return connector.parse(RawNotice(natural_id="notice", payload=entrada))


def test_parse_unfiltered_persists_non_technology_award_for_watched_nif() -> None:
    """El prefijo es de la familia, no del carril: vivo y bulk escriben la misma fila."""
    vivo = _parsear(PlacspWatchedCompanyAwardsConnector({_NIF}), nif="B-12345674")
    bulk = _parsear(PlacspWatchedCompanyAwardsBulkConnector(2026, 7, {_NIF}))

    assert vivo is not None and bulk is not None
    # Acotada por el órgano, como la del feed principal (RFC de identidad PLACSP).
    assert vivo.licitacion.id_externo == f"{SOURCE_ID}:{_ORGANO}:WATCH-001"
    assert vivo.licitacion.organo_ref_fuente == _ORGANO
    assert vivo.licitacion.fuente == SOURCE_ID
    assert vivo.licitacion.tecnologia is None
    assert vivo.licitacion.analysis_universe == ANALYSIS_UNIVERSE
    assert vivo.licitacion.inclusion_reason == INCLUSION_REASON
    assert vivo.adjudicaciones[0].licitacion_id == vivo.licitacion.id_externo
    assert vivo.adjudicaciones[0].nif == "B-12345674"
    assert bulk.licitacion.id_externo == vivo.licitacion.id_externo
    assert bulk.licitacion.fuente == f"{SOURCE_ID}_bulk_202607"


@pytest.mark.parametrize(
    ("campos", "descartes"),
    [
        ({"organo": None}, {f"{SOURCE_ID}_sin_identificador_de_organo": 1}),
        ({"nif": "B99999997"}, {f"{SOURCE_ID}_sin_identificador_de_organo": 0}),
    ],
    ids=["sin_organo", "nif_no_vigilado"],
)
def test_lo_que_no_se_escribe(campos: dict[str, str | None], descartes: dict[str, int]) -> None:
    connector = PlacspWatchedCompanyAwardsConnector({_NIF})

    assert _parsear(connector, **campos) is None
    assert connector.contadores_de_descarte() == descartes


def test_empty_watchlist_does_not_download_atom_feed() -> None:
    connector = PlacspWatchedCompanyAwardsConnector([])

    with patch("scraper.atom_live.iter_live_entries") as fetch_atom:
        assert list(connector.fetch(None)) == []

    fetch_atom.assert_not_called()


def test_fetch_sends_the_cursor_etag() -> None:
    """Con el etag guardado, un 304 termina la pasada sin descargar la primera página."""
    connector = PlacspWatchedCompanyAwardsConnector({_NIF})
    cursor = {
        "last_seen_updated": "2026-11-01T00:00:00+01:00",
        "etag": '"w0"',
        "last_modified": "x",
    }

    with patch("scraper.atom_live.iter_live_entries", return_value=([], {})) as fetch_atom:
        assert list(connector.fetch(cursor)) == []

    fetch_atom.assert_called_once_with(**cursor, presupuesto_s=PRESUPUESTO_ATOM_S)


def test_runner_is_idempotent_and_uses_own_cursor(db: ModuleType) -> None:
    entry, updated = _entry()
    meta = {
        "newest_updated": updated,
        "etag": '"watched"',
        "last_modified": None,
        "pages_fetched": 1,
        "entries_seen": 1,
        "stopped_reason": "exhausted",
    }

    with patch("scraper.atom_live.iter_live_entries", return_value=([(entry, updated)], meta)):
        nuevas = [
            run_connector(PlacspWatchedCompanyAwardsConnector({_NIF})).nuevas for _ in range(2)
        ]

    assert nuevas == [1, 0]
    assert db.get_cursor(SOURCE_ID)["last_seen_updated"] == updated
    assert db.get_cursor("placsp") is None


# ── Ponerse al día en varias pasadas ─────────────────────────────────────────

_SINDICACION = "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/"


def _pagina(*entradas: tuple[str, str], siguiente: str | None = None) -> FetchResult:
    """Página del feed con un par ``(expediente, updated)`` por entrada."""
    feed = etree.Element("{http://www.w3.org/2005/Atom}feed")
    if siguiente:
        etree.SubElement(feed, "{http://www.w3.org/2005/Atom}link", rel="next", href=siguiente)
    for contrato, updated in entradas:
        feed.append(_entry(contract_id=contrato, updated=updated)[0])
    return FetchResult(content=etree.tostring(feed), status_code=200, etag='"e1"')


def _guardadas(db: ModuleType, fuente: str = SOURCE_ID) -> dict[str, str]:
    """Expediente → ``fecha_actualizacion_fuente`` de lo que escribió el conector."""
    with db.connect() as c:
        filas = c.execute(
            "SELECT id_externo, fecha_actualizacion_fuente FROM licitaciones WHERE fuente = %s",
            (fuente,),
        ).fetchall()
    return {str(f[0]).rsplit(":", 1)[-1]: str(f[1]) for f in filas}


def _cursor(db: ModuleType) -> tuple[str, str | None]:
    cursor = db.get_cursor(SOURCE_ID)
    return cursor["last_seen_updated"], cursor["last_entry_id"]


def _paginas_por_pasada(monkeypatch: MonkeyPatch, cuantas: int) -> None:
    monkeypatch.setattr(atom_live.settings, "DAILY_MAX_PAGES", cuantas)
    monkeypatch.setattr(atom_live.time, "sleep", lambda _s: None)


def test_un_hueco_que_no_cabe_en_una_pasada_se_cierra_en_varias(
    db: ModuleType, monkeypatch: MonkeyPatch
) -> None:
    """Del 2026-12-14 al 12-23 cada pasada releía lo más nuevo y el hueco no se cerraba nunca."""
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
    _paginas_por_pasada(monkeypatch, 1)
    db.set_cursor(SOURCE_ID, last_seen_updated="2026-07-05T00:00:00Z", etag='"e0"')

    for _ in range(2):
        run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))
        # El hueco sigue abierto: lo que falta por leer no se da por leído.
        assert _cursor(db)[0] == "2026-07-05T00:00:00Z"
    run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))

    assert pedidas == [(atom_live.PLACE_LIVE_ATOM_URL, '"e0"'), (p2, None), (p3, None)]
    assert _guardadas(db) == {
        "A": "2026-07-30T09:00:00Z",
        "B": "2026-07-19T09:00:00Z",
        "C": "2026-07-10T09:00:00Z",
    }
    # Al más nuevo de la PRIMERA pasada, y sin el etag de una página de archivo.
    assert _cursor(db) == ("2026-07-30T09:00:00Z", None)
    assert db.get_cursor(SOURCE_ID)["etag"] is None


def _error_http(codigo: int) -> requests.HTTPError:
    respuesta = requests.Response()
    respuesta.status_code = codigo
    return requests.HTTPError(f"{codigo}", response=respuesta)


def test_una_pagina_retirada_cierra_el_hueco_y_avisa_de_lo_perdido(
    db: ModuleType, monkeypatch: MonkeyPatch
) -> None:
    """Volver a lo más nuevo recorrería la misma cadena y chocaría con la misma página siempre."""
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
    monkeypatch.setattr(
        watched_company_awards,
        "record_event",
        lambda tipo, *, detail: eventos.append((tipo, detail)),
    )
    _paginas_por_pasada(monkeypatch, 2)
    db.set_cursor(SOURCE_ID, last_seen_updated="2026-07-05T00:00:00Z")

    for _ in range(2):
        run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))
    # La página 3 se leyó en la misma pasada que chocó con la 4, y no se pierde.
    assert set(_guardadas(db)) == {"A", "B", "C"}
    assert _cursor(db)[0] == "2026-07-05T00:00:00Z"
    assert eventos == []

    run_connector(PlacspWatchedCompanyAwardsConnector({_NIF}))

    assert _cursor(db) == ("2026-07-30T09:00:00Z", None)
    [(tipo, detalle)] = eventos
    assert tipo == "watched_company_awards_hueco_perdido"
    assert "2026-07-05T00:00:00Z" in detalle and p4 in detalle


def test_un_fallo_del_servidor_no_descarta_la_pagina_pendiente() -> None:
    hueco = {"siguiente": _SINDICACION + "feed_2.atom", "hasta": "2026-07-30T09:00:00Z"}
    cursor = {"last_seen_updated": "2026-07-05T00:00:00Z", "last_entry_id": json.dumps(hueco)}

    with (
        patch("scraper.atom_live.iter_live_entries", side_effect=_error_http(503)) as leer,
        pytest.raises(requests.HTTPError),
    ):
        list(PlacspWatchedCompanyAwardsConnector({_NIF}).fetch(cursor))

    leer.assert_called_once()


# ── La pasada de PLACSP, compartida ──────────────────────────────────────────


def _pasada(
    *entradas: tuple[str, str], desde: str | None, parada: str = "cursor_reached"
) -> PasadaAtom:
    return PasadaAtom(
        entradas=[_entry(contract_id=c, updated=u) for c, u in entradas],
        meta={
            "newest_updated": entradas[0][1] if entradas else None,
            "etag": '"placsp"',
            "last_modified": None,
            "stopped_reason": parada,
        },
        desde=desde,
    )


_A = ("A", "2026-12-24T09:00:00+01:00")
_DESDE = "2026-12-23T20:00:00+01:00"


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
@pytest.mark.parametrize(
    ("propio", "pasada", "guardadas", "despues"),
    [
        (_DESDE, _pasada(_A, desde=_DESDE), dict([_A]), _A[1]),
        # PLACSP la relee entera en la siguiente; este carril, con ella.
        (
            "2026-12-20T00:00:00+01:00",
            _pasada(_A, desde=_DESDE, parada="time_budget"),
            dict([_A]),
            "2026-12-20T00:00:00+01:00",
        ),
        # Primera pasada de PLACSP: una sola página, y no se sabe qué queda por debajo.
        (
            "2026-12-20T00:00:00+01:00",
            _pasada(_A, desde=None, parada="bootstrap"),
            dict([_A]),
            "2026-12-20T00:00:00+01:00",
        ),
        # Su propia lectura pudo llegar más lejos; un 304 devuelve el cursor de PLACSP.
        (
            "2026-12-24T10:00:00+01:00",
            _pasada(desde=_A[1], parada="not_modified"),
            {},
            "2026-12-24T10:00:00+01:00",
        ),
    ],
    ids=["avanza", "no_llego_a_su_cursor", "sin_cursor_de_placsp", "no_retrocede"],
)
def test_la_pasada_compartida_escribe_sin_descargar_y_avanza_si_puede(
    db: ModuleType, propio: str, pasada: PasadaAtom, guardadas: dict[str, str], despues: str
) -> None:
    db.set_cursor(SOURCE_ID, last_seen_updated=propio)

    compartir_pasada(pasada)

    assert _guardadas(db) == guardadas
    assert _cursor(db)[0] == despues
    assert list_unresolved() == []


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_lo_que_la_pasada_no_cubre_se_encola_por_meses(db: ModuleType) -> None:
    """El cursor de producción del 2026-12-24: hueco a medias del 14 al 21, y nada desde entonces."""
    hueco = {"siguiente": _SINDICACION + "f_3.atom", "hasta": "2026-12-21T20:08:07.940+01:00"}
    db.set_cursor(
        SOURCE_ID,
        last_seen_updated="2026-11-29T20:09:30.324+01:00",
        last_entry_id=json.dumps(hueco),
    )

    for _ in range(2):
        compartir_pasada(_pasada(_A, desde=_DESDE))

    assert sorted(f["fuente"] for f in list_unresolved()) == [
        f"{SOURCE_ID}_bulk_202611",
        f"{SOURCE_ID}_bulk_202612",
    ]
    assert _cursor(db) == (_A[1], None)


@pytest.mark.usefixtures("sin_feed")
def test_sin_empresas_el_cursor_avanza_y_no_se_encola_nada(db: ModuleType) -> None:
    """Parado, la primera empresa vigilada encolaría todos los meses en que no hubo ninguna."""
    db.set_cursor(SOURCE_ID, last_seen_updated="2026-05-01T00:00:00+02:00")

    compartir_pasada(_pasada(_A, desde=_DESDE))

    assert _guardadas(db) == {}
    assert _cursor(db)[0] == _A[1]
    assert list_unresolved() == []


@pytest.mark.usefixtures("vigilada", "sin_feed")
def test_si_el_tramo_no_se_pudo_encolar_el_cursor_no_salta(db: ModuleType) -> None:
    db.set_cursor(SOURCE_ID, last_seen_updated="2026-12-14T20:00:00+01:00")

    with patch("db.dlq.record_failure", return_value=False):
        compartir_pasada(_pasada(_A, desde=_DESDE))

    assert _cursor(db)[0] == "2026-12-14T20:00:00+01:00"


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
    db: ModuleType, zip_del_mes: dict[str, FetchResult]
) -> None:
    """El ZIP llega hasta ayer; lo que el feed trajo después ya está escrito."""
    compartir_pasada(
        _pasada(_A, ("B", "2026-12-10T09:00:00+01:00"), desde="2026-12-01T00:00:00+01:00")
    )
    zip_del_mes["202612"] = _pagina(
        ("A", "2026-12-20T09:00:00+01:00"), ("B", "2026-12-15T09:00:00+01:00")
    )

    connector = PlacspWatchedCompanyAwardsBulkConnector(2026, 12, {_NIF})
    run_connector(connector)

    assert connector.new_cursor() is None
    assert _guardadas(db) == dict([_A])
    assert _guardadas(db, f"{SOURCE_ID}_bulk_202612") == {"B": "2026-12-15T09:00:00+01:00"}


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

    assert dispatch_retry(f"{SOURCE_ID}_bulk_{mes}", f"{AMBITO_HUECO}{_A[1]}") is recuperado


@pytest.mark.usefixtures("vigilada", "tmp_db")
def test_compartir_nunca_lanza() -> None:
    """La ingesta de PLACSP ya terminó: este carril no puede tumbarla."""
    with patch("scraper.connectors.base.run_connector", side_effect=RuntimeError("x")):
        compartir_pasada(_pasada(desde=None))


@pytest.mark.usefixtures("vigilada")
@pytest.mark.parametrize(
    ("propio", "lee"),
    [("2026-12-24T09:00:00+01:00", False), ("2026-12-23T09:00:00+01:00", True), (None, True)],
    ids=["al_dia", "por_detras", "sin_cursor"],
)
def test_el_paso_propio_solo_lee_el_feed_si_va_por_detras(
    db: ModuleType, propio: str | None, lee: bool
) -> None:
    db.set_cursor("placsp", last_seen_updated="2026-12-24T09:00:00+01:00")
    if propio:
        db.set_cursor(SOURCE_ID, last_seen_updated=propio)

    with patch("scraper.atom_live.iter_live_entries", return_value=([], {})) as leer:
        ejecutar()

    assert leer.called is lee


@pytest.mark.usefixtures("vigilada")
def test_un_cursor_propio_posterior_a_ahora_no_para_el_carril(db: ModuleType) -> None:
    """Ni cuenta como al día ni impide que la pasada compartida lo mueva."""
    ahora = datetime.now(UTC).isoformat()
    db.set_cursor("placsp", last_seen_updated=ahora)
    db.set_cursor(SOURCE_ID, last_seen_updated="2099-12-31T10:00:00+01:00")

    with patch("scraper.atom_live.iter_live_entries", return_value=([], {})) as leer:
        ejecutar()
    assert leer.call_args.kwargs["last_seen_updated"] < ahora

    db.set_cursor(SOURCE_ID, last_seen_updated="2099-12-31T10:00:00+01:00")
    compartir_pasada(_pasada(("A", ahora), desde=_DESDE))
    assert _cursor(db)[0] == ahora


@pytest.mark.usefixtures("vigilada", "sin_feed")
@pytest.mark.parametrize(("dias_placsp", "encola"), [(0, False), (40, True)])
def test_con_un_cursor_futuro_el_punto_de_partida_es_lo_ultimo_leido_del_feed(
    db: ModuleType, dias_placsp: int, encola: bool
) -> None:
    """Lo último adjudicado a una empresa vigilada puede ser de hace meses."""

    def hace(dias: int) -> str:
        return (datetime.now(UTC) - timedelta(days=dias)).isoformat()

    sembrar_licitacion("V", "A", fuente=SOURCE_ID, fecha_actualizacion_fuente=hace(240))
    sembrar_licitacion("P", "A", fecha_actualizacion_fuente=hace(dias_placsp))
    db.set_cursor(SOURCE_ID, last_seen_updated="2099-12-31T10:00:00+01:00")

    compartir_pasada(_pasada(("A", hace(0)), desde=hace(5)))

    # Del tramo que nadie leyó, solo sus meses: nunca los ocho de la adjudicación.
    assert (0 < len(list_unresolved()) <= 3) is encola


def test_repository_lists_unique_nonempty_canonical_nifs(db: ModuleType) -> None:
    from db.repositories.watched_companies import WatchedCompanyRepository

    with db.connect() as c:
        con_nif, sin_nif = (
            c.execute(
                "INSERT INTO empresas (nif_canonico, nombre_canonico) VALUES (%s, %s) "
                "RETURNING empresa_id",
                fila,
            ).fetchone()[0]
            for fila in ((_NIF, "Uno"), (None, "Sin NIF"))
        )
        c.execute(
            "INSERT INTO watchlist_empresas (user_key, empresa_id) "
            "VALUES ('u1', %s), ('u2', %s), ('u3', %s)",
            (con_nif, con_nif, sin_nif),
        )

    assert WatchedCompanyRepository().list_canonical_nifs() == {_NIF}


def test_cli_exits_successfully_without_watched_nifs(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        "db.repositories.watched_companies.WatchedCompanyRepository.list_canonical_nifs",
        lambda self: set(),
    )
    with patch("scraper.connectors.base.run_connector") as runner:
        assert watched_company_awards.main([]) == 0
    runner.assert_not_called()


@pytest.mark.parametrize(
    ("nifs", "vigilados"),
    [
        # Vigilar un CIF con la letra de control mal no casaría nunca: fuera, y dicho.
        ({"B12345678", _NIF}, {_NIF}),  # pragma: allowlist secret
        ({"DE123456789"}, {"DE123456789"}),  # pragma: allowlist secret
    ],
    ids=["control_incorrecto", "extranjero"],
)
def test_que_nifs_se_vigilan(nifs: set[str], vigilados: set[str]) -> None:
    assert PlacspWatchedCompanyAwardsConnector(nifs)._watched_nifs == vigilados
