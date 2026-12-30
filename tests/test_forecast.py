"""Tests para dashboard/forecast.py — cálculos de fecha y duración."""

from __future__ import annotations

import pandas as pd
import pytest

from services.analytics.forecast import (
    MODELO_LINEAL,
    build_forecast_df,
    forecast_volume_from_monthly,
)

# ─── build_forecast_df ───────────────────────────────────────────────────────


def _lic_df(n: int = 3, tipo: str = "Mantenimiento") -> pd.DataFrame:
    """DataFrame mínimo de licitaciones para build_forecast_df."""
    now = pd.Timestamp("2024-06-01")
    return pd.DataFrame(
        {
            "id_externo": [f"lic-{i}" for i in range(n)],
            "titulo": [f"Contrato {i}" for i in range(n)],
            "tipo_proyecto": [tipo] * n,
            "fecha_publicacion": [(now - pd.Timedelta(days=i * 30)).isoformat() for i in range(n)],
            "importe": [50_000.0 * (i + 1) for i in range(n)],
            "duracion_valor": [24.0, 12.0, 36.0][:n],
            "duracion_unidad": ["MON", "MON", "MON"][:n],
            "fecha_inicio": [None] * n,
            "fecha_fin": [None] * n,
        }
    )


class TestBuildForecastDf:
    def test_empty_licitaciones_returns_empty(self):
        result = build_forecast_df(pd.DataFrame(), pd.DataFrame())
        assert result.empty

    def test_filters_mantenimiento_by_default(self):
        df = _lic_df(3, tipo="Desarrollo")
        result = build_forecast_df(df, pd.DataFrame())
        assert result.empty

    def test_no_filter_when_solo_mantenimiento_false(self):
        df = _lic_df(3, tipo="Desarrollo")
        result = build_forecast_df(df, pd.DataFrame(), solo_mantenimiento=False)
        assert not result.empty

    def test_sorted_by_fecha_fin_estimada(self):
        lic = _lic_df(3).assign(fecha_fin=["2027-06-01", "2027-01-01", "2028-01-01"])
        # Adjudicada sin importe publicado: su baja no se conoce, y no es del 100 %.
        adj = pd.DataFrame(
            {
                "licitacion_id": ["lic-1"],
                "fecha_adjudicacion": ["2024-03-01"],
                "importe_adjudicado": [float("nan")],
                "n_ofertas_recibidas": [3],
                "nombre": ["Empresa X"],
            }
        )

        result = build_forecast_df(lic, adj)

        assert list(result["id_externo"]) == ["lic-1", "lic-0", "lic-2"]
        primera = result.iloc[0]
        assert primera["fecha_fin_estimada"] == pd.Timestamp("2027-01-01")
        assert primera["relicit_inicio"] == pd.Timestamp("2026-07-01")
        assert pd.isna(primera["baja_pct"])


def test_sin_holt_winters_se_proyecta_la_recta_y_se_dice(monkeypatch: pytest.MonkeyPatch) -> None:
    """La recta sigue donde acaba la serie, y ``modelo`` dice que no es Holt-Winters."""

    def _falla(*_args: object, **_kwargs: object) -> None:
        raise ValueError("no converge")

    monkeypatch.setattr("statsmodels.tsa.holtwinters.ExponentialSmoothing", _falla)
    hist = pd.DataFrame(
        {
            "mes": pd.date_range("2025-01-01", periods=5, freq="MS"),
            "valor": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    )

    result = forecast_volume_from_monthly(hist, months_ahead=3)

    proyeccion = result[result["tipo"] == "forecast"]
    assert set(result["modelo"]) == {MODELO_LINEAL}
    assert list(proyeccion["valor"]) == pytest.approx([6.0, 7.0, 8.0])
    assert [m.strftime("%Y-%m") for m in proyeccion["mes"]] == ["2025-06", "2025-07", "2025-08"]
