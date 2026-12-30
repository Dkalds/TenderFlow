"""Tests para services/licitaciones.py — list, search, load funciones."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def seed_licitaciones(db_mod, n=5):
    """Inserta N licitaciones de prueba en la BD."""
    from db.upsert import Licitacion, upsert_licitaciones

    lics = []
    for i in range(n):
        lics.append(
            Licitacion(
                id_externo=f"SVC-{i:03d}",
                titulo=f"Sistema SAP módulo {i}",
                descripcion=f"Implantación de SAP ERP versión {i}",
                organo_contratacion=f"Ministerio {i}",
                importe=float(100_000 * (i + 1)),
                estado="PUB",
                fecha_publicacion=f"2024-0{(i % 9) + 1}-15",
                tecnologia="SAP",
                ccaa=["Madrid", "Cataluña", "Andalucía", "Galicia", "Valencia"][i % 5],
            )
        )
    upsert_licitaciones(lics)
    return lics


# ---------------------------------------------------------------------------
# get_licitacion_detail
# ---------------------------------------------------------------------------


def test_get_licitacion_detail_found(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 1)

    from services.licitaciones import get_licitacion_detail

    detail = get_licitacion_detail("SVC-000")
    assert detail is not None
    assert detail["id_externo"] == "SVC-000"


def test_get_licitacion_detail_not_found(tmp_db):
    from services.licitaciones import get_licitacion_detail

    detail = get_licitacion_detail("NONEXISTENT-XYZ")
    assert detail is None


# ---------------------------------------------------------------------------
# list_paginated (lo que sirve GET /licitaciones)
# ---------------------------------------------------------------------------


def test_list_paginated_la_segunda_pagina_no_repite_filas(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 6)

    from db.repositories.licitaciones import LicitacionRepository

    repo = LicitacionRepository()
    primera, total = repo.list_paginated(limit=3, offset=0)
    segunda, _ = repo.list_paginated(limit=3, offset=3)

    assert total == 6
    assert len(primera) == len(segunda) == 3
    assert len({fila["id_externo"] for fila in [*primera, *segunda]}) == 6


# ---------------------------------------------------------------------------
# search_advanced
# ---------------------------------------------------------------------------


def test_search_advanced_no_filters(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 5)

    from services.licitaciones import search_advanced

    items, total = search_advanced()
    assert total == len(items) == 5


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        pytest.param(
            {"importe_min": 200_000, "importe_max": 300_000},
            {"SVC-001", "SVC-002"},
            id="importe-extremos-incluidos",
        ),
        pytest.param(
            {"ccaa": ["Madrid", "Cataluña"]},
            {"SVC-000", "SVC-001", "SVC-005", "SVC-006"},
            id="varias-ccaa",
        ),
        pytest.param(
            {"fecha_desde": "2024-02-15", "fecha_hasta": "2024-03-15"},
            {"SVC-001", "SVC-002"},
            id="fechas-extremos-incluidos",
        ),
    ],
)
def test_search_advanced_devuelve_solo_lo_que_cumple_el_filtro(tmp_db, filtros, esperados):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 10)

    from services.licitaciones import search_advanced

    items, total = search_advanced(**filtros)
    assert {item["id_externo"] for item in items} == esperados
    assert total == len(items) == len(esperados)


def test_search_advanced_without_total(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 3)

    from services.licitaciones import search_advanced

    _items, total = search_advanced(with_total=False)
    assert total == -1


# ---------------------------------------------------------------------------
# load_drift_window
# ---------------------------------------------------------------------------


def test_load_drift_window_desplaza_la_ventana_con_offset(tmp_db):
    """La deriva compara dos ventanas: si ``offset_days`` se ignorase, sería la misma dos veces."""
    from db.upsert import Licitacion, upsert_licitaciones
    from services.licitaciones import load_drift_window

    hoy = datetime.now(UTC)
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=f"DRIFT-{dias}",
                titulo="Soporte SAP",
                importe=float(dias),
                fecha_publicacion=(hoy - timedelta(days=dias)).date().isoformat(),
            )
            for dias in (5, 40, 100)
        ]
    )

    assert [fila["importe"] for fila in load_drift_window(30)] == [5.0]
    assert [fila["importe"] for fila in load_drift_window(30, offset_days=30)] == [40.0]
