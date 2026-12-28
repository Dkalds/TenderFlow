from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from config import settings
from scheduler import anomaly_alerts as mod


@pytest.mark.parametrize(
    ("importe", "historico", "avisos"),
    [
        pytest.param(10_000_000.0, (100_000.0, 10_000.0), 1, id="alto"),
        pytest.param(110_000.0, (100_000.0, 10_000.0), 0, id="bajo-el-umbral-de-120k"),
        pytest.param(999_999.0, (0.0, 0.0), 0, id="sin-muestras-suficientes"),
        pytest.param(None, (100_000.0, 10_000.0), 0, id="sin-importe"),
    ],
)
def test_importe_anomalo(monkeypatch, importe, historico, avisos):
    monkeypatch.setattr(mod, "_query_historico_organo", lambda _organo: historico)
    lic = {"titulo": "Sistema SAP test", "organo_contratacion": "Org A", "importe": importe}
    alertas = mod.check_importe_anomalo([lic], sigma=2.0)
    assert len(alertas) == avisos
    assert all("Importe anómalo" in a for a in alertas)


@pytest.mark.parametrize(
    ("licitado", "adjudicado", "bajas"),
    [
        pytest.param(1_000_000.0, 100_000.0, ["Baja: 90.0%"], id="alta"),
        pytest.param(1_000_000.0, 200_000.0, ["Baja: 80.0%"], id="justo-en-el-umbral"),
        pytest.param(1_000_000.0, 800_000.0, [], id="normal"),
        pytest.param(0.0, 0.0, [], id="importe-cero"),
    ],
)
def test_baja_temeraria(licitado, adjudicado, bajas):
    adj = {"importe_licitacion": licitado, "importe_adjudicado": adjudicado}
    alertas = mod.check_baja_temeraria([adj], threshold_pct=80.0)
    assert len(alertas) == len(bajas)
    assert all(baja in a for baja, a in zip(bajas, alertas, strict=True))


@pytest.mark.parametrize(
    ("ultimos_30d", "hoy", "avisos"),
    [(300, 50, 1), (300, 15, 0), (0, 50, 0)],
    ids=["spike", "normal", "sin-historial"],
)
def test_spike_de_publicaciones(monkeypatch, ultimos_30d, hoy, avisos):
    volumen = {30: ultimos_30d, 1: hoy}
    monkeypatch.setattr(mod.monitorizacion, "publicadas_en_los_ultimos_dias", volumen.get)
    assert len(mod.check_spike_publicaciones(factor=3.0)) == avisos


@pytest.mark.parametrize(
    ("activo", "spikes", "detectadas"),
    [(False, ["spike!"], 0), (True, [], 0), (True, ["spike!"], 1)],
    ids=["desactivado", "sin-anomalias", "avisa"],
)
def test_run_anomaly_checks(monkeypatch, activo, spikes, detectadas):
    notify = MagicMock()
    monkeypatch.setattr(settings, "ANOMALY_ALERT_ENABLED", activo)
    monkeypatch.setattr(mod.monitorizacion, "licitaciones_ultimas_24h", list)
    monkeypatch.setattr(mod.monitorizacion, "adjudicaciones_ultimas_24h", list)
    monkeypatch.setattr(mod, "check_spike_publicaciones", lambda _factor: spikes)
    monkeypatch.setattr(mod, "notify", notify)
    assert mod.run_anomaly_checks() == detectadas
    assert notify.call_count == detectadas
