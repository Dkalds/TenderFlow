"""Series por mes, semana y día de ``services.analytics.trends``.

La serie diaria alimenta el heatmap del Calendario: cada día es su conteo real,
no un reparto de la serie semanal (ADR-014).
"""

from __future__ import annotations

import pytest

from services.analytics.trends import TrendsFilters, get_trends
from tests.analitica_comun import sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture()
def dataset(tmp_db) -> None:
    """Dos publicaciones el mismo día, una en la misma semana y otra en otro mes."""
    madrid = {"ccaa": "Madrid", "tecnologia": "SAP", "estado": "PUB"}
    sembrar(
        {
            **madrid,
            "id_externo": "A",
            "fecha_publicacion": "2026-03-02T10:00:00+00:00",
            "importe": 100.0,
        },
        {
            **madrid,
            "id_externo": "B",
            "fecha_publicacion": "2026-03-02T18:00:00+00:00",
            "importe": 200.0,
        },
        {
            "id_externo": "C",
            "fecha_publicacion": "2026-03-04T09:00:00+00:00",
            "importe": 50.0,
            "ccaa": "Cataluña",
            "tecnologia": "ORACLE",
            "estado": "ADJ",
        },
        {
            **madrid,
            "id_externo": "D",
            "fecha_publicacion": "2026-04-10T09:00:00+00:00",
            "importe": 500.0,
        },
    )


@pytest.mark.usefixtures("dataset")
@pytest.mark.parametrize(
    ("group_by", "serie"),
    [
        ("month", [("2026-03", 3, 350.0), ("2026-04", 1, 500.0)]),
        # Semana ISO del lunes.
        ("week", [("2026-W10", 3, 350.0), ("2026-W15", 1, 500.0)]),
        ("day", [("2026-03-02", 2, 300.0), ("2026-03-04", 1, 50.0), ("2026-04-10", 1, 500.0)]),
    ],
)
def test_serie_por_granularidad(group_by, serie):
    res = get_trends(TrendsFilters(group_by=group_by))

    assert [(p.period, p.count, p.importe) for p in res.series] == serie
    # `period` cambia de formato: la respuesta dice con qué granularidad se hizo.
    assert res.group_by == group_by
    assert res.serie_truncada is False


@pytest.mark.usefixtures("dataset")
def test_heatmap_histograma_y_mes_pico():
    res = get_trends(TrendsFilters())

    celdas = {(c.row, c.col): c.value for c in res.heatmap}
    assert celdas[("2026-03", "PUB")] == 2
    assert celdas[("2026-03", "ADJ")] == 1
    assert celdas[("2026-04", "PUB")] == 1

    bins = {b.bin_label: b.count for b in res.histogram_bins}
    assert bins["0-1K"] == 4
    assert bins["1M-5M"] == 0

    assert res.mes_pico is not None
    assert (res.mes_pico.mes, res.mes_pico.importe, res.mes_pico.count) == ("2026-04", 500.0, 1)


@pytest.mark.usefixtures("dataset")
def test_los_filtros_acotan_antes_de_agrupar():
    res = get_trends(TrendsFilters(group_by="day", tecnologia="ORACLE"))
    assert [(p.period, p.count) for p in res.series] == [("2026-03-04", 1)]


def test_sin_licitaciones():
    res = get_trends(TrendsFilters(group_by="day"))
    assert res.series == []
    assert res.histogram_bins == []
    assert res.mes_pico is None
