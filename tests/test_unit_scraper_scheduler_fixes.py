"""Correcciones del scraper y del scheduler, sin BD ni red."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from lxml import etree

from scheduler import dlq_retry, pipeline_cierre
from scheduler.jobs import event_dispatch
from scraper import atom_live, codice_parser
from scraper.codice_parser import parse_entry, parse_entry_unfiltered
from scraper.connectors import regional_rss
from scraper.connectors.base import RawNotice
from scraper.connectors.placsp import EsperadasPorTed, PlacspBulkConnector
from scraper.connectors.placsp_agregadas import PlacspAgregadasHistorico
from scraper.reproceso_ted import BulkEsperadasPorTed
from scraper.resilience import leer_cuerpo_acotado
from shared.events import CATALOGO
from tests.codice_comun import LOS_DOS_PARSERS, entry_real, entry_xml
from tests.conectores_comun import SINDICACIONES
from tests.documentos_comun import zip_de

pytestmark = pytest.mark.usefixtures("diccionario_semilla")


class _Respuesta:
    """``requests.Response`` en streaming que cuenta los trozos de 60 bytes leídos."""

    status_code = 200
    raise_for_status = staticmethod(lambda: None)

    def __init__(self, **headers: str) -> None:
        self.headers = headers
        self.leidos = 0
        self.cerrada = False

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        for _ in range(4):
            self.leidos += 1
            yield b"a" * 60

    def close(self) -> None:
        self.cerrada = True


def _leer_atom(monkeypatch: pytest.MonkeyPatch, get: MagicMock) -> None:
    monkeypatch.setattr(atom_live.settings, "MAX_XML_SIZE_BYTES", 100)
    monkeypatch.setattr(atom_live.requests, "get", get)
    atom_live.fetch_atom_page("https://contrataciondelsectorpublico.gob.es/feed.atom")


def _leer_rss(monkeypatch: pytest.MonkeyPatch, get: MagicMock) -> None:
    class _Conector(regional_rss.RegionalRssConnector):
        source_id = "test_rss"
        feed_url = "https://contratacion.example.es/rss.xml"
        ccaa = "Galicia"
        analysis_universe = "technology_observed"

    monkeypatch.setattr(regional_rss, "_MAX_FEED_BYTES", 100)
    list(_Conector(session=SimpleNamespace(get=get)).fetch(None))


@pytest.mark.parametrize("leer", [_leer_atom, _leer_rss])
def test_un_feed_enorme_se_corta_en_streaming_sin_consumir_el_resto(
    monkeypatch: pytest.MonkeyPatch, leer: Callable[..., None]
) -> None:
    resp = _Respuesta()
    get = MagicMock(return_value=resp)

    with pytest.raises(ValueError, match="límite seguro"):
        leer(monkeypatch, get)

    assert get.call_args.kwargs["stream"] is True
    assert (resp.leidos, resp.cerrada) == (2, True)


def test_un_content_length_excesivo_se_rechaza_sin_leer_el_cuerpo() -> None:
    resp = _Respuesta(**{"Content-Length": "500"})

    with pytest.raises(ValueError, match="Content-Length"):
        leer_cuerpo_acotado(resp, max_bytes=100, descripcion="Respuesta de prueba")

    assert (resp.leidos, resp.cerrada) == (0, True)


def test_un_digest_que_no_se_encola_hace_fallar_el_canal(monkeypatch: pytest.MonkeyPatch) -> None:
    """La puerta no lanza: devuelve ``False``, y sin esto el correo se daría por entregado."""
    monkeypatch.setattr(
        "db.users.get_user_by_id", lambda uid: {"id": uid, "email": "ana@example.com"}
    )
    monkeypatch.setattr(
        "db.repositories.organizations.OrganizationRepository.membresias_activas",
        lambda _self, _orgs: {(3, 7)},
    )
    monkeypatch.setattr("services.notifications.modo_email_de", lambda _tipo, **_kw: "daily")
    monkeypatch.setattr("services.watchlist.store_pending_digest", lambda *_a, **_kw: False)
    evento = {
        "id": 42,
        "event_type": "pursuit.assigned",
        "organization_id": 3,
        "payload": {"pursuit_id": 10, "licitacion_id": "LIC-42", "responsible_user_id": 7},
    }

    with pytest.raises(RuntimeError, match="digest_delivery_failed"):
        event_dispatch._canal_digest(evento, CATALOGO["pursuit.assigned"])


def test_un_paso_bloqueante_sin_consumir_de_la_cola_degrada_el_cierre(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # La cola entrega el primer paso y se corta antes de `kpi_precompute`.
    primero = SimpleNamespace(
        id=1, payload={"paso": "ml_scoring"}, intentos=1, locked_at=datetime.now(UTC)
    )
    for nombre, doble in {
        "enqueue": MagicMock(side_effect=[1, 2]),
        "claim": MagicMock(side_effect=[primero, None]),
        "ejecutar": MagicMock(return_value={"paso": "ml_scoring", "estado": "ok"}),
        "ack": MagicMock(),
        "latido": lambda *_a: nullcontext(),
    }.items():
        monkeypatch.setattr(f"services.jobs.{nombre}", doble)
    monkeypatch.setattr(pipeline_cierre, "CANONICAL_STEPS", ["ml_scoring", "kpi_precompute"])
    monkeypatch.setattr(pipeline_cierre, "_cerrar_avisos_de_pasos_recuperados", lambda _r: None)

    resumen = pipeline_cierre.run_post_ingestion_only(via_cola=True)

    assert resumen["status"] == "degraded"
    assert resumen["steps"] == {"ml_scoring": "ok", "kpi_precompute": "error"}


def test_un_paso_bloqueante_ausente_del_resultado_degrada_el_cierre(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    incompleto = {paso: "ok" for paso in pipeline_cierre.CANONICAL_STEPS if paso != "ml_scoring"}
    monkeypatch.setattr(pipeline_cierre, "_cierre_por_cola", lambda *, lane: incompleto)

    resumen = pipeline_cierre.run_post_ingestion_only(via_cola=True)

    assert (resumen["status"], resumen["steps"]["ml_scoring"]) == ("degraded", "error")


def test_la_dlq_no_deja_sin_turno_a_las_vencidas_tras_filas_en_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ahora = datetime.now(UTC)

    def _fila(id_: int, fuente: str, hace: timedelta) -> dict[str, object]:
        cuando = (ahora - hace).isoformat()
        return {
            "id": id_,
            "fuente": fuente,
            "scope": "fetch",
            "retry_count": 0,
            "created_at": cuando,
            "last_attempt_at": cuando,
        }

    # 250 filas dentro del backoff de 300 s por delante de 3 ya vencidas, como en
    # el orden DESC de list_unresolved.
    cola = [_fila(i, "ted", timedelta(seconds=10)) for i in range(1, 251)] + [
        _fila(1001, "pscp", timedelta(hours=2)),
        _fila(1002, "galicia_rss", timedelta(hours=5)),
        _fila(1003, "euskadi_rss", timedelta(hours=3)),
    ]
    listar = MagicMock(side_effect=lambda *, limit, **_kw: cola[:limit])
    despachar, resolver = MagicMock(return_value=True), MagicMock()
    monkeypatch.setattr(dlq_retry, "sweep_exhausted", lambda _m: [])
    monkeypatch.setattr(dlq_retry, "list_unresolved", listar)
    monkeypatch.setattr(dlq_retry, "dispatch_retry", despachar)
    monkeypatch.setattr(dlq_retry, "get_failure", lambda _fid: None)
    monkeypatch.setattr(dlq_retry, "mark_resolved", resolver)

    assert dlq_retry.retry_failed_extractions(batch_size=2) == 2
    assert [c.kwargs["limit"] for c in listar.call_args_list] == [200, 800]
    # FIFO sobre las vencidas: primero la de hace 5 h y luego la de hace 3 h.
    assert [c.args[0] for c in despachar.call_args_list] == ["galicia_rss", "euskadi_rss"]
    assert [c.args[0] for c in resolver.call_args_list] == [1002, 1003]


def test_los_dos_parsers_leen_lo_mismo_salvo_la_senal_tecnologica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metricas = MagicMock()
    monkeypatch.setattr(codice_parser, "_registrar_metricas_parser", metricas)
    entry = entry_real("16_condiciones_expediente.xml")

    filtrada = parse_entry(entry)
    sin_filtro = parse_entry_unfiltered(entry)

    assert filtrada is not None and sin_filtro is not None
    assert filtrada.raw_keywords and filtrada.tecnologia
    # Las métricas del parser solo cuentan lo que se ingiere.
    metricas.assert_called_once()
    assert replace(filtrada, raw_keywords=None, tecnologia=None, fecha_extraccion="") == replace(
        sin_filtro, fecha_extraccion=""
    )


def test_lo_que_no_es_ti_solo_lo_extrae_el_parser_sin_filtro() -> None:
    entry = entry_real("08_fuera_universo_tecnologico.xml")

    assert parse_entry(entry) is None
    sin_filtro = parse_entry_unfiltered(entry)
    assert sin_filtro is not None
    assert (sin_filtro.raw_keywords, sin_filtro.tecnologia) == (None, None)
    assert sin_filtro.importe_base_sin_iva == 330_000.0


@LOS_DOS_PARSERS
def test_sin_identificador_no_hay_licitacion(parse: Callable[..., Any]) -> None:
    assert parse(etree.fromstring(entry_xml().replace("https://example.com/atom-1", ""))) is None


@pytest.fixture
def consultas(monkeypatch: pytest.MonkeyPatch) -> tuple[set[str], list[list[str]]]:
    """Los ids que la BD da por guardados y cada lote que se le pregunta."""
    guardados: set[str] = set()
    lotes: list[list[str]] = []

    def filas_por_id(ids: Sequence[str]) -> list[dict[str, str]]:
        lotes.append(list(ids))
        return [{"id_externo": i} for i in ids if i in guardados]

    monkeypatch.setattr("db.repositories.dedupe.filas_por_id", filas_por_id)
    return guardados, lotes


def test_el_historico_de_agregadas_consulta_la_existencia_en_lote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, consultas: tuple[set[str], list[list[str]]]
) -> None:
    guardados, lotes = consultas
    guardados.add("placsp_agregadas:935078:2026/15089Q")
    destino = tmp_path / "placsp_agregadas_202610.zip"
    feed = (SINDICACIONES / "agregadas_1044.atom").read_bytes()
    destino.write_bytes(zip_de({"agregadas.atom": feed}))
    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_kw: destino)

    conector = PlacspAgregadasHistorico(2026, 10)
    parseadas = [conector.parse(raw) for raw in conector.fetch(None)]

    ((*lote,),) = lotes
    assert len(lote) == 5
    assert guardados <= set(lote)
    assert sum(p is not None for p in parseadas) == 3
    assert conector.ya_existian == 1


def test_el_reproceso_ted_consulta_en_lote_solo_lo_que_un_aviso_espera(
    monkeypatch: pytest.MonkeyPatch, consultas: tuple[set[str], list[list[str]]]
) -> None:
    guardados, lotes = consultas
    guardados.add("placsp:10000000000001:EXP-OBJ1")
    deeplink = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="

    def _aviso(evl: str) -> RawNotice:
        """Fuera de la puerta tecnológica: solo puede entrar por el aviso TED."""
        xml = entry_xml(
            f"<cbc:ContractFolderID>EXP-{evl}</cbc:ContractFolderID>"
            "<cacext:LocatedContractingParty><cac:Party><cac:PartyIdentification>"
            '<cbc:ID schemeName="ID_PLATAFORMA">10000000000001</cbc:ID>'
            "</cac:PartyIdentification></cac:Party></cacext:LocatedContractingParty>",
            titulo="Servicio de jardinería",
        ).replace("https://example.com/e1", f"{deeplink}{evl}%3D%3D".replace("&", "&amp;"))
        return RawNotice(evl, (etree.fromstring(xml), None))

    avisos = [_aviso(evl) for evl in ("OBJ1", "OTRO1", "OBJ2", "OTRO2")]
    monkeypatch.setattr(PlacspBulkConnector, "fetch", lambda _self, _cursor: iter(avisos))
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda _entry: None)
    conector = BulkEsperadasPorTed(2026, 10, frozenset({"OBJ1==", "OBJ2=="}))
    conector._core.esperadas = EsperadasPorTed(
        cargar=lambda: [f"{deeplink}OBJ1%3D%3D", f"{deeplink}OBJ2%3D%3D"]
    )

    resultados = [conector.parse(raw) for raw in conector.fetch(None)]

    assert lotes == [["placsp:10000000000001:EXP-OBJ1", "placsp:10000000000001:EXP-OBJ2"]]
    assert len(resultados) == 4
    assert [r.licitacion.id_externo for r in resultados if r is not None] == [
        "placsp:10000000000001:EXP-OBJ2"
    ]
    assert (conector.candidatas, conector.ya_existian, conector.escribibles) == (2, 1, 1)
