"""Tests unitarios para correcciones de scraper y scheduler (sin BD ni red).

Cubre:
- Corte en streaming al superar el límite de bytes en ``fetch_atom_page`` y
  ``RegionalRssConnector.fetch`` sin consumir el resto del iterador.
- Fallo de ``_canal_digest`` cuando ``store_pending_digest`` devuelve ``False``
  y liberación del reclamo en ``dispatch_pending``.
- Estado ``degraded`` de ``run_post_ingestion_only`` cuando ``_cierre_por_cola``
  deja un paso bloqueante sin consumir.
- Ausencia de inanición en ``retry_failed_extractions`` cuando filas recientes
  en backoff preceden a filas antiguas ya vencidas.
- Paridad del núcleo compartido entre ``parse_entry`` y ``parse_entry_unfiltered``
  en ``scraper/codice_parser.py``.
- Lookup en bloque (sin N+1) en ``PlacspAgregadasHistorico`` y
  ``BulkEsperadasPorTed``.
"""

from __future__ import annotations

import textwrap
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
import requests
from lxml import etree

from scraper import atom_live
from scraper.codice_parser import parse_entry, parse_entry_unfiltered
from scraper.connectors import placsp_agregadas, regional_rss
from scraper.connectors.base import RawNotice
from scraper.connectors.placsp import EsperadasPorTed, PlacspBulkConnector
from scraper.connectors.regional_rss import RegionalRssConnector
from scraper.reproceso_ted import BulkEsperadasPorTed
from scraper.resilience import leer_cuerpo_acotado

_ATOM_NS = "http://www.w3.org/2005/Atom"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "placsp_sindicaciones"
_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="
_CODICE_NS = {
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cacext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2",
    "cbcext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2",
}


