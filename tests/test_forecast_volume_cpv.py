"""Previsión de volumen: el CPV pedido, los meses vacíos y el mes en curso.

El CPV llega al repositorio, la respuesta declara el ámbito que se usó y la ruta
acota el parámetro.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest

import services.analytics.forecast_svc as f_mod
from api.routes._analytics_forecast import forecast_volume_endpoint
from services.analytics.forecast_svc import ForecastFilters, get_forecast_volume


def _serie(meses: int) -> list[dict[str, Any]]:
    """``meses`` meses seguidos desde enero de 2024."""
    return [
        {"mes": f"{2024 + i // 12}-{i % 12 + 1:02d}", "valor": 10 + i % 5} for i in range(meses)
    ]


def _hace(meses: int) -> str:
    """El mes (``AAAA-MM``) de hace ``meses``; 0 es el que está en curso."""
    hoy = datetime.now(UTC)
    ordinal = hoy.year * 12 + hoy.month - 1 - meses
    return f"{ordinal // 12:04d}-{ordinal % 12 + 1:02d}"


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(f_mod, "_repo", doble)
    return doble


@pytest.fixture()
def prever(repo: MagicMock) -> Callable[..., tuple[dict[str, float], list[str], Any]]:
    """``(histórico por mes, meses proyectados, respuesta)`` de una previsión a 3 meses."""

    def _prever(filas: list[dict[str, Any]], **filtros: Any) -> Any:
        repo.forecast_monthly.return_value = filas
        res = get_forecast_volume(ForecastFilters(months_ahead=3, **filtros))
        historico = {p.mes: p.valor for p in res.series if p.tipo == "historico"}
        return historico, [p.mes for p in res.series if p.tipo == "forecast"], res

    return _prever


@pytest.mark.parametrize("cpv", ["72267100", None])
def test_el_cpv_llega_al_repositorio_y_vuelve_en_la_respuesta(repo, prever, cpv):
    _, proyectados, res = prever(_serie(24), cpv=cpv)
    assert repo.forecast_monthly.call_args.args[0].cpv == cpv
    assert res.cpv == cpv
    assert proyectados


def test_cpv_sin_historia_devuelve_serie_vacia_con_su_ambito(prever):
    _, _, res = prever([], cpv="99999999")
    assert res.series == []
    assert res.cpv == "99999999"


@pytest.mark.parametrize(
    ("valor", "admitido"),
    [
        ("72267100", True),
        ("72267100-4", True),
        ("72", False),
        ("7226710%", False),
        ("72267100-45", False),
        ("abc", False),
        ("72267100' OR 1=1", False),
    ],
)
def test_la_ruta_solo_acepta_un_cpv_de_ocho_digitos(valor, admitido):
    parametro = inspect.signature(forecast_volume_endpoint).parameters["cpv"]
    (patron,) = [m.pattern for m in parametro.default.metadata if getattr(m, "pattern", None)]
    assert bool(re.fullmatch(patron, valor)) is admitido


def test_un_mes_sin_publicaciones_es_un_cero_y_no_desaparece(prever):
    """El GROUP BY no devuelve los meses vacíos: sin rellenar, la serie se encogía."""
    filas = [f for f in _serie(24) if f["mes"] != "2024-06"]
    historico, _, _ = prever(filas, fecha_hasta=date(2025, 12, 31))
    assert historico["2024-06"] == 0.0
    assert len(historico) == 24


def test_los_meses_vacios_finales_son_ceros_y_no_se_proyectan(prever):
    """24 meses con datos que acaban cinco antes del mes en curso."""
    historico, proyectados, _ = prever([{"mes": _hace(i), "valor": 10} for i in range(28, 4, -1)])
    assert historico[_hace(1)] == 0.0
    assert len(historico) == 28
    assert proyectados[0] == _hace(0)


def test_el_mes_en_curso_no_entra_como_ultima_observacion(prever):
    """Un mes a medias se lee como una caída y arrastra la proyección."""
    historico, proyectados, _ = prever([{"mes": _hace(i), "valor": 10} for i in range(24, -1, -1)])
    assert _hace(0) not in historico
    assert proyectados[0] == _hace(0)


def test_un_fecha_hasta_a_mitad_de_mes_deja_fuera_ese_mes(prever):
    historico, _, _ = prever(_serie(24), fecha_hasta=date(2025, 12, 15))
    assert "2025-12" not in historico
    assert "2025-11" in historico
