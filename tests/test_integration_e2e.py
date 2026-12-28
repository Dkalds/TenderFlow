"""El pipeline de punta a punta: feed ATOM (CODICE), filtro SAP, BD y KPIs."""

from __future__ import annotations

import pytest

from db.kpi_precompute import get_all_latest
from db.rate_limits import (
    check_rate_limit_db,
    clear_login_attempts,
    is_login_locked_out,
    record_failed_login,
)
from db.repositories.licitaciones import LicitacionRepository
from scheduler.kpi_precompute import run_kpi_precompute
from scraper.filters import matches_sap
from tests.feeds import parse_feed


def _entrada(id_externo, titulo="Mantenimiento SAP ERP corporativo", importe="250000.00"):
    codice = "urn:dgpe:names:draft:codice:schema:xsd"
    place = "urn:dgpe:names:draft:codice-place-ext:schema:xsd"
    organo = "Ministerio de Hacienda"
    return f"""
        <entry xmlns:cbc="{codice}:CommonBasicComponents-2"
               xmlns:cac="{codice}:CommonAggregateComponents-2"
               xmlns:cacext="{place}:CommonAggregateComponents-2"
               xmlns:cbcext="{place}:CommonBasicComponents-2">
          <id>https://example.com/{id_externo}</id>
          <title>{titulo}</title>
          <updated>2024-03-15T00:00:00Z</updated>
          <link href="https://example.com/{id_externo}" rel="alternate"/>
          <summary>
            Id licitación: {id_externo}; Órgano de Contratación: {organo};
            Importe: {importe} EUR; Estado: PUB
          </summary>
          <cacext:ContractFolderStatus>
            <cbc:ContractFolderID>{id_externo}</cbc:ContractFolderID>
            <cbcext:ContractFolderStatusCode>PUB</cbcext:ContractFolderStatusCode>
            <cacext:LocatedContractingParty>
              <cac:Party>
                <cac:PartyName><cbc:Name>{organo}</cbc:Name></cac:PartyName>
              </cac:Party>
            </cacext:LocatedContractingParty>
            <cac:ProcurementProject>
              <cbc:Name>{titulo}</cbc:Name>
              <cbc:TypeCode>2</cbc:TypeCode>
              <cac:RequiredCommodityClassification>
                <cbc:ItemClassificationCode>72267100-0</cbc:ItemClassificationCode>
              </cac:RequiredCommodityClassification>
              <cac:BudgetAmount>
                <cbc:TaxExclusiveAmount currencyID="EUR">{importe}</cbc:TaxExclusiveAmount>
              </cac:BudgetAmount>
              <cac:RealizedLocation>
                <cbc:CountrySubentityCode>ES300</cbc:CountrySubentityCode>
              </cac:RealizedLocation>
            </cac:ProcurementProject>
          </cacext:ContractFolderStatus>
        </entry>"""


def _parsear(*entradas):
    feed = f'<feed xmlns="http://www.w3.org/2005/Atom">{"".join(entradas)}</feed>'
    return [lic for lic, _ in parse_feed(feed.encode())]


@pytest.mark.integration
class TestE2EPipelineToDatabase:
    def test_solo_lo_sap_se_persiste_y_repetirlo_actualiza(self, db):
        ids = [f"E2E-{i:03d}" for i in range(5)]
        limpieza = _entrada("E2E-999", titulo="Servicio de limpieza de edificios")
        licitaciones = _parsear(limpieza, *(_entrada(i) for i in ids))

        assert [lic.id_externo for lic in licitaciones] == ids
        assert all(lic.raw_keywords for lic in licitaciones)
        assert db.upsert_licitaciones(licitaciones) == (5, 0)
        assert db.upsert_licitaciones(licitaciones) == (0, 5)
        assert db.count_licitaciones() == 5


@pytest.mark.integration
class TestE2EHistoryTracking:
    def test_cambio_importe_registrado_en_historia(self, db):
        db.upsert_licitaciones(_parsear(_entrada("E2E-HIST", importe="100000.00")))
        result = db.upsert_licitaciones_with_history(
            _parsear(_entrada("E2E-HIST", importe="150000.00")), source="test"
        )
        assert "E2E-HIST" in result.modified
        history = LicitacionRepository().get_history("E2E-HIST")
        assert "importe" in history[0]["changed_fields"]


@pytest.mark.integration
class TestE2EDataLoader:
    def test_lo_persistido_se_lee_con_importe_y_keywords(self, db):
        ids = ["E2E-DL-001", "E2E-DL-002"]
        db.upsert_licitaciones(_parsear(*(_entrada(i) for i in ids)))
        with db.connect() as c:
            filas = c.execute(
                "SELECT id_externo, importe, raw_keywords FROM licitaciones ORDER BY id_externo"
            ).fetchall()
        assert [fila[0] for fila in filas] == ids
        assert all(None not in tuple(fila) for fila in filas)


@pytest.mark.integration
class TestE2EFilters:
    @pytest.mark.parametrize(
        ("texto", "es_sap"),
        [
            ("Implantación SAP S/4HANA en la administración", True),
            ("sap erp", True),
            ("Sap Erp", True),
            ("Servicio de limpieza de instalaciones", False),
            ("El contrato desaparecerá pronto", False),
        ],
    )
    def test_matches_sap(self, texto, es_sap):
        ok, keywords = matches_sap(texto)
        assert ok is es_sap
        assert bool(keywords) is es_sap
        assert any("sap" in k for k in keywords) is es_sap


@pytest.mark.integration
class TestE2EKpiPrecompute:
    def test_kpi_precompute_con_datos_y_vacio(self, db):
        run_kpi_precompute()  # con la BD vacía no lanza
        db.upsert_licitaciones(_parsear(*(_entrada(f"E2E-KPI-{i}") for i in range(3))))

        assert run_kpi_precompute()["n_metricas"] > 0
        data = get_all_latest()
        assert data["ov_kpis"]["total"] == 3
        assert "_computed_at" in data


@pytest.mark.integration
class TestE2ERateLimiting:
    def test_los_fallos_de_login_bloquean_hasta_limpiarlos(self, db):
        for _ in range(5):
            record_failed_login("cliente")
        locked, remaining = is_login_locked_out("cliente", max_attempts=5)
        assert locked
        assert remaining > 0

        clear_login_attempts("cliente")
        assert not is_login_locked_out("cliente", max_attempts=5)[0]

    def test_rate_limit_corta_al_pasar_del_maximo(self, db):
        permitidas = [check_rate_limit_db("op", max_calls=3, window_seconds=60.0) for _ in range(4)]
        assert permitidas == [True, True, True, False]