@pytest.fixture(autouse=True)
def _desde_la_semilla(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Evita que el diccionario de tecnologías intente leer de BD en unit tests."""
    import services.tecnologias_diccionario as mod

    monkeypatch.setattr(mod, "_leer", lambda: (mod.semilla(), mod._hash_de(mod.semilla())))
    mod.invalidar()
    yield
    mod.invalidar()


# ── Helpers de streaming ─────────────────────────────────────────────────────


class _StreamingResponse:
    """Doble de ``requests.Response`` en streaming que cuenta chunks leídos."""

    def __init__(
        self,
        chunks: list[bytes],
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks
        self.chunks_consumidos = 0
        self.cerrada = False

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 65_536) -> Iterator[bytes]:
        del chunk_size
        for chunk in self._chunks:
            self.chunks_consumidos += 1
            yield chunk

    def close(self) -> None:
        self.cerrada = True


class _FakeSession:
    def __init__(self, response: _StreamingResponse) -> None:
        self._response = response
        self.llamadas: list[dict[str, object]] = []

    def get(self, url: str, *, timeout: int, stream: bool = False) -> _StreamingResponse:
        self.llamadas.append({"url": url, "timeout": timeout, "stream": stream})
        return self._response


class _DummyRegionalRss(RegionalRssConnector):
    source_id = "test_rss"
    feed_url = "https://contratacion.example.es/rss.xml"
    ccaa = "Galicia"
    analysis_universe = "technology_observed"


# ── 1. Corte en streaming en atom_live y regional_rss ────────────────────────


def test_fetch_atom_page_aborta_en_streaming_sin_consumir_el_resto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = _StreamingResponse([b"a" * 60, b"b" * 60, b"c" * 60, b"d" * 60])
    llamadas: list[dict[str, object]] = []

    def fake_get(url: str, **kwargs: object) -> _StreamingResponse:
        llamadas.append({"url": url, **kwargs})
        return resp

    monkeypatch.setattr(atom_live.settings, "MAX_XML_SIZE_BYTES", 100)
    monkeypatch.setattr(atom_live.requests, "get", fake_get)

    with pytest.raises(ValueError, match="límite seguro"):
        atom_live.fetch_atom_page("https://contrataciondelsectorpublico.gob.es/feed.atom")

    assert llamadas and llamadas[0]["stream"] is True
    assert resp.chunks_consumidos == 2
    assert resp.cerrada is True


def test_regional_rss_aborta_en_streaming_sin_consumir_el_resto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = _StreamingResponse([b"x" * 60, b"y" * 60, b"z" * 60, b"w" * 60])
    session = _FakeSession(resp)
    conector = _DummyRegionalRss(session=cast(requests.Session, session))

    monkeypatch.setattr(regional_rss, "_MAX_FEED_BYTES", 100)

    with pytest.raises(ValueError, match="límite seguro"):
        list(conector.fetch(None))

    assert session.llamadas and session.llamadas[0]["stream"] is True
    assert resp.chunks_consumidos == 2
    assert resp.cerrada is True


def test_leer_cuerpo_acotado_rechaza_content_length_excesivo_sin_leer_chunks() -> None:
    resp = _StreamingResponse(
        [b"a" * 60, b"b" * 60],
        headers={"Content-Length": "500"},
    )

    with pytest.raises(ValueError, match="Content-Length"):
        leer_cuerpo_acotado(
            cast(requests.Response, resp),
            max_bytes=100,
            descripcion="Respuesta de prueba",
        )

    assert resp.chunks_consumidos == 0
    assert resp.cerrada is True


# ── 2. _canal_digest y liberación del reclamo en dispatch_pending ────────────


def _evento_pursuit_assigned(event_id: int = 42) -> dict[str, object]:
    return {
        "id": event_id,
        "event_type": "pursuit.assigned",
        "organization_id": 3,
        "payload": {
            "pursuit_id": 10,
            "licitacion_id": "LIC-42",
            "responsible_user_id": 7,
            "actor_user_id": 2,
        },
    }


def test_canal_digest_lanza_cuando_store_pending_digest_devuelve_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from db import users as db_users
    from scheduler.jobs import event_dispatch
    from services import notifications as svc_notifications
    from services import watchlist as svc_watchlist
    from shared.events import CATALOGO

    monkeypatch.setattr(
        db_users,
        "get_user_by_id",
        lambda uid: {"id": uid, "email": "ana@example.com"},
    )
    monkeypatch.setattr(svc_notifications, "modo_email_de", lambda _tipo, **_kw: "daily")
    monkeypatch.setattr(svc_watchlist, "store_pending_digest", lambda *_a, **_kw: False)

    with pytest.raises(RuntimeError, match="digest_delivery_failed"):
        event_dispatch._canal_digest(
            _evento_pursuit_assigned(),
            CATALOGO["pursuit.assigned"],
        )


def test_dispatch_pending_libera_reclamo_cuando_store_pending_digest_devuelve_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from db import users as db_users
    from scheduler.jobs import event_dispatch
    from services import notifications as svc_notifications
    from services import watchlist as svc_watchlist

    evento = _evento_pursuit_assigned(event_id=42)
    reclamados: list[tuple[int, str]] = []
    completados: list[tuple[int, str]] = []
    liberados: list[tuple[int, str]] = []
    despachados: list[int] = []

    monkeypatch.setattr(event_dispatch, "caducar_viejos", lambda _h=None: 0)
    monkeypatch.setattr(event_dispatch, "pending_events", lambda _limit, *, tras_id: [evento])
    monkeypatch.setattr(
        event_dispatch,
        "claim_channel",
        lambda eid, canal: reclamados.append((eid, canal)) or True,
    )
    monkeypatch.setattr(
        event_dispatch,
        "complete_channel",
        lambda eid, canal: completados.append((eid, canal)),
    )
    monkeypatch.setattr(
        event_dispatch,
        "release_channel",
        lambda eid, canal: liberados.append((eid, canal)),
    )
    monkeypatch.setattr(
        event_dispatch,
        "mark_dispatched",
        lambda eid, **_kw: despachados.append(eid) or True,
    )
    monkeypatch.setattr(event_dispatch, "_canal_in_app", lambda _ev, _sp: 1)
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _ev, _sp: 0)
    monkeypatch.setattr(
        db_users,
        "get_user_by_id",
        lambda uid: {"id": uid, "email": "ana@example.com"},
    )
    monkeypatch.setattr(svc_notifications, "modo_email_de", lambda _tipo, **_kw: "daily")
    monkeypatch.setattr(svc_watchlist, "store_pending_digest", lambda *_a, **_kw: False)

    resultado = event_dispatch.dispatch_pending()

    assert (42, "digest") in reclamados
    assert (42, "digest") not in completados
    assert (42, "in_app") in completados
    assert liberados == [(42, "digest")]
    assert despachados == []
    assert resultado.fallidos == 1
    assert resultado.procesados == 0
    assert resultado.in_app == 1
    assert resultado.digest == 0


# ── 3. run_post_ingestion_only degraded si queda bloqueante sin consumir ─────


@dataclass
class _FakeJob:
    id: int
    payload: dict[str, object]
    intentos: int = 1


def test_run_post_ingestion_only_degraded_si_cierre_por_cola_deja_bloqueante_sin_consumir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scheduler import pipeline_cierre
    from services import jobs as svc_jobs

    encolados: list[_FakeJob] = []

    def fake_enqueue(
        _tipo: str,
        payload: dict[str, object],
        *,
        deduplicar: bool = True,
    ) -> int:
        del deduplicar
        job = _FakeJob(id=100 + len(encolados) + 1, payload=dict(payload))
        encolados.append(job)
        return job.id

    pendientes_de_reclamar = True

    def fake_claim(_worker: str, *, tipos: tuple[str, ...] = ()) -> _FakeJob | None:
        del tipos
        nonlocal pendientes_de_reclamar
        # Solo entrega el primer paso (`ml_scoring`) y corta la cola antes de `kpi_precompute`.
        if pendientes_de_reclamar and encolados:
            pendientes_de_reclamar = False
            return encolados[0]
        return None

    @contextmanager
    def fake_latido(_job: object, _worker: str) -> Iterator[None]:
        yield

    monkeypatch.setattr(pipeline_cierre, "CANONICAL_STEPS", ["ml_scoring", "kpi_precompute"])
    monkeypatch.setattr(pipeline_cierre, "_cerrar_avisos_de_pasos_recuperados", lambda _r: None)
    monkeypatch.setattr(svc_jobs, "enqueue", fake_enqueue)
    monkeypatch.setattr(svc_jobs, "claim", fake_claim)
    monkeypatch.setattr(
        svc_jobs,
        "ejecutar",
        lambda job: {"paso": job.payload["paso"], "estado": "ok"},
    )
    monkeypatch.setattr(svc_jobs, "ack", lambda _jid, _res=None: None)
    monkeypatch.setattr(svc_jobs, "fail", lambda *_a, **_kw: None)
    monkeypatch.setattr(svc_jobs, "latido", fake_latido)

    resumen = pipeline_cierre.run_post_ingestion_only(via_cola=True)

    assert resumen["status"] == "degraded"
    assert resumen["steps"]["ml_scoring"] == "ok"
    assert resumen["steps"]["kpi_precompute"] == "error"


def test_run_post_ingestion_only_degraded_si_cierre_por_cola_omite_paso_bloqueante(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scheduler import pipeline_cierre

    incompleto = {step: "ok" for step in pipeline_cierre.CANONICAL_STEPS if step != "ml_scoring"}
    monkeypatch.setattr(pipeline_cierre, "_cierre_por_cola", lambda *, lane: incompleto)

    resumen = pipeline_cierre.run_post_ingestion_only(via_cola=True)

    assert resumen["status"] == "degraded"
    assert resumen["steps"]["ml_scoring"] == "error"


# ── 4. retry_failed_extractions sin inanición tras filas en backoff ──────────


def test_retry_failed_extractions_no_sufre_inanicion_tras_filas_en_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scheduler import dlq_retry

    ahora = datetime.now(UTC)
    reciente = (ahora - timedelta(seconds=10)).isoformat()

    # 250 filas recientes (aún dentro del backoff de 300 s) por delante de
    # 3 filas antiguas ya vencidas, imitando el orden DESC de list_unresolved.
    cola: list[dict[str, object]] = [
        {
            "id": i,
            "fuente": "ted",
            "scope": "fetch",
            "retry_count": 0,
            "created_at": reciente,
            "last_attempt_at": reciente,
        }
        for i in range(1, 251)
    ]
    cola.extend(
        [
            {
                "id": 1001,
                "fuente": "pscp",
                "scope": "fetch",
                "retry_count": 0,
                "created_at": (ahora - timedelta(hours=2)).isoformat(),
                "last_attempt_at": (ahora - timedelta(hours=2)).isoformat(),
            },
            {
                "id": 1002,
                "fuente": "galicia_rss",
                "scope": "fetch",
                "retry_count": 0,
                "created_at": (ahora - timedelta(hours=5)).isoformat(),
                "last_attempt_at": (ahora - timedelta(hours=5)).isoformat(),
            },
            {
                "id": 1003,
                "fuente": "euskadi_rss",
                "scope": "fetch",
                "retry_count": 0,
                "created_at": (ahora - timedelta(hours=3)).isoformat(),
                "last_attempt_at": (ahora - timedelta(hours=3)).isoformat(),
            },
        ]
    )

    limites_pedidos: list[int] = []
    despachadas: list[str] = []
    resueltas: list[int] = []

    def fake_list_unresolved(
        *,
        limit: int = 200,
        exclude_fuente_prefixes: tuple[str, ...] = (),
    ) -> list[dict[str, object]]:
        del exclude_fuente_prefixes
        limites_pedidos.append(limit)
        return cola[:limit]

    monkeypatch.setattr(dlq_retry, "sweep_exhausted", lambda _m: [])
    monkeypatch.setattr(dlq_retry, "list_unresolved", fake_list_unresolved)
    monkeypatch.setattr(
        dlq_retry,
        "dispatch_retry",
        lambda fuente, _scope: despachadas.append(fuente) or True,
    )
    monkeypatch.setattr(dlq_retry, "get_failure", lambda _fid: None)
    monkeypatch.setattr(dlq_retry, "mark_resolved", lambda fid: resueltas.append(fid))

    resolved = dlq_retry.retry_failed_extractions(batch_size=2)

    assert limites_pedidos == [200, 800]
    assert resolved == 2
    # FIFO sobre las vencidas: primero la de hace 5 h (1002) y luego la de hace 3 h (1003).
    assert despachadas == ["galicia_rss", "euskadi_rss"]
    assert resueltas == [1002, 1003]


# ── 5. Paridad del núcleo compartido en scraper/codice_parser.py ─────────────


def _entry_codice_completo(
    *,
    expediente: str = "2026-PARIDAD-01",
    titulo: str = "Suministro de licencias de software cloud y ciberseguridad",
    cpv: str = "48000000",
    incluir_id: bool = True,
) -> etree._Element:
    id_atom = f"<id>{_DEEPLINK.replace('&', '&amp;')}PARIDAD%3D%3D</id>" if incluir_id else ""
    folder_id = f"<cbc:ContractFolderID>{expediente}</cbc:ContractFolderID>" if incluir_id else ""
    summary = (
        f"Id licitación: {expediente}; Órgano de Contratación: Ministerio Prueba; "
        "Importe: 100000 EUR; Estado: PUB"
        if incluir_id
        else "Resumen sin identificador"
    )
    xml = textwrap.dedent(f"""\
        <feed xmlns="{_ATOM_NS}">
        <entry xmlns:cbc="{_CODICE_NS["cbc"]}" xmlns:cac="{_CODICE_NS["cac"]}"
               xmlns:cacext="{_CODICE_NS["cacext"]}" xmlns:cbcext="{_CODICE_NS["cbcext"]}">
          {id_atom}
          <title>{titulo}</title>
          <summary>{summary}</summary>
          <updated>2026-10-15T10:30:00+02:00</updated>
          <link href="{_DEEPLINK.replace("&", "&amp;")}PARIDAD%3D%3D" rel="alternate"/>
          <cacext:ContractFolderStatus>
            {folder_id}
            <cbcext:ContractFolderStatusCode>PUB</cbcext:ContractFolderStatusCode>
            <cacext:LocatedContractingParty>
              <cac:Party>
                <cac:PartyIdentification>
                  <cbc:ID schemeName="ID_PLATAFORMA">10000000000099</cbc:ID>
                </cac:PartyIdentification>
                <cac:PartyIdentification>
                  <cbc:ID schemeName="DIR3">E00003801</cbc:ID>
                </cac:PartyIdentification>
                <cac:PartyName><cbc:Name>Ministerio de Pruebas</cbc:Name></cac:PartyName>
              </cac:Party>
            </cacext:LocatedContractingParty>
            <cac:ProcurementProject>
              <cbc:Name>{titulo}</cbc:Name>
              <cbc:TypeCode>2</cbc:TypeCode>
              <cac:BudgetAmount>
                <cbc:EstimatedOverallContractAmount currencyID="EUR">240000.00</cbc:EstimatedOverallContractAmount>
                <cbc:TotalAmount currencyID="EUR">145200.00</cbc:TotalAmount>
                <cbc:TaxExclusiveAmount currencyID="EUR">120000.00</cbc:TaxExclusiveAmount>
              </cac:BudgetAmount>
              <cac:RequiredCommodityClassification>
                <cbc:ItemClassificationCode>{cpv}</cbc:ItemClassificationCode>
              </cac:RequiredCommodityClassification>
              <cac:RealizedLocation>
                <cbc:CountrySubentity>Madrid</cbc:CountrySubentity>
                <cbc:CountrySubentityCode>ES30</cbc:CountrySubentityCode>
              </cac:RealizedLocation>
              <cac:PlannedPeriod>
                <cbc:StartDate>2026-11-01</cbc:StartDate>
                <cbc:EndDate>2027-10-31</cbc:EndDate>
                <cbc:DurationMeasure unitCode="MON">12</cbc:DurationMeasure>
              </cac:PlannedPeriod>
              <cac:ContractExtension>
                <cac:OptionValidityPeriod>
                  <cbc:Description>Prórroga anual hasta 12 meses</cbc:Description>
                </cac:OptionValidityPeriod>
              </cac:ContractExtension>
            </cac:ProcurementProject>
            <cac:TenderingTerms>
              <cac:RequiredFinancialGuarantee>
                <cbc:GuaranteeTypeCode>2</cbc:GuaranteeTypeCode>
                <cbc:AmountRate>5</cbc:AmountRate>
                <cbc:Description>Garantía definitiva del 5%</cbc:Description>
              </cac:RequiredFinancialGuarantee>
              <cac:TendererQualificationRequest>
                <cac:FinancialEvaluationCriteria>
                  <cbc:EvaluationCriteriaTypeCode>1</cbc:EvaluationCriteriaTypeCode>
                  <cbc:Description>Volumen anual de negocio</cbc:Description>
                  <cbc:ThresholdQuantity>150000</cbc:ThresholdQuantity>
                </cac:FinancialEvaluationCriteria>
              </cac:TendererQualificationRequest>
              <cac:AwardingTerms>
                <cac:AwardingCriteria>
                  <cbc:AwardingCriteriaTypeCode>OBJ</cbc:AwardingCriteriaTypeCode>
                  <cbc:AwardingCriteriaSubTypeCode>1</cbc:AwardingCriteriaSubTypeCode>
                  <cbc:Description>Oferta económica</cbc:Description>
                  <cbc:WeightNumeric>60</cbc:WeightNumeric>
                </cac:AwardingCriteria>
                <cac:AwardingCriteria>
                  <cbc:AwardingCriteriaTypeCode>SUBJ</cbc:AwardingCriteriaTypeCode>
                  <cbc:Description>Memoria técnica</cbc:Description>
                  <cbc:WeightNumeric>40</cbc:WeightNumeric>
                </cac:AwardingCriteria>
              </cac:AwardingTerms>
            </cac:TenderingTerms>
            <cac:TenderingProcess>
              <cbc:ProcedureCode>1</cbc:ProcedureCode>
              <cbc:UrgencyCode>1</cbc:UrgencyCode>
              <cbc:ContractingSystemCode>1</cbc:ContractingSystemCode>
              <cac:TenderSubmissionDeadlinePeriod>
                <cbc:EndDate>2026-11-15</cbc:EndDate>
                <cbc:EndTime>14:00:00</cbc:EndTime>
              </cac:TenderSubmissionDeadlinePeriod>
            </cac:TenderingProcess>
            <cacext:ValidNoticeInfo>
              <cbcext:NoticeTypeCode>DOC_CN</cbcext:NoticeTypeCode>
              <cacext:AdditionalPublicationStatus>
                <cacext:AdditionalPublicationDocumentReference>
                  <cbc:IssueDate>2026-10-10</cbc:IssueDate>
                </cacext:AdditionalPublicationDocumentReference>
              </cacext:AdditionalPublicationStatus>
            </cacext:ValidNoticeInfo>
          </cacext:ContractFolderStatus>
        </entry>
        </feed>
    """)
    entry = etree.fromstring(xml.encode()).find(f"{{{_ATOM_NS}}}entry")
    assert entry is not None
    return entry


def test_parse_entry_y_parse_entry_unfiltered_comparten_nucleo_en_paridad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scraper import codice_parser

    metricas_llamadas = 0

    def contar_metricas(_lic: object) -> None:
        nonlocal metricas_llamadas
        metricas_llamadas += 1

    monkeypatch.setattr(codice_parser, "_registrar_metricas_parser", contar_metricas)
    entry = _entry_codice_completo()

    filtrada = parse_entry(entry)
    sin_filtro = parse_entry_unfiltered(entry)

    assert filtrada is not None
    assert sin_filtro is not None
    assert filtrada.raw_keywords
    assert filtrada.tecnologia
    assert sin_filtro.raw_keywords is None
    assert sin_filtro.tecnologia is None
    assert metricas_llamadas == 1
    assert replace(filtrada, raw_keywords=None, tecnologia=None, fecha_extraccion="") == replace(
        sin_filtro, fecha_extraccion=""
    )
    # Comprueba que el objeto comparado no está vacío en campos no triviales.
    assert filtrada.organo_dir3 == "E00003801"
    assert filtrada.organo_ref_fuente == "10000000000099"
    assert filtrada.importe_base_sin_iva == 120_000.0
    assert filtrada.peso_precio_pct == 60.0
    assert filtrada.tipos_anuncio == "DOC_CN"
    assert filtrada.sistema_contratacion == "marco"
    assert filtrada.condiciones is not None
    assert len(filtrada.condiciones.criterios) == 2


def test_parse_entry_filtra_no_ti_y_unfiltered_extrae_mismo_nucleo() -> None:
    entry = _entry_codice_completo(
        expediente="2026-JARDIN-02",
        titulo="Servicio de limpieza de jardines municipales",
        cpv="77310000",
    )

    assert parse_entry(entry) is None
    sin_filtro = parse_entry_unfiltered(entry)
    assert sin_filtro is not None
    assert sin_filtro.id_externo == "2026-JARDIN-02"
    assert sin_filtro.raw_keywords is None
    assert sin_filtro.tecnologia is None
    assert sin_filtro.importe_base_sin_iva == 120_000.0


def test_parse_entry_y_unfiltered_devuelven_none_sin_identificador() -> None:
    entry = _entry_codice_completo(incluir_id=False)

    assert parse_entry(entry) is None
    assert parse_entry_unfiltered(entry) is None


# ── 6. Lookup en bloque (sin N+1) en placsp_agregadas y reproceso_ted ────────


def test_placsp_agregadas_historico_consulta_existencia_en_lote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from db.repositories import dedupe as dedupe_repo

    destino = tmp_path / "placsp_agregadas_202610.zip"
    with zipfile.ZipFile(destino, "w") as zf:
        zf.writestr("agregadas.atom", (_FIXTURES / "agregadas_1044.atom").read_bytes())

    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_kw: destino)

    lotes_consultados: list[list[str]] = []
    existente = "placsp_agregadas:935078:2026/15089Q"

    def fake_filas_por_id(ids: Sequence[str]) -> list[dict[str, object]]:
        lotes_consultados.append(list(ids))
        return [{"id_externo": i} for i in ids if i == existente]

    monkeypatch.setattr(dedupe_repo, "filas_por_id", fake_filas_por_id)

    conector = placsp_agregadas.PlacspAgregadasHistorico(2026, 10)
    parseadas = [conector.parse(raw) for raw in conector.fetch(None)]

    assert len(lotes_consultados) == 1
    assert existente in lotes_consultados[0]
    assert len(lotes_consultados[0]) == 5
    assert sum(p is not None for p in parseadas) == 3
    assert conector.ya_existian == 1


def test_reproceso_ted_consulta_existencia_en_lote_solo_para_objetivos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from db.repositories import dedupe as dedupe_repo

    def _entry_ted(expediente: str, evl_encoded: str) -> etree._Element:
        deeplink = _DEEPLINK.replace("&", "&amp;")
        xml = textwrap.dedent(f"""\
            <feed xmlns="{_ATOM_NS}">
            <entry xmlns:cbc="{_CODICE_NS["cbc"]}" xmlns:cac="{_CODICE_NS["cac"]}"
                   xmlns:cacext="{_CODICE_NS["cacext"]}" xmlns:cbcext="{_CODICE_NS["cbcext"]}">
              <id>{deeplink}{evl_encoded}</id>
              <title>Servicio de jardinería {expediente}</title>
              <updated>2026-10-14T09:00:00+02:00</updated>
              <link href="{deeplink}{evl_encoded}" rel="alternate"/>
              <cacext:ContractFolderStatus>
                <cbc:ContractFolderID>{expediente}</cbc:ContractFolderID>
                <cbcext:ContractFolderStatusCode>PUB</cbcext:ContractFolderStatusCode>
                <cacext:LocatedContractingParty>
                  <cac:Party>
                    <cac:PartyIdentification>
                      <cbc:ID schemeName="ID_PLATAFORMA">10000000000001</cbc:ID>
                    </cac:PartyIdentification>
                    <cac:PartyName><cbc:Name>Ayuntamiento de Prueba</cbc:Name></cac:PartyName>
                  </cac:Party>
                </cacext:LocatedContractingParty>
                <cac:ProcurementProject>
                  <cbc:Name>Servicio de jardinería {expediente}</cbc:Name>
                  <cac:RequiredCommodityClassification>
                    <cbc:ItemClassificationCode>77310000</cbc:ItemClassificationCode>
                  </cac:RequiredCommodityClassification>
                </cac:ProcurementProject>
              </cacext:ContractFolderStatus>
            </entry>
            </feed>
        """)
        entry = etree.fromstring(xml.encode()).find(f"{{{_ATOM_NS}}}entry")
        assert entry is not None
        return entry

    avisos = [
        RawNotice("a.atom", (_entry_ted("EXP-OBJ-1", "OBJ1%3D%3D"), None)),
        RawNotice("b.atom", (_entry_ted("EXP-NO-1", "OTRO1%3D%3D"), None)),
        RawNotice("c.atom", (_entry_ted("EXP-OBJ-2", "OBJ2%3D%3D"), None)),
        RawNotice("d.atom", (_entry_ted("EXP-NO-2", "OTRO2%3D%3D"), None)),
    ]

    monkeypatch.setattr(PlacspBulkConnector, "fetch", lambda _self, _cursor: iter(avisos))
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda _entry: None)

    lotes_consultados: list[list[str]] = []
    existente = "placsp:10000000000001:EXP-OBJ-1"

    def fake_filas_por_id(ids: Sequence[str]) -> list[dict[str, object]]:
        lotes_consultados.append(list(ids))
        return [{"id_externo": i} for i in ids if i == existente]

    monkeypatch.setattr(dedupe_repo, "filas_por_id", fake_filas_por_id)

    conector = BulkEsperadasPorTed(2026, 10, frozenset({"OBJ1==", "OBJ2=="}))
    conector._core.esperadas = EsperadasPorTed(
        cargar=lambda: [f"{_DEEPLINK}OBJ1%3D%3D", f"{_DEEPLINK}OBJ2%3D%3D"]
    )

    resultados = [conector.parse(raw) for raw in conector.fetch(None)]

    assert lotes_consultados == [
        [
            "placsp:10000000000001:EXP-OBJ-1",
            "placsp:10000000000001:EXP-OBJ-2",
        ]
    ]
    assert len(resultados) == 4
    assert [r.licitacion.id_externo for r in resultados if r is not None] == [
        "placsp:10000000000001:EXP-OBJ-2"
    ]
    assert (conector.candidatas, conector.ya_existian, conector.escribibles) == (2, 1, 1)
