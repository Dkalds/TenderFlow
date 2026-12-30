"""``AdjudicacionRepository.list_paginated``: los lotes de un expediente y ``GET /adjudicaciones``."""

from __future__ import annotations

import pytest

from db.database import connect
from db.repositories.adjudicaciones import AdjudicacionRepository
from db.upsert import Adjudicacion, replace_adjudicaciones
from tests.escenarios import sembrar_licitacion


def test_reingerir_los_lotes_de_un_expediente_no_los_duplica(tmp_db):
    sembrar_licitacion("ADJ-MULTI-001", "Licitación con múltiples lotes")
    lotes = [
        Adjudicacion(
            licitacion_id="ADJ-MULTI-001",
            nombre=f"Empresa Lote {lote}",
            nif=f"B{str(lote) * 8}",
            importe_adjudicado=400_000.0 + lote,
        )
        for lote in (1, 2)
    ]

    for _ in range(2):
        replace_adjudicaciones("ADJ-MULTI-001", lotes)
        filas, total = AdjudicacionRepository().list_paginated(licitacion_id="ADJ-MULTI-001")
        assert (len(filas), total) == (2, 2)


@pytest.fixture()
def listar(client, auth):
    """Cinco adjudicaciones, tres del mismo día; devuelve ``(nombres, total)`` de una página."""
    sembrar_licitacion("ADJ-LISTA", "Lista")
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
    # Mover la fecha de B y devolverla la recoloca en la tabla y en el índice: sin el
    # desempate por id saldría donde haya quedado.
    with connect() as c:
        for fecha in ("2020-01-01", "2024-03-15"):
            c.execute(
                "UPDATE adjudicaciones SET fecha_adjudicacion = %s WHERE nombre = 'B'", (fecha,)
            )

    paginas = [listar(limit=2, offset=offset)[0] for offset in (0, 2, 4)]

    assert paginas == [["E", "D"], ["C", "B"], ["A"]]
