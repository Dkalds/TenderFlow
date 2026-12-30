"""services/analytics/compare: dos periodos agregados en SQL (ADR-023) y sus deltas."""

from __future__ import annotations

from datetime import date

from services.analytics.compare import CompareFilters, _pct_delta, get_compare_periods
from tests.analitica_comun import sembrar


def _sembrar() -> None:
    sembrar(
        {
            "id_externo": "L1",
            "organo_contratacion": "ORG A",
            "importe": 100_000.0,
            "fecha_publicacion": "2025-01-10",
            "ccaa": "Madrid",
        },
        {
            "id_externo": "L2",
            "organo_contratacion": "ORG B",
            "importe": 200_000.0,
            "fecha_publicacion": "2025-01-20",
            "ccaa": "Cataluña",
        },
        {
            "id_externo": "L3",
            "organo_contratacion": "ORG A",
            "importe": 150_000.0,
            "fecha_publicacion": "2025-02-15",
            "ccaa": "Madrid",
        },
        tecnologia="SAP",
    )


def _filters(**overrides) -> CompareFilters:
    """A = enero (L1 y L2), B = febrero (L3)."""
    base = {
        "range_a_desde": date(2025, 1, 1),
        "range_a_hasta": date(2025, 1, 31),
        "range_b_desde": date(2025, 2, 1),
        "range_b_hasta": date(2025, 2, 28),
    }
    return CompareFilters(**{**base, **overrides})


def test_compare_periodos_y_deltas(tmp_db):
    _sembrar()

    result = get_compare_periods(_filters())

    assert result.period_a.total == 2
    assert result.period_a.importe_total == 300_000.0
    assert result.period_a.importe_medio == 150_000.0
    assert result.period_a.organos == 2
    assert result.period_b.total == 1
    assert result.period_b.importe_total == 150_000.0
    assert result.deltas.total_pct == -50.0
    assert result.deltas.importe_total_pct == -50.0
    assert result.deltas.importe_medio_pct == 0.0
    assert result.deltas.organos_pct == -50.0


def test_compare_filtro_ccaa(tmp_db):
    _sembrar()

    result = get_compare_periods(_filters(ccaa="Madrid"))

    assert result.period_a.total == 1
    assert result.period_a.importe_total == 100_000.0
    assert result.period_b.total == 1


def test_compare_sin_datos_no_divide_por_cero(tmp_db):
    vacio = get_compare_periods(_filters())
    assert (vacio.period_a.total, vacio.period_b.total, vacio.deltas.total_pct) == (0, 0, 0.0)

    _sembrar()
    result = get_compare_periods(
        _filters(range_a_desde=date(2020, 1, 1), range_a_hasta=date(2020, 1, 31))
    )

    assert (result.period_a.total, result.period_b.total) == (0, 1)
    assert result.deltas.total_pct == 0.0
    assert result.deltas.importe_total_pct == 0.0


def test_pct_delta_negativo_con_base_negativa():
    """La base negativa usa abs() para que el signo del delta sea el del cambio."""
    assert _pct_delta(-100.0, -50.0) == 50.0
    assert _pct_delta(0.0, 10.0) == 0.0
