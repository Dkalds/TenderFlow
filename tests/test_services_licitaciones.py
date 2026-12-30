"""``services/licitaciones.py`` y la paginación del repositorio, contra Postgres."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.repositories.licitaciones import LicitacionRepository
from services.licitaciones import get_licitacion_detail, load_drift_window, search_advanced
from tests.escenarios import sembrar_licitacion

_CCAA = ("Madrid", "Cataluña", "Andalucía", "Galicia", "Valencia", "Madrid")


@pytest.fixture(autouse=True)
def seis_expedientes(db):
    """``SVC-0`` a ``SVC-5``: importe y mes de publicación crecientes."""
    for i, ccaa in enumerate(_CCAA):
        sembrar_licitacion(
            f"SVC-{i}",
            f"Sistema SAP módulo {i}",
            importe=100_000.0 * (i + 1),
            fecha_publicacion=f"2024-0{i + 1}-15",
            tecnologia="SAP",
            ccaa=ccaa,
        )


def test_el_detalle_existe_o_es_none():
    detalle = get_licitacion_detail("SVC-0")
    assert detalle is not None
    assert detalle["id_externo"] == "SVC-0"
    assert get_licitacion_detail("NONEXISTENT-XYZ") is None


def test_list_paginated_la_segunda_pagina_no_repite_filas():
    repo = LicitacionRepository()
    primera, total = repo.list_paginated(limit=3, offset=0)
    segunda, _ = repo.list_paginated(limit=3, offset=3)

    assert total == 6
    assert len(primera) == len(segunda) == 3
    assert len({fila["id_externo"] for fila in [*primera, *segunda]}) == 6


@pytest.mark.parametrize(
    ("criterios", "esperados"),
    [
        ({}, "012345"),
        ({"importe_min": 200_000, "importe_max": 300_000}, "12"),
        ({"ccaa": ["Madrid", "Cataluña"]}, "015"),
        ({"fecha_desde": "2024-02-15", "fecha_hasta": "2024-04-15"}, "123"),
    ],
    ids=["sin filtros", "importe", "varias ccaa", "fechas"],
)
def test_search_advanced_acota_y_cuenta(criterios, esperados):
    filas, total = search_advanced(**criterios)
    assert {fila["id_externo"] for fila in filas} == {f"SVC-{i}" for i in esperados}
    assert total == len(esperados)


def test_search_advanced_sin_total():
    filas, total = search_advanced(with_total=False)
    assert (len(filas), total) == (6, -1)


def test_load_drift_window_cuenta_los_dias_hacia_atras():
    for dias in (5, 40, 100):
        sembrar_licitacion(
            f"HACE-{dias}",
            f"De hace {dias} días",
            cpv=str(dias),
            fecha_publicacion=(datetime.now(UTC) - timedelta(days=dias)).isoformat()[:10],
        )

    assert [fila["cpv"] for fila in load_drift_window(days=30)] == ["5"]
    assert [fila["cpv"] for fila in load_drift_window(days=30, offset_days=30)] == ["40"]
