"""Reparto geográfico: ``by_ccaa`` y ``by_provincia``."""

from __future__ import annotations

import pytest

from services.analytics.geography import GeoFilters, get_geography
from tests.analitica_comun import sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture()
def corpus(tmp_db) -> None:
    madrid = {"ccaa": "Madrid", "provincia": "Madrid", "tecnologia": "SAP"}
    cataluna = {"ccaa": "Cataluña", "tecnologia": "Cloud"}
    sembrar(
        {**madrid, "id_externo": "L1", "importe": 100.0},
        {**madrid, "id_externo": "L2", "importe": 200.0},
        {**cataluna, "id_externo": "L3", "provincia": "Barcelona", "importe": 300.0},
        {**cataluna, "id_externo": "L4", "provincia": None, "importe": 50.0},
        fecha_publicacion="2025-01-01",
    )


@pytest.mark.usefixtures("corpus")
def test_geography_reparte_por_ccaa_y_provincia():
    res = get_geography(GeoFilters())

    ccaa = {e.ccaa: (e.count, e.importe) for e in res.by_ccaa}
    assert ccaa == {"Madrid": (2, 300.0), "Cataluña": (2, 350.0)}
    assert {e.pct for e in res.by_ccaa} == {50.0}
    assert res.concentracion_top3 == 100.0
    # La provincia nula queda fuera.
    provincias = {p.provincia: (p.count, p.importe) for p in res.by_provincia}
    assert provincias == {"Madrid": (2, 300.0), "Barcelona": (1, 300.0)}


@pytest.mark.usefixtures("corpus")
def test_el_importe_medio_solo_cuenta_las_licitaciones_con_importe():
    sembrar({"id_externo": "L5", "ccaa": "Madrid", "fecha_publicacion": "2025-01-01"})

    (madrid,) = [e for e in get_geography(GeoFilters()).by_ccaa if e.ccaa == "Madrid"]

    assert madrid.count == 3
    assert madrid.importe_medio == 150.0


@pytest.mark.usefixtures("corpus")
def test_las_provincias_respetan_los_filtros():
    res = get_geography(GeoFilters(tecnologia="SAP"))
    assert [(p.provincia, p.count) for p in res.by_provincia] == [("Madrid", 2)]


def test_geography_sin_licitaciones():
    res = get_geography(GeoFilters())
    assert res.by_ccaa == []
    assert res.ccaa_mas_activa is None
