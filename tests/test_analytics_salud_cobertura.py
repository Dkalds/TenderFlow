"""La salud competitiva no publica un porcentaje sin decir sobre cuántas filas va.

El valor viaja con su base, y una base sin medir no autoriza a afirmarlo. Sin
Postgres: aquí se fija la política de cobertura; la agregación SQL la cubre
``test_analytics_overview.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from db.repositories.aggregates import AggregateRepository
from services.analytics import overview as ov
from shared.dto import CoberturaMetricaDTO


@pytest.mark.parametrize(("base", "universo"), [(None, 170_000), (0, 0)])
def test_sin_base_medida_o_sin_corpus_no_hay_cobertura(base, universo):
    cobertura = ov._cobertura(base, universo)
    assert cobertura.base is None
    assert cobertura.cobertura_pct is None
    assert cobertura.suficiente is False


@pytest.mark.parametrize(
    ("base", "universo", "pct", "suficiente"),
    [
        # La cifra pequeña llega entera: quien la recibe puede decir cuánto de poco es.
        pytest.param(5_780, 170_000, 3.4, False, id="cobertura_baja"),
        pytest.param(4_999, 10_000, 49.99, False, id="justo_bajo_el_umbral"),
        pytest.param(5_000, 10_000, 50.0, True, id="en_el_umbral"),
    ],
)
def test_cobertura(base, universo, pct, suficiente):
    cobertura = ov._cobertura(base, universo)

    assert cobertura.base == base
    assert cobertura.universo == universo
    assert cobertura.cobertura_pct == pytest.approx(pct)
    assert cobertura.umbral_pct == ov.UMBRAL_COBERTURA_PCT
    assert cobertura.suficiente is suficiente


def test_dto_por_defecto_se_abstiene():
    assert CoberturaMetricaDTO().suficiente is False
    assert CoberturaMetricaDTO().cobertura_pct is None


# Los cuatro valores sin ninguna base, que es lo que da un agregado que no cuenta filas.
_SIN_BASES = {"hhi": 410.0, "pct_oferta_unica": 93.1, "lead_time_medio": 104.7, "pct_pyme": 0.7}


def _overview(
    monkeypatch: pytest.MonkeyPatch, indicadores: dict[str, float] | Exception
) -> ov.OverviewResult:
    """``get_overview`` sin snapshot y con un repositorio que solo varía en los indicadores."""
    repo = MagicMock(spec=AggregateRepository)
    repo.overview_kpis.return_value = {
        "total": 10,
        "importe_total": 1000.0,
        "importe_medio": 100.0,
        "organos": 3,
    }
    repo.overview_yoy_and_recent.return_value = {
        "lics_30d": 4.0,
        "lics_prev30d": 2.0,
        "importe_30d": 400.0,
    }
    repo.overview_concentracion_organos.return_value = (600.0, 1000.0)
    repo.overview_tasa_anulacion.return_value = (1, 10)
    repo.overview_por_ccaa.return_value = [{"ccaa": "A", "n": 1, "importe": 400.0}]
    repo.overview_ccaa_cubiertas.return_value = 1
    repo.overview_para_hoy.return_value = {"calientes_hoy": 1, "vencen_48h": 2, "nuevas_24h": 3}
    repo.overview_por_estado_y_embudo.return_value = ([], {"total": 10, "PUB": 10})
    repo.overview_por_mes.return_value = []
    repo.overview_top_organos.return_value = []
    if isinstance(indicadores, Exception):
        repo.overview_adjudicaciones_indicadores.side_effect = indicadores
    else:
        repo.overview_adjudicaciones_indicadores.return_value = indicadores
    monkeypatch.setattr(ov, "_repo", repo)
    monkeypatch.setattr(ov, "read_overview_snapshot_for", lambda _f, **_kw: None)
    monkeypatch.setattr(ov, "read_adj_indicadores_snapshot", lambda **_kw: None)
    return ov.get_overview(ov.OverviewFilters())


def test_sin_bases_el_valor_viaja_marcado_como_no_afirmable(monkeypatch):
    result = _overview(monkeypatch, _SIN_BASES)

    assert result.pct_oferta_unica == pytest.approx(93.1)
    assert result.cobertura_oferta_unica.suficiente is False
    assert result.cobertura_oferta_unica.cobertura_pct is None
    assert result.cobertura_pyme.suficiente is False
    assert result.cobertura_pyme.cobertura_pct is None


def test_cada_metrica_lleva_su_propia_base(monkeypatch):
    result = _overview(
        monkeypatch,
        {
            **_SIN_BASES,
            ov._K_ADJ_TOTAL: 170_000.0,
            ov._K_ADJ_CON_N_OFERTAS: 150_000.0,
            ov._K_ADJ_CON_ES_PYME: 1_190.0,
        },
    )

    assert result.cobertura_oferta_unica.base == 150_000
    assert result.cobertura_oferta_unica.universo == 170_000
    assert result.cobertura_oferta_unica.cobertura_pct == pytest.approx(88.235, abs=1e-3)
    assert result.cobertura_oferta_unica.suficiente is True
    assert result.cobertura_pyme.cobertura_pct == pytest.approx(0.7)
    assert result.cobertura_pyme.suficiente is False


def test_fallo_del_agregado_no_inventa_cobertura(monkeypatch):
    """El fallback deja ceros, pero un 0 % «con cobertura» afirmaría que no hay oferta única."""
    result = _overview(monkeypatch, RuntimeError("agregado caído"))

    assert result.pct_oferta_unica == 0.0
    assert result.cobertura_oferta_unica.suficiente is False
    assert result.cobertura_pyme.suficiente is False
