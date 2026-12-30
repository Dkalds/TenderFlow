"""Loaders de señales de scoring y su caché, sin BD.

El SQL se ejercita en ``tests/test_scoring_signals_db.py``; aquí, lo que lo
envuelve: qué población es la referencia de ``importe``, qué pasa cuando la
consulta revienta y que el agregado caro no se pague una vez por request.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

import services.analytics.scoring_signals as sig_mod
from services._data_cache import _DEFAULT_TTL, _DEGRADED_TTL, SignalAwareCache
from services.analytics.scoring_signals import (
    SIGNAL_ERROR,
    SIGNAL_OK,
    SIGNAL_VACIA,
    CompetenciaStats,
    ImportePercentiles,
    load_competencia_stats,
    load_importe_percentiles,
)
from shared.dates import hace_meses

# Forma de ``AggregateRepository.competencia_ofertas_por_cpv4``: filas y media global.
_AGREGADO = ([{"cpv4": "7220", "media_ofertas": 4.5}, {"cpv4": "3020", "media_ofertas": 2.0}], 3.1)


@pytest.fixture(autouse=True)
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio doblado y ningún precálculo: el camino en vivo."""
    monkeypatch.setattr(sig_mod, "read_competencia_snapshot", lambda: None)
    monkeypatch.setattr(sig_mod, "read_plazos_vivos_snapshot", lambda: None)
    doble = MagicMock()
    monkeypatch.setattr(sig_mod, "_repo", doble)
    return doble


def test_percentiles_del_snapshot_no_cuentan_los_importes_a_cero():
    """Un 0 es «no informado», igual que en ``importe_percentiles_universo``."""
    vivos = [("2026-09-01", 0.0), ("2026-09-01", None), ("2026-09-01", 100.0)]

    assert sig_mod._percentiles_de(vivos, "2026-08-12") == (100.0, 100.0, 1)


@pytest.mark.parametrize(
    ("universo", "tabla_entera", "esperado"),
    [
        pytest.param(
            (10_000.0, 500_000.0, 1_643),
            (1.0, 9.0),
            ImportePercentiles(p10=10_000.0, p90=500_000.0, fuente="universo_vivo"),
            id="con muestra, el mercado abierto",
        ),
        pytest.param(
            (1.0, 2.0, 7),
            (5_000.0, 900_000.0),
            ImportePercentiles(p10=5_000.0, p90=900_000.0, fuente="global"),
            id="menos de 50 importes vivos, el global",
        ),
        pytest.param(
            (0.0, 0.0, 0),
            (0.0, 0.0),
            ImportePercentiles(p10=0.0, p90=0.0, fuente="sin_datos"),
            id="global degenerado, sin datos",
        ),
    ],
)
def test_de_que_poblacion_salen_los_percentiles(repo, universo, tabla_entera, esperado):
    repo.importe_percentiles_universo.return_value = universo
    repo.importe_percentiles.return_value = tabla_entera

    assert load_importe_percentiles() == esperado
    load_importe_percentiles()
    repo.importe_percentiles_universo.assert_called_once()  # cacheados


def test_percentiles_degradan_sin_crash_si_la_query_falla(repo):
    repo.importe_percentiles_universo.side_effect = RuntimeError("boom")

    assert load_importe_percentiles().fuente == "sin_datos"


@pytest.mark.parametrize(
    ("agregado", "esperado", "ttl"),
    [
        pytest.param(
            {"return_value": _AGREGADO},
            CompetenciaStats({"7220": 4.5, "3020": 2.0}, 3.1, SIGNAL_OK),
            _DEFAULT_TTL,
            id="con historia",
        ),
        # Sin historia es un hecho estable del dato: reintentarlo sería pagar la
        # consulta cara para volver a descubrir lo mismo.
        pytest.param(
            {"return_value": ([], None)},
            CompetenciaStats({}, None, SIGNAL_VACIA),
            _DEFAULT_TTL,
            id="sin historia",
        ),
        # Un incidente transitorio no puede congelar la señal diez minutos.
        pytest.param(
            {"side_effect": RuntimeError("statement timeout")},
            CompetenciaStats({}, None, SIGNAL_ERROR),
            _DEGRADED_TTL,
            id="la consulta falla",
        ),
    ],
)
def test_el_agregado_de_competencia_se_pide_una_vez_y_su_ttl_depende_del_estado(
    repo, agregado, esperado, ttl
):
    repo.competencia_ofertas_por_cpv4.configure_mock(**agregado)

    assert [load_competencia_stats() for _ in range(5)] == [esperado] * 5
    repo.competencia_ofertas_por_cpv4.assert_called_once()
    assert sig_mod._competencia_cache._effective_ttl == ttl


def test_la_senal_de_ingesta_invalida_el_agregado(repo, monkeypatch):
    """Sin esto el Radar enseñaría un mercado congelado que parece vivo."""
    reloj = {"ts": 100.0}
    monkeypatch.setattr("services._data_cache.get_signal_timestamp", lambda: reloj["ts"])
    repo.competencia_ofertas_por_cpv4.return_value = _AGREGADO

    load_competencia_stats()
    load_competencia_stats()
    assert repo.competencia_ofertas_por_cpv4.call_count == 1

    reloj["ts"] = 200.0
    load_competencia_stats()
    assert repo.competencia_ofertas_por_cpv4.call_count == 2


def test_el_valor_degradado_se_sirve_pero_se_reintenta():
    """``SignalAwareCache.get(degraded=...)`` con ``degraded_ttl=0``, sin depender del reloj."""
    loader = MagicMock(side_effect=["error", "error", "ok"])
    cache: SignalAwareCache[str] = SignalAwareCache(ttl=600.0)

    leidos = [
        cache.get(loader, degraded=lambda v: v == "error", degraded_ttl=0.0) for _ in range(4)
    ]

    # Ya recuperado, el valor sano sí se retiene: el loader no corre una cuarta vez.
    assert leidos == ["error", "error", "ok", "ok"]
    assert loader.call_count == 3


@pytest.mark.parametrize(
    ("meses", "ahora", "esperado"),
    [
        # Dos años exactos, no 720 días.
        (24, datetime(2026, 8, 12, 10, 30, tzinfo=UTC), datetime(2024, 8, 12, 10, 30, tzinfo=UTC)),
        # El último día de febrero, no un 31 inexistente.
        (1, datetime(2026, 3, 31, tzinfo=UTC), datetime(2026, 2, 28, tzinfo=UTC)),
    ],
)
def test_hace_meses_cuenta_meses_de_calendario(meses, ahora, esperado):
    assert hace_meses(meses, ahora=ahora) == esperado
