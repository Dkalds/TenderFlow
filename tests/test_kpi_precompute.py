"""Tests del pre-cálculo de KPIs: el job de ``scheduler/`` y su SQL en ``db/``.

``run_kpi_precompute`` se importa del job; el cálculo, el reemplazo del snapshot
y las lecturas, de ``db.kpi_precompute``, que es donde viven y donde hay que
parchearlas.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# compute_all_kpis (db/kpi_precompute.py)
# ---------------------------------------------------------------------------


def test_compute_all_kpis_returns_expected_metrics(tmp_db):
    """compute_all_kpis devuelve al menos los KPIs globales básicos."""
    db_mod, _ = tmp_db

    from db.kpi_precompute import compute_all_kpis

    with db_mod.connect() as c:
        snapshots = compute_all_kpis(c)

    metricas = {s["metrica"] for s in snapshots}
    assert {
        "ov_kpis",
        "ov_adj_indicadores",
        "ov_tasa_anulacion",
        "ov_importe_p75",
        "ov_total_activas",
        "meta_cpv_values",
    } <= metricas


def test_compute_all_kpis_all_have_computed_at(tmp_db):
    """Todos los snapshots tienen el campo computed_at."""
    db_mod, _ = tmp_db

    from db.kpi_precompute import compute_all_kpis

    with db_mod.connect() as c:
        snapshots = compute_all_kpis(c)

    for s in snapshots:
        assert "computed_at" in s, f"Snapshot sin computed_at: {s}"


def _total(snapshots) -> int:
    fila = next(s for s in snapshots if s["metrica"] == "ov_kpis" and s["dimension"] == "global")
    return json.loads(fila["valor_text"])["total"]


def test_compute_all_kpis_empty_db_returns_zeros(tmp_db):
    """Con BD vacía, el total es 0."""
    db_mod, _ = tmp_db

    from db.kpi_precompute import compute_all_kpis

    with db_mod.connect() as c:
        snapshots = compute_all_kpis(c)

    assert _total(snapshots) == 0


def test_compute_all_kpis_with_data(tmp_db):
    """Con datos en BD, el total refleja el count real."""
    from db.database import Licitacion

    db_mod, _ = tmp_db
    db_mod.upsert_licitaciones(
        [
            Licitacion(id_externo="KPI-001", titulo="SAP ERP Andalucía"),
            Licitacion(id_externo="KPI-002", titulo="SAP BW Madrid"),
        ]
    )

    from db.kpi_precompute import compute_all_kpis

    with db_mod.connect() as c:
        snapshots = compute_all_kpis(c)

    assert _total(snapshots) == 2


# ---------------------------------------------------------------------------
# persist_snapshots (db/kpi_precompute.py)
# ---------------------------------------------------------------------------


def test_persist_snapshots_batch_inserts_all_rows(tmp_db):
    """executemany persiste todas las filas del batch (count == len)."""
    db_mod, _ = tmp_db

    from db.kpi_precompute import persist_snapshots

    snapshots = [
        {
            "metrica": f"m{i}",
            "dimension": "global",
            "valor": i,
            "valor_text": None,
            "computed_at": "2024-01-01T00:00:00",
        }
        for i in range(5)
    ]

    with db_mod.connect() as c:
        n = persist_snapshots(c, snapshots)
        row = c.execute("SELECT COUNT(*) FROM kpi_snapshots").fetchone()

    assert n == 5
    assert row[0] == 5


def test_persist_snapshots_empty_returns_zero(tmp_db):
    """Lista vacía: 0 filas, no inserta nada (pero limpia las previas)."""
    db_mod, _ = tmp_db

    from db.kpi_precompute import persist_snapshots

    previa = {"metrica": "m", "dimension": "global", "valor": 1, "computed_at": "2024-01-01"}
    with db_mod.connect() as c:
        assert persist_snapshots(c, [previa]) == 1
        n = persist_snapshots(c, [])
        row = c.execute("SELECT COUNT(*) FROM kpi_snapshots").fetchone()

    assert n == 0
    assert row[0] == 0


# ---------------------------------------------------------------------------
# run_kpi_precompute (integración)
# ---------------------------------------------------------------------------


def test_run_kpi_precompute_returns_summary(tmp_db):
    """run_kpi_precompute devuelve dict con n_metricas y elapsed_ms."""
    _db_mod, _ = tmp_db

    from scheduler.kpi_precompute import run_kpi_precompute

    result = run_kpi_precompute()

    assert "n_metricas" in result
    assert result["n_metricas"] > 0
    assert "elapsed_ms" in result
    assert result["elapsed_ms"] >= 0


# ---------------------------------------------------------------------------
# get_all_latest
# ---------------------------------------------------------------------------


def test_get_all_latest_empty_db_returns_empty_dict(tmp_db):
    """Sin snapshots, get_all_latest devuelve dict vacío."""
    _, _ = tmp_db

    from db.kpi_precompute import get_all_latest

    result = get_all_latest()
    assert result == {}


def test_get_all_latest_deserializa_el_json(tmp_db):
    """Una métrica guardada como JSON vuelve como lista, no como texto."""
    _, _ = tmp_db

    from db.kpi_precompute import get_all_latest
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    result = get_all_latest()

    assert isinstance(result.get("meta_cpv_values"), list)


class TestGetAllLatest:
    @patch("db.database.connect")
    def test_with_data(self, mock_connect: MagicMock) -> None:
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = ("2024-01-01",)
        mock_conn.execute.return_value.fetchall.return_value = [
            ("total", "global", 42, None),
            ("by_ccaa", "madrid", None, '{"n":10}'),
            ("bad_json", "global", None, "NOT JSON"),
        ]
        mock_connect.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_connect.return_value.__exit__ = MagicMock(return_value=False)

        from db.kpi_precompute import get_all_latest

        result = get_all_latest()
        assert result["_computed_at"] == "2024-01-01"
        assert result["total"] == 42
        assert result["by_ccaa__madrid"] == {"n": 10}
        assert result["bad_json"] == "NOT JSON"
