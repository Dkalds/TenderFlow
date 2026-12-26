"""Tests para services/licitaciones.py — list, search, load funciones."""

from __future__ import annotations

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

    _items, total = search_advanced()
    assert total >= 5


def test_search_advanced_importe_range(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 5)

    from services.licitaciones import search_advanced

    items, _total = search_advanced(importe_min=100_000, importe_max=300_000)
    for item in items:
        assert item["importe"] >= 100_000
        assert item["importe"] <= 300_000


def test_search_advanced_multi_ccaa(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 10)

    from services.licitaciones import search_advanced

    items, _total = search_advanced(ccaa=["Madrid", "Cataluña"])
    for item in items:
        assert item["ccaa"] in ("Madrid", "Cataluña")


def test_search_advanced_fecha_range(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 5)

    from services.licitaciones import search_advanced

    _items, total = search_advanced(fecha_desde="2024-01-01", fecha_hasta="2024-12-31")
    assert isinstance(total, int)


def test_search_advanced_without_total(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 3)

    from services.licitaciones import search_advanced

    _items, total = search_advanced(with_total=False)
    assert total == -1


# ---------------------------------------------------------------------------
# load_drift_window
# ---------------------------------------------------------------------------


def test_load_drift_window(tmp_db):
    db_mod, _ = tmp_db
    seed_licitaciones(db_mod, 3)

    from services.licitaciones import load_drift_window

    rows = load_drift_window(days=30)
    assert isinstance(rows, list)
