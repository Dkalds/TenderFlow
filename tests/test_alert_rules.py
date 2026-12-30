"""Las reglas de alerta de Prometheus son coherentes (ADR-004) y miran métricas reales."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from db.events import UMBRAL_PENDIENTES_ALERTA

_OBSERVABILITY = Path(__file__).resolve().parent.parent / "observability"


def _leer(fichero: str) -> dict[str, Any]:
    return yaml.safe_load((_OBSERVABILITY / fichero).read_text(encoding="utf-8"))


_REGLAS: dict[str, dict[str, Any]] = {
    regla["alert"]: regla
    for grupo in _leer("alert_rules.yml")["groups"]
    for regla in grupo["rules"]
    if "alert" in regla
}


def _expr(nombre: str) -> str:
    return " ".join(_REGLAS[nombre]["expr"].split())


def test_los_tripwires_de_persistencia_siguen_presentes() -> None:
    assert {"PgWriteLatencyHigh", "PgConcurrentWritersHigh"} <= _REGLAS.keys()


@pytest.mark.parametrize("nombre", sorted(_REGLAS))
def test_cada_alerta_lleva_expr_y_summary(nombre: str) -> None:
    assert _REGLAS[nombre].get("expr")
    assert _REGLAS[nombre].get("annotations", {}).get("summary")


def test_las_reglas_estan_cableadas_en_prometheus() -> None:
    assert any("alert_rules.yml" in f for f in _leer("prometheus.yml").get("rule_files", []))


# ── Latencia de la API (docs/sli-slo.md) ────────────────────────────────────


@pytest.mark.parametrize(
    ("nombre", "slo"), [("ApiLatencyP99High", "6"), ("PublicSurfaceSlow", "3")]
)
def test_la_alerta_de_latencia_mide_su_slo_durante_dos_ventanas(nombre: str, slo: str) -> None:
    """Con menos de 10m sobre un rate de 5m, un pico de despliegue ya es ruido."""
    regla = _REGLAS[nombre]
    assert regla.get("for") == "10m"
    assert regla.get("labels", {}).get("slo") == slo
    # La que emite la API: sobre otra métrica no podría dispararse nunca.
    assert "http_request_duration_seconds_bucket" in regla["expr"]
    assert "histogram_quantile" in regla["expr"]


def test_la_superficie_publica_se_filtra_por_handler() -> None:
    """Sin el filtro sería una copia de `ApiLatencyP99High` con otro umbral."""
    assert "/api/v1/publico" in _expr("PublicSurfaceSlow")


# ── Lectura: un proceso que da 500 a todo sigue sirviendo `/metrics` con `up` a 1 ──


def test_api_error_rate_high_mira_los_5xx_del_trafico_real() -> None:
    regla, expr = _REGLAS["ApiErrorRateHigh"], _expr("ApiErrorRateHigh")

    assert 'http_requests_total{status=~"5.."}' in expr
    assert "clamp_min" in expr, "sin clamp_min alertaría con tráfico ~0"
    assert "> 0.05" in expr
    assert regla["for"] == "5m"
    assert regla["labels"]["severity"] == "critical"
    assert regla["annotations"].get("description")


def test_pg_read_latency_high_observa_el_histograma_de_lectura() -> None:
    regla, expr = _REGLAS["PgReadLatencyHigh"], _expr("PgReadLatencyHigh")

    assert "db_read_duration_seconds_bucket" in expr
    assert "histogram_quantile(0.99" in expr
    assert "> 5.0" in expr
    assert regla["for"] == "10m"
    assert regla["labels"]["severity"] == "warning"
    assert regla["annotations"].get("description")


# ── Outbox y MCP ────────────────────────────────────────────────────────────


def test_la_cola_de_eventos_alerta_con_el_umbral_del_codigo() -> None:
    """El umbral vive en dos sitios: si solo cambia uno, la alerta miente."""
    match = re.fullmatch(r"domain_events_pending > (\d+)", _expr("DomainEventsBacklogHigh"))
    assert match, f"expr inesperada: {_expr('DomainEventsBacklogHigh')!r}"
    assert int(match.group(1)) == UMBRAL_PENDIENTES_ALERTA
    assert _REGLAS["DomainEventsBacklogHigh"].get("for") == "1h"


def test_existen_las_alertas_del_mcp_y_su_scrape_en_render() -> None:
    assert {"McpDown", "McpErrorRateHigh", "McpPoolSaturated"} <= _REGLAS.keys()
    jobs = {j["job_name"]: j for j in _leer("prometheus.render.yml")["scrape_configs"]}
    assert jobs["tenderflow-mcp"]["metrics_path"] == "/metrics"
