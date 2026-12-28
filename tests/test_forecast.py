"""``build_forecast_df``: fecha de fin estimada y ventana de re-licitación."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from services.analytics.forecast import build_forecast_df

_SIN_ADJUDICACIONES = pd.DataFrame()


def _licitaciones(**columnas: Any) -> pd.DataFrame:
    """Tres contratos de 24, 12 y 36 meses, publicados con 30 días de diferencia."""
    return pd.DataFrame(
        {
            "id_externo": ["lic-0", "lic-1", "lic-2"],
            "tipo_proyecto": "Mantenimiento",
            "fecha_publicacion": ["2024-06-01", "2024-05-02", "2024-04-02"],
            "importe": [50_000.0, 100_000.0, 150_000.0],
            "duracion_valor": [24.0, 12.0, 36.0],
            "duracion_unidad": "MON",
            "fecha_inicio": None,
            "fecha_fin": None,
            **columnas,
        }
    )


def test_sin_licitaciones_no_hay_prevision():
    assert build_forecast_df(pd.DataFrame(), _SIN_ADJUDICACIONES).empty


def test_solo_mantenimiento_salvo_que_se_pida_todo():
    desarrollo = _licitaciones(tipo_proyecto="Desarrollo")
    assert build_forecast_df(desarrollo, _SIN_ADJUDICACIONES).empty
    todos = build_forecast_df(desarrollo, _SIN_ADJUDICACIONES, solo_mantenimiento=False)
    assert len(todos) == 3


def test_el_fin_sale_de_la_duracion_y_ordena_el_resultado():
    result = build_forecast_df(_licitaciones(), _SIN_ADJUDICACIONES)

    assert list(result["id_externo"]) == ["lic-1", "lic-0", "lic-2"]
    assert list(result["duracion_meses"]) == [12.0, 24.0, 36.0]
    fines = [f"{f:%Y-%m-%d}" for f in result["fecha_fin_estimada"]]
    assert fines == ["2025-05-02", "2026-06-01", "2027-04-02"]
    assert list(result["relicit_fin"]) == list(result["fecha_fin_estimada"])
    assert f"{result['relicit_inicio'].iloc[0]:%Y-%m-%d}" == "2024-11-02"
    assert result["fecha_adj_calc"].isna().all()


def test_la_adjudicacion_aporta_ganador_y_baja():
    adjudicacion = pd.DataFrame(
        {
            "licitacion_id": ["lic-0"],
            "fecha_adjudicacion": ["2024-03-01"],
            "importe_adjudicado": [45_000.0],
            "n_ofertas_recibidas": [3],
            "nombre": ["Empresa X"],
        }
    )
    result = build_forecast_df(_licitaciones(), adjudicacion).set_index("id_externo")

    assert result.loc["lic-0", "adjudicatarios"] == "Empresa X"
    assert result.loc["lic-0", "baja_pct"] == pytest.approx(10.0)
    assert pd.isna(result.loc["lic-1", "baja_pct"])


def test_estado_segun_lo_que_falta_para_el_fin():
    hoy = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    fines = [f"{hoy + pd.Timedelta(days=dias):%Y-%m-%d}" for dias in (-10, 30, 300)]
    result = build_forecast_df(_licitaciones(fecha_fin=fines), _SIN_ADJUDICACIONES)

    assert list(result["estado_forecast"]) == ["Ya vencido", "<3 meses", "6-12 meses"]
    assert list(result["dias_hasta_fin"]) == pytest.approx([-10, 30, 300], abs=1)
    meses = list(result["dias_hasta_fin"] / 30.4375)
    assert list(result["meses_hasta_fin"]) == pytest.approx(meses)
