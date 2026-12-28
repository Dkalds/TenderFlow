"""Forecast de volumen y de re-licitación sobre licitaciones reales, con el motor sin dobles."""

from __future__ import annotations

from datetime import date

import pytest

from services.analytics.forecast import BANDA_SIGMAS, MODELO_HOLT_WINTERS, MODELO_LINEAL
from services.analytics.forecast_svc import (
    ForecastFilters,
    RetenderingFilters,
    get_forecast_volume,
    get_retendering_forecast,
)
from tests.analitica_comun import dia, sembrar, sembrar_adjudicaciones

pytestmark = pytest.mark.usefixtures("tmp_db")

# Sin `fecha_hasta`, la serie se rellena con ceros hasta el último mes cerrado
# de hoy: los tests que miden la forma del histórico la cortan donde acaban los datos.
_FIN_DATOS = date(2025, 5, 31)


def _sembrar_volumen(meses: int = 5) -> None:
    """De enero de 2025 en adelante, 1, 2, 3… licitaciones al mes; las pares, de Madrid."""
    sembrar(
        *(
            {
                "id_externo": f"L{mes}-{j}",
                "fecha_publicacion": f"2025-{mes:02d}-10",
                "ccaa": "Cataluña" if j % 2 else "Madrid",
            }
            for mes in range(1, meses + 1)
            for j in range(mes)
        ),
        importe=100_000.0,
        tecnologia="SAP",
    )


def _historico(filtros: ForecastFilters) -> list[float]:
    return [p.valor for p in get_forecast_volume(filtros).series if p.tipo == "historico"]


def test_forecast_volume_historico_mas_proyeccion():
    _sembrar_volumen()
    result = get_forecast_volume(ForecastFilters(months_ahead=3, fecha_hasta=_FIN_DATOS))

    # El discriminante viaja SIN tilde: el gráfico compara contra "historico".
    assert [p.tipo for p in result.series] == ["historico"] * 5 + ["forecast"] * 3
    historico, forecast = result.series[:5], result.series[5:]
    assert historico[0].mes == "2025-01"
    assert historico[0].valor == 1.0
    assert historico[4].valor == 5.0
    assert historico[0].lower is None
    assert forecast[0].mes == "2025-06"
    assert forecast[0].lower is not None
    assert forecast[0].valor >= 0.0

    # La banda no es un intervalo de confianza: es ±1,5 sigmas de TODA la serie, igual en
    # cada horizonte. Si algún día se ensancha, la etiqueta de la UI cambia con ella.
    assert result.modelo in {MODELO_HOLT_WINTERS, MODELO_LINEAL}
    assert result.banda_sigmas == BANDA_SIGMAS
    # `upper` no se recorta, así que upper - valor es exactamente el semiancho.
    semianchos = [p.upper - p.valor for p in forecast]
    assert semianchos == pytest.approx([semianchos[0]] * 3)


def test_forecast_volume_metric_sum():
    _sembrar_volumen()
    assert _historico(ForecastFilters(months_ahead=2, metric="sum"))[0] == 100_000.0


def test_forecast_volume_filtro_ccaa():
    _sembrar_volumen()
    # Enero tiene una fila (Madrid) y febrero dos (una de Madrid).
    assert _historico(ForecastFilters(months_ahead=2, ccaa="Madrid"))[:2] == [1.0, 1.0]


def test_forecast_volume_historico_insuficiente():
    """Con menos de 3 meses de histórico el motor devuelve la serie vacía."""
    _sembrar_volumen(meses=1)
    assert get_forecast_volume(ForecastFilters(fecha_hasta=date(2025, 1, 31))).series == []


def test_forecast_volume_dataset_vacio():
    result = get_forecast_volume(ForecastFilters())
    assert result.series == []
    assert result.modelo is None


def _sembrar_retendering() -> None:
    sembrar(
        {"id_externo": "M1", "titulo": "Mantenimiento SAP ECC", "fecha_fin": dia(60)},
        {"id_externo": "M2", "titulo": "Soporte de aplicaciones", "fecha_fin": dia(-30)},
        {"id_externo": "X1", "titulo": "Desarrollo web corporativa", "fecha_fin": dia(30)},
        # Fuera del horizonte de 365 días por defecto.
        {"id_externo": "M3", "titulo": "Mantenimiento CPD", "fecha_fin": dia(500)},
        # Sin duración ni fecha_fin no hay vencimiento que anticipar.
        {"id_externo": "SIN-FIN", "titulo": "Mantenimiento sin plazo"},
        importe=100_000.0,
        ccaa="Madrid",
        tecnologia="SAP",
        fecha_publicacion=dia(-400),
    )
    sembrar_adjudicaciones(
        {
            "licitacion_id": "M1",
            "fecha_adjudicacion": dia(-380),
            "importe_adjudicado": 80_000.0,
            "n_ofertas_recibidas": 5,
            "nombre": "EMPRESA UNO",
        }
    )


def test_retendering_buckets_horizonte_y_adjudicacion():
    _sembrar_retendering()
    result = get_retendering_forecast(RetenderingFilters())

    entradas = {e.id_externo: e for e in result.forecast_entries}
    assert set(entradas) == {"M1", "M2"}
    assert result.resumen.ya_vencido == 1
    assert result.resumen.menos_3m == 1
    assert result.resumen.mas_doce_m == 0

    m1 = entradas["M1"]
    assert m1.adjudicatarios == "EMPRESA UNO"
    assert m1.baja_pct == pytest.approx(20.0)
    assert m1.estado_forecast == "<3 meses"
    assert m1.dias_hasta_fin is not None
    assert 55 <= m1.dias_hasta_fin <= 61


def test_retendering_incluye_todos_los_tipos_sin_solo_mantenimiento():
    _sembrar_retendering()
    result = get_retendering_forecast(RetenderingFilters(solo_mantenimiento=False))
    assert "X1" in {e.id_externo for e in result.forecast_entries}


def test_retendering_dataset_vacio():
    result = get_retendering_forecast(RetenderingFilters())
    assert result.forecast_entries == []
    assert result.resumen.ya_vencido == 0
