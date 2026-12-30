"""Tests de integración E2E del pipeline completo.

Verifican el flujo completo:
  1. Parseo de XML ATOM (CODICE) con licitaciones SAP
  2. Filtrado por keywords
  3. Persistencia e historial en Postgres (tmp_db)
  4. Verificación de KPIs pre-calculados
  5. Límite de llamadas persistido en la base

Estos tests se marcan con @pytest.mark.integration y son más lentos que los
unitarios. Se excluyen de CI rápido con: pytest -m "not integration"
"""

from __future__ import annotations

import textwrap

import pytest

# ─── Fixtures y helpers ───────────────────────────────────────────────────────

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cacext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2",
    "cbcext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2",
}


def _make_atom_feed(entries_xml: str) -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n' + entries_xml + "\n</feed>\n"
    )
    return xml.encode()


def _make_sap_entry(
    id_externo: str = "E2E-001",
    titulo: str = "Mantenimiento SAP ERP corporativo",
    importe: str = "250000.00",
    estado: str = "PUB",
    organo: str = "Ministerio de Hacienda",
    cpv: str = "72267100-0",
    nuts: str = "ES300",
) -> str:
    """Genera XML CODICE válido para una entrada SAP con el formato correcto."""
    cbc = _NS["cbc"]
    cac = _NS["cac"]
    cacext = _NS["cacext"]
    cbcext = _NS["cbcext"]
    return textwrap.dedent(f"""\
        <entry xmlns="http://www.w3.org/2005/Atom"
               xmlns:cbc="{cbc}"
               xmlns:cac="{cac}"
               xmlns:cacext="{cacext}"
               xmlns:cbcext="{cbcext}">
          <id>https://example.com/{id_externo}</id>
          <title>{titulo}</title>
          <updated>2024-03-15T00:00:00Z</updated>
          <link href="https://example.com/{id_externo}" rel="alternate"/>
          <summary>
            Id licitación: {id_externo}; Órgano de Contratación: {organo};
            Importe: {importe} EUR; Estado: {estado}
          </summary>
          <cacext:ContractFolderStatus>
            <cbc:ContractFolderID>{id_externo}</cbc:ContractFolderID>
            <cbcext:ContractFolderStatusCode>{estado}</cbcext:ContractFolderStatusCode>
            <cacext:LocatedContractingParty>
              <cac:Party>
                <cac:PartyName><cbc:Name>{organo}</cbc:Name></cac:PartyName>
              </cac:Party>
            </cacext:LocatedContractingParty>
            <cac:ProcurementProject>
              <cbc:Name>{titulo}</cbc:Name>
              <cbc:TypeCode>2</cbc:TypeCode>
              <cac:RequiredCommodityClassification>
                <cbc:ItemClassificationCode>{cpv}</cbc:ItemClassificationCode>
              </cac:RequiredCommodityClassification>
              <cac:BudgetAmount>
                <cbc:TaxExclusiveAmount currencyID="EUR">{importe}</cbc:TaxExclusiveAmount>
              </cac:BudgetAmount>
              <cac:RealizedLocation>
                <cbc:CountrySubentityCode>{nuts}</cbc:CountrySubentityCode>
              </cac:RealizedLocation>
            </cac:ProcurementProject>
          </cacext:ContractFolderStatus>
        </entry>
    """)


def _make_non_sap_entry(id_externo: str = "E2E-999") -> str:
    """Genera una entrada sin keywords SAP (debe ser filtrada)."""
    cbc = _NS["cbc"]
    cac = _NS["cac"]
    cacext = _NS["cacext"]
    cbcext = _NS["cbcext"]
    return textwrap.dedent(f"""\
        <entry xmlns="http://www.w3.org/2005/Atom"
               xmlns:cbc="{cbc}"
               xmlns:cac="{cac}"
               xmlns:cacext="{cacext}"
               xmlns:cbcext="{cbcext}">
          <id>https://example.com/{id_externo}</id>
          <title>Servicio de limpieza de edificios administrativos</title>
          <updated>2024-03-15T00:00:00Z</updated>
          <summary>
            Id licitación: {id_externo}; Órgano de Contratación: Ministerio del Interior;
            Importe: 50000.00 EUR; Estado: PUB
          </summary>
          <cacext:ContractFolderStatus>
            <cbc:ContractFolderID>{id_externo}</cbc:ContractFolderID>
            <cbcext:ContractFolderStatusCode>PUB</cbcext:ContractFolderStatusCode>
            <cacext:LocatedContractingParty>
              <cac:Party>
                <cac:PartyName><cbc:Name>Ministerio del Interior</cbc:Name></cac:PartyName>
              </cac:Party>
            </cacext:LocatedContractingParty>
            <cac:ProcurementProject>
              <cbc:Name>Servicio de limpieza de edificios administrativos</cbc:Name>
              <cac:BudgetAmount>
                <cbc:TaxExclusiveAmount currencyID="EUR">50000.00</cbc:TaxExclusiveAmount>
              </cac:BudgetAmount>
            </cac:ProcurementProject>
          </cacext:ContractFolderStatus>
        </entry>
    """)


