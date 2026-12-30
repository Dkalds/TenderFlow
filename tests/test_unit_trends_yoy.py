"""La variación interanual de Tendencias no se inventa un «+0 %» ni se infla."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.aggregates import LicitacionesFilters
from services.analytics import trends


def _con_ventanas(monkeypatch: pytest.MonkeyPatch, **vals: float) -> list[Any]:
    llamadas: list[Any] = []

    def falso(filtros: LicitacionesFilters, **kwargs: str) -> dict[str, Any]:
        llamadas.append(filtros)
        ceros = {"cnt_cur": 0.0, "cnt_prev": 0.0, "imp_cur": 0.0, "imp_prev": 0.0}
        return {**ceros, "fuentes": ["placsp"], **vals}

    monkeypatch.setattr(trends._repo, "trends_yoy", falso)
    return llamadas


@pytest.mark.parametrize(
    ("filtros", "ventanas", "esperado"),
    [
        ({}, {"cnt_cur": 10.0, "imp_cur": 500.0}, (None, None, [])),
        (
            {},
            {"cnt_cur": 15.0, "cnt_prev": 10.0, "imp_cur": 50.0, "imp_prev": 100.0},
            (50.0, -50.0, ["placsp"]),
        ),
        # Con el rango acabado hace meses, la ventana actual sale vacía: no es un -100 %.
        (
            {"fecha_hasta": "2025-06-30"},
            {"cnt_prev": 10.0, "imp_prev": 100.0},
            (None, None, []),
        ),
    ],
    ids=["sin_ano_previo", "con_ano_previo", "fecha_hasta_en_el_pasado"],
)
def test_la_variacion_sale_solo_con_las_dos_ventanas(
    monkeypatch: pytest.MonkeyPatch,
    filtros: dict[str, Any],
    ventanas: dict[str, float],
    esperado: tuple[Any, ...],
) -> None:
    _con_ventanas(monkeypatch, **ventanas)
    assert trends._yoy_from_repo(LicitacionesFilters(**filtros)) == esperado


@pytest.mark.parametrize(
    "filtros",
    [
        LicitacionesFilters(fecha_desde="2099-01-01"),
        # Lo de hace un año ya no está en plazo: medirían la edad, no el mercado.
        LicitacionesFilters(estado="PUB"),
        LicitacionesFilters(solo_abiertas=True),
    ],
    ids=["fecha_desde", "estado", "solo_abiertas"],
)
def test_un_ambito_que_corta_el_ano_previo_no_compara(
    monkeypatch: pytest.MonkeyPatch, filtros: LicitacionesFilters
) -> None:
    llamadas = _con_ventanas(monkeypatch, cnt_cur=15.0, cnt_prev=10.0)
    assert trends._yoy_from_repo(filtros) == (None, None, [])
    assert llamadas == []


def test_la_respuesta_conserva_yoy_y_da_la_variacion_aparte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`yoy_*` sigue siendo `number` (cambiarle el tipo rompe el contrato); el nulo va aparte."""
    _con_ventanas(monkeypatch, cnt_cur=10.0, imp_cur=500.0)
    for serie in ("trends_daily", "trends_heatmap", "trends_histogram"):
        monkeypatch.setattr(trends._repo, serie, lambda f: [])

    resultado = trends.get_trends(trends.TrendsFilters())

    assert (resultado.yoy_count, resultado.yoy_importe) == (0.0, 0.0)
    assert (resultado.variacion_licitaciones, resultado.variacion_importe) == (None, None)
