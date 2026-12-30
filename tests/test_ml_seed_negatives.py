"""Tests de seed_negatives: distribución temporal de negativos (anti-leakage)."""

from __future__ import annotations

import pytest

import scraper.seed_negatives as mt


@pytest.mark.parametrize(
    ("argumentos", "meses"),
    [
        # Hacia atrás desde el base, incluido, con el cupo repartido.
        (
            {"month": 3, "max_negatives": 300, "spread_months": 3},
            [(2025, 3, 100), (2025, 2, 100), (2025, 1, 100)],
        ),
        (
            {"month": 1, "max_negatives": 300, "spread_months": 3},
            [(2025, 1, 100), (2024, 12, 100), (2024, 11, 100)],
        ),
        ({"month": 3, "max_negatives": 500}, [(2025, 3, 500)]),
    ],
    ids=["tres meses", "cruza el año", "un mes por defecto"],
)
def test_seed_negatives_reparte_el_cupo_por_meses(monkeypatch, argumentos, meses) -> None:
    calls: list[tuple[int, int, int]] = []

    def fake_collect(year, month, limit, *, include_ti):
        calls.append((year, month, limit))
        return [], 0, 0

    monkeypatch.setattr(mt, "_collect_negatives_from_month", fake_collect)
    monkeypatch.setattr("db.database.init_db", lambda: None)

    result = mt.seed_negatives(year=2025, **argumentos)

    assert calls == meses
    assert result["inserted"] == 0