# ─── Tests ────────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestE2EPipelineToDatabase:
    """Prueba el pipeline completo desde XML hasta persistencia en BD."""

    def test_parse_and_persist_sap_licitacion(self, tmp_db):
        """Una licitación con keywords SAP debe persistirse correctamente."""
        db_mod, _ = tmp_db

        feed_bytes = _make_atom_feed(_make_sap_entry("E2E-001"))

        from tests.feeds import parse_feed

        licitaciones = []
        for lic, _ in parse_feed(feed_bytes):
            licitaciones.append(lic)

        assert len(licitaciones) == 1
        lic = licitaciones[0]
        assert lic.id_externo == "E2E-001"
        assert lic.raw_keywords  # debe tener keywords SAP detectadas

        # Persistir
        nuevas, actualizadas = db_mod.upsert_licitaciones(licitaciones)
        assert nuevas == 1
        assert actualizadas == 0

        # Verificar en BD
        count = db_mod.count_licitaciones()
        assert count == 1

    def test_non_sap_entry_filtered_out(self, tmp_db):
        """Una licitación sin keywords SAP NO debe persistirse."""
        db_mod, _ = tmp_db

        # El parser usa filters.matches_sap internamente, así que una entrada
        # sin keywords SAP no debería devolver ningún Licitacion.
        feed_bytes = _make_atom_feed(_make_non_sap_entry("E2E-999"))

        from tests.feeds import parse_feed

        licitaciones = [lic for lic, _ in parse_feed(feed_bytes)]
        # Las entries sin keywords SAP son filtradas por el parser
        assert len(licitaciones) == 0

        # BD debe seguir vacía
        assert db_mod.count_licitaciones() == 0


@pytest.mark.integration
class TestE2EHistoryTracking:
    """Verifica el tracking de cambios en licitaciones."""

    def test_cambio_importe_registrado_en_historia(self, tmp_db):
        """Un cambio en el importe debe quedar registrado en licitaciones_history."""
        db_mod, _ = tmp_db

        # Insertar versión inicial
        feed_v1 = _make_atom_feed(_make_sap_entry("E2E-HIST", importe="100000.00"))
        from tests.feeds import parse_feed

        v1 = [lic for lic, _ in parse_feed(feed_v1)]
        db_mod.upsert_licitaciones(v1)

        # Simular cambio de importe en la fuente
        feed_v2 = _make_atom_feed(_make_sap_entry("E2E-HIST", importe="150000.00"))
        v2 = [lic for lic, _ in parse_feed(feed_v2)]
        result = db_mod.upsert_licitaciones_with_history(v2, source="test")

        # Debe haber una modificación
        assert "E2E-HIST" in result.modified

        # Verificar historial
        from db.repositories.licitaciones import LicitacionRepository

        history = LicitacionRepository().get_history("E2E-HIST")
        assert len(history) >= 1
        assert "importe" in history[0]["changed_fields"]


@pytest.mark.integration
class TestE2EKpiPrecompute:
    """Verifica el pre-cálculo de KPIs."""

    def test_kpi_precompute_with_data(self, tmp_db):
        """El job de pre-cálculo debe insertar snapshots correctos."""
        db_mod, _ = tmp_db

        # Poblar con datos
        feed_bytes = _make_atom_feed("".join(_make_sap_entry(f"E2E-KPI-{i}") for i in range(3)))
        from tests.feeds import parse_feed

        licitaciones = [lic for lic, _ in parse_feed(feed_bytes)]
        db_mod.upsert_licitaciones(licitaciones)

        # Ejecutar pre-cálculo
        from db.kpi_precompute import get_all_latest
        from scheduler.kpi_precompute import run_kpi_precompute

        result = run_kpi_precompute()
        assert result["n_metricas"] > 0

        # Verificar snapshot
        data = get_all_latest()
        assert data["ov_kpis"]["total"] == 3
        assert "_computed_at" in data


@pytest.mark.integration
class TestE2ERateLimiting:
    """Verifica el rate limiting persistente."""

    def test_rate_limit_db_allows_within_limit(self, tmp_db):
        """Las llamadas dentro del límite deben ser permitidas."""
        from db.rate_limits import check_rate_limit_db

        key = "test_op_e2e"
        for _ in range(3):
            result = check_rate_limit_db(key, max_calls=5, window_seconds=60.0)
            assert result is True

    def test_rate_limit_db_blocks_over_limit(self, tmp_db):
        """Las llamadas por encima del límite deben ser bloqueadas."""
        from db.rate_limits import check_rate_limit_db

        key = "test_op_block_e2e"
        for _ in range(3):
            check_rate_limit_db(key, max_calls=3, window_seconds=60.0)

        # La cuarta llamada debe ser bloqueada
        result = check_rate_limit_db(key, max_calls=3, window_seconds=60.0)
        assert result is False
