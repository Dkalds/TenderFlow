"""Las métricas de producto usan denominadores de outcome explícitos."""

from typing import Any
from unittest.mock import MagicMock

import pytest

import db.repositories.product_metrics as product_metrics_repo
from db.repositories.product_metrics import ProductMetricsRepository
from services.product_metrics import build_product_status


def _fila(**campos: Any) -> dict[str, Any]:
    """Una fila del informe; sin campos, la de una organización sin pursuits."""
    vacia = dict.fromkeys(
        ("id", "outcome", "submitted_at", "awarded_amount_eur", "identified_at", "decision_at")
    )
    return {"organization_id": 7, "organization_name": "Equipo", **vacia, **campos}


def test_product_status_uses_resolved_outcomes_for_win_rate():
    totales = build_product_status(
        [
            _fila(
                id=1,
                outcome="won",
                submitted_at="2026-07-01T00:00:00+00:00",
                awarded_amount_eur=120_000,
                identified_at="2026-06-29T00:00:00+00:00",
                decision_at="2026-06-30T00:00:00+00:00",
            ),
            _fila(id=2, outcome="pending", identified_at="2026-07-02T00:00:00+00:00"),
        ]
    ).totals

    assert totales.pursuits_identified == 2
    assert totales.win_rate == 1.0
    assert totales.awarded_amount_eur == 120_000
    assert totales.median_decision_time_hours == 24


def test_lo_que_no_gano_nadie_no_baja_la_tasa_de_exito():
    """Desierto o anulado se cierra como perdida, pero no la ganó otro."""
    cierres = [("won", None), ("lost", "precio"), ("lost", "desierto_o_anulado")]
    abierta = "2026-06-29T00:00:00+00:00"
    result = build_product_status(
        [
            _fila(id=i, outcome=outcome, outcome_reason_code=motivo, identified_at=abierta)
            for i, (outcome, motivo) in enumerate(cierres, start=1)
        ]
    )
    assert result.totals.win_rate == 0.5


@pytest.mark.parametrize(
    ("periodo", "on"),
    [
        (
            {"period_from": "2026-04-01", "period_to": "2026-07-01"},
            "p.organization_id = o.id AND p.identified_at >= %s AND p.identified_at < %s",
        ),
        ({"period_from": "2026-04-01"}, "p.organization_id = o.id AND p.identified_at >= %s"),
        ({}, "p.organization_id = o.id"),
    ],
    ids=["cerrado", "abierto", "sin_periodo"],
)
def test_pursuit_rows_pone_el_periodo_en_el_on_y_no_en_el_where(monkeypatch, periodo, on):
    """En el ``WHERE``, el LEFT JOIN perdería a la organización que no abrió ningún pursuit.

    Se mira la consulta emitida y no Postgres para que corra también en la suite sin BD.
    """
    conexion = MagicMock()
    conexion.execute.return_value.description = [("id",)]
    conexion.execute.return_value.fetchall.return_value = []
    abrir = MagicMock()
    abrir.return_value.__enter__.return_value = conexion
    monkeypatch.setattr(product_metrics_repo, "connect_read", abrir)

    ProductMetricsRepository().pursuit_rows(**periodo)

    (sql, params) = conexion.execute.call_args.args
    assert "WHERE" not in sql.upper()
    assert sql.split(" ON ", 1)[1].split(" ORDER BY ", 1)[0].strip() == on
    assert params == tuple(periodo.values())


def test_product_status_cuenta_a_cero_la_organizacion_sin_pursuits():
    """La fila sin match del LEFT JOIN: todo NULL salvo la organización."""
    result = build_product_status([_fila()], period_from="2026-04-01", period_to="2026-07-01")

    (inactivo,) = result.organizations
    assert inactivo.organization_name == "Equipo"
    assert inactivo.pursuits_identified == 0
    assert inactivo.pursuits_submitted == 0
    assert inactivo.awarded_amount_eur == 0
    # Sin resueltos no hay tasa: un 0.0 diría "pierde siempre".
    assert inactivo.win_rate is None
    assert inactivo.median_decision_time_hours is None
