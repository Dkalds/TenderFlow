"""Tendencias por CPV: ``services.analytics.trends_cpv``."""

from __future__ import annotations

from datetime import date

import pytest

from services.analytics.trends_cpv import TrendsCpvFilters, get_trends_cpv
from services.classification import CPV_NAMES
from tests.analitica_comun import sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture()
def dataset(tmp_db) -> None:
    campos = ("id_externo", "cpv", "importe", "fecha_publicacion")
    filas = (
        ("L1", "72000000", 100_000.0, "2025-01-10"),
        ("L2", "72000000", 200_000.0, "2025-02-05"),
        ("L3", "48000000", 50_000.0, "2025-01-15"),
        ("SIN-CPV", None, 999_000.0, "2025-01-20"),
    )
    sembrar(*(dict(zip(campos, fila, strict=True)) for fila in filas))


@pytest.mark.usefixtures("dataset")
def test_ranking_por_importe_y_series_mensuales():
    result = get_trends_cpv(TrendsCpvFilters())

    assert [(r.cpv, r.importe_total, r.count) for r in result.top_cpv_by_importe] == [
        ("72000000", 300_000.0, 2),
        ("48000000", 50_000.0, 1),
    ]
    assert result.summary.total_cpvs == 2
    assert result.summary.periodo_inicio == "2025-01"
    assert result.summary.periodo_fin == "2025-02"

    series = {s.cpv: s.series for s in result.series_by_cpv}
    assert [(p.period, p.count, p.importe) for p in series["72000000"]] == [
        ("2025-01", 1, 100_000.0),
        ("2025-02", 1, 200_000.0),
    ]


@pytest.mark.usefixtures("dataset")
def test_top_n_limita_ranking_y_series_pero_no_el_total():
    result = get_trends_cpv(TrendsCpvFilters(top_n=1))

    assert [r.cpv for r in result.top_cpv_by_importe] == ["72000000"]
    assert [s.cpv for s in result.series_by_cpv] == ["72000000"]
    assert result.summary.total_cpvs == 2


@pytest.mark.usefixtures("dataset")
def test_filtro_cpv_exacto():
    result = get_trends_cpv(TrendsCpvFilters(cpv="48000000"))

    assert [r.cpv for r in result.top_cpv_by_importe] == ["48000000"]
    assert result.summary.total_cpvs == 1


@pytest.mark.usefixtures("dataset")
def test_filtro_fechas():
    result = get_trends_cpv(
        TrendsCpvFilters(fecha_desde=date(2025, 2, 1), fecha_hasta=date(2025, 2, 28))
    )

    assert [(r.cpv, r.count) for r in result.top_cpv_by_importe] == [("72000000", 1)]
    assert result.summary.periodo_inicio == "2025-02"


def test_la_etiqueta_es_el_nombre_oficial_o_el_propio_codigo():
    """Nunca el nombre de la familia: presentaría un código desconocido como si fuera ella."""
    sembrar(
        *(
            {"id_externo": f"E{i}", "cpv": cpv, "importe": 1.0, "fecha_publicacion": "2025-01-10"}
            for i, cpv in enumerate(("48000000", "48000000-8", "48999999"))
        )
    )

    etiquetas = {s.cpv: s.label for s in get_trends_cpv(TrendsCpvFilters()).series_by_cpv}

    oficial = CPV_NAMES["48000000"]
    assert etiquetas == {"48000000": oficial, "48000000-8": oficial, "48999999": "48999999"}


def test_sin_licitaciones():
    result = get_trends_cpv(TrendsCpvFilters())
    assert result.series_by_cpv == []
    assert result.top_cpv_by_importe == []
    assert result.summary.total_cpvs == 0
