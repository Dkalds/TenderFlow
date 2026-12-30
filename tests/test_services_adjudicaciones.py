"""Tests para services/adjudicaciones.py con BD real (tmp_db).

Los loaders full-table (``load_adjudicaciones``/``load_raw_adjudicaciones`` y
su caché) se retiraron al completar ADR-023 — sus comportamientos viven ahora
en SQL y se prueban donde se consumen: baja_pct y lead-time en
``test_analytics_organos.py``, patrón UTE en ``test_analytics_utes.py`` /
``test_analytics_ecosistema_partners.py``, identidad canónica en
``test_analytics_red_organo_empresa.py``, filtros de competidores en
``test_analytics_competitors_sql_filters.py``. Aquí queda lo de
``AdjudicacionRepository.list_paginated``: los lotes de una licitación, y los
filtros y páginas de ``GET /adjudicaciones``. La re-ingesta idempotente está en
``test_db_upsert.py``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.usefixtures("tmp_db")


def _rows_for(licitacion_id: str) -> list[dict]:
    from db.repositories.adjudicaciones import AdjudicacionRepository

    items, _total = AdjudicacionRepository().list_paginated(licitacion_id=licitacion_id)
    return items


# ---------------------------------------------------------------------------
# GET /api/v1/adjudicaciones: filtros y páginas
# ---------------------------------------------------------------------------


@pytest.fixture()
def listar(client, auth):
    """Cinco adjudicaciones, tres del mismo día; devuelve ``(nombres, total)`` de una página."""
    from db.upsert import Adjudicacion, Licitacion, replace_adjudicaciones, upsert_licitaciones

    upsert_licitaciones([Licitacion(id_externo="ADJ-LISTA", titulo="Lista", estado="ADJ")])
    replace_adjudicaciones(
        "ADJ-LISTA",
        [
            Adjudicacion(
                licitacion_id="ADJ-LISTA",
                nombre=nombre,
                importe_adjudicado=1_000.0,
                fecha_adjudicacion=fecha,
                ccaa=ccaa,
            )
            for nombre, fecha, ccaa in (
                ("A", "2024-03-01", "Madrid"),
                ("B", "2024-03-15", "Madrid"),
                ("C", "2024-03-15", "Galicia"),
                ("D", "2024-03-15", "Madrid"),
                ("E", "2024-04-01", "Galicia"),
            )
        ],
    )

    def pedir(**params: str | int) -> tuple[list[str], int]:
        r = client.get("/api/v1/adjudicaciones", params=params, headers=auth)
        assert r.status_code == 200, r.text
        return [i["nombre"] for i in r.json()["items"]], r.json()["total"]

    return pedir


@pytest.mark.parametrize(
    ("filtro", "nombres"),
    [
        pytest.param({}, "ABCDE", id="sin_filtro"),
        pytest.param({"ccaa": "Madrid"}, "ABD", id="ccaa"),
        pytest.param({"fecha_desde": "2024-03-15"}, "BCDE", id="desde_incluye_el_dia"),
        pytest.param({"fecha_hasta": "2024-03-15"}, "ABCD", id="hasta_incluye_el_dia"),
        pytest.param({"ccaa": "Galicia", "fecha_hasta": "2024-03-15"}, "C", id="combinados"),
    ],
)
def test_el_listado_y_su_total_aplican_los_filtros(listar, filtro, nombres):
    items, total = listar(**filtro)

    assert sorted(items) == list(nombres)
    assert total == len(nombres)


def test_las_paginas_no_repiten_ni_saltan_filas_del_mismo_dia(listar):
    from db.database import connect

    # Mover la fecha de B y devolverla la recoloca en la tabla y en el índice: sin el
    # desempate por id saldría donde haya quedado.
    with connect() as c:
        for fecha in ("2020-01-01", "2024-03-15"):
            c.execute(
                "UPDATE adjudicaciones SET fecha_adjudicacion = %s WHERE nombre = 'B'", (fecha,)
            )

    paginas = [listar(limit=2, offset=offset)[0] for offset in (0, 2, 4)]

    assert paginas == [["E", "D"], ["C", "B"], ["A"]]


# ---------------------------------------------------------------------------
# Múltiples adjudicaciones para una licitación
# ---------------------------------------------------------------------------


def test_adjudicaciones_multiples_por_licitacion():
    """Una licitación puede tener varias adjudicaciones (lotes)."""
    from db.upsert import Adjudicacion, Licitacion, replace_adjudicaciones, upsert_licitaciones

    upsert_licitaciones(
        [
            Licitacion(
                id_externo="ADJ-MULTI-001",
                titulo="Licitación con múltiples lotes",
                estado="ADJ",
                importe=1_000_000.0,
            )
        ]
    )
    replace_adjudicaciones(
        "ADJ-MULTI-001",
        [
            Adjudicacion(
                licitacion_id="ADJ-MULTI-001",
                nombre="Empresa Lote 1",
                nif="B11111111",
                importe_adjudicado=400_000.0,
                fecha_adjudicacion="2024-04-01",
            ),
            Adjudicacion(
                licitacion_id="ADJ-MULTI-001",
                nombre="Empresa Lote 2",
                nif="B22222222",
                importe_adjudicado=600_000.0,
                fecha_adjudicacion="2024-04-01",
            ),
        ],
    )

    assert len(_rows_for("ADJ-MULTI-001")) == 2
