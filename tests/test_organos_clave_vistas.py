"""Las vistas por órgano agrupan por la clave del maestro, no por la grafía (C1.2, ADR-032).

El ranking de `/analytics/organos` ya agrupaba por `clave_organo_sql`; el
treemap, el top y la concentración del Resumen, el cruce órgano × tecnología y
el lead-time por órgano seguían agrupando por `organo_contratacion`, así que un
órgano con varias grafías salía en varias filas y su importe se repartía.

Cada test siembra el mismo escenario: un órgano resuelto en el maestro con tres
grafías y otro sin resolver con dos que solo difieren en mayúsculas. Con la
agrupación por texto cada uno salía en tantas filas como grafías.
"""

from __future__ import annotations

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters

CANONICO = "Ayuntamiento de Pruebas"

#: (id, grafía, organo_id, importe, días hasta la adjudicación)
_FILAS: list[tuple[str, str, int | None, float, int]] = [
    ("R1", "Ayuntamiento de Pruebas", 1, 100.0, 10),
    ("R2", "AYUNTAMIENTO DE PRUEBAS", 1, 200.0, 20),
    ("R3", "Ayto. de Pruebas", 1, 300.0, 30),
    # Sin `organo_id`: la lectura dual los junta por el nombre plegado.
    ("T1", "Otro Órgano", None, 250.0, 5),
    ("T2", "OTRO ÓRGANO", None, 20.0, 15),
]


@pytest.fixture
def sembrado(tmp_db: object) -> AggregateRepository:
    from db.database import connect, now_utc_iso
    from db.upsert import (
        Adjudicacion,
        Licitacion,
        replace_adjudicaciones_batch,
        upsert_licitaciones,
    )

    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic_id,
                titulo=f"Expediente {lic_id}",
                organo_contratacion=grafia,
                importe=importe,
                tipo_contrato="2",
                tecnologia="sap",
                estado="ADJ",
                fecha_publicacion="2026-01-01",
            )
            for lic_id, grafia, _id, importe, _dias in _FILAS
        ]
    )
    _total, _descartadas, fallidas = replace_adjudicaciones_batch(
        {
            lic_id: [
                Adjudicacion(
                    licitacion_id=lic_id,
                    nombre="EMPRESA",
                    importe_adjudicado=importe,
                    fecha_adjudicacion=f"2026-01-{1 + dias:02d}",
                )
            ]
            for lic_id, _grafia, _id, importe, dias in _FILAS
        }
    )
    assert fallidas == 0
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (1, %s, 'ayuntamiento de pruebas', %s, %s)",
            (CANONICO, ahora, ahora),
        )
        c.execute(
            "UPDATE licitaciones SET organo_id = 1 WHERE id_externo = ANY(%s)",
            ([f[0] for f in _FILAS if f[2] is not None],),
        )
    return AggregateRepository()


def test_top_organos_del_resumen_junta_las_grafias(sembrado: AggregateRepository) -> None:
    filas = sembrado.overview_top_organos(LicitacionesFilters())

    assert [(f["organo_contratacion"], f["n"], f["importe"]) for f in filas] == [
        (CANONICO, 3, 600.0),
        # Sin maestro se enseña una de sus grafías, la que no va en mayúsculas.
        ("Otro Órgano", 2, 270.0),
    ]


def test_concentracion_suma_el_organo_entero(sembrado: AggregateRepository) -> None:
    """Por grafía, el mayor «órgano» eran 300 de los 600 del ayuntamiento."""
    top, total = sembrado.overview_concentracion_organos(LicitacionesFilters(), top_n=1)

    assert (top, total) == (600.0, 870.0)


def test_treemap_da_un_nodo_por_organo(sembrado: AggregateRepository) -> None:
    filas = sembrado.organos_treemap(LicitacionesFilters(), q_folded=None, top_organos=2)

    assert sorted((f["organo"], f["tipo_contrato"], f["importe"]) for f in filas) == [
        (CANONICO, "2", 600.0),
        ("Otro Órgano", "2", 270.0),
    ]


def test_cruce_tecnologia_cuenta_el_organo_entero(sembrado: AggregateRepository) -> None:
    filas = sembrado.tecnologias_cross_organo(LicitacionesFilters(), top_organos=2, top_techs=5)

    assert sorted((f["organo"], f["code"], f["count"]) for f in filas) == [
        (CANONICO, "sap", 3),
        ("Otro Órgano", "sap", 2),
    ]


def test_lead_time_usa_la_muestra_del_organo_y_responde_por_el_nombre_pedido(
    sembrado: AggregateRepository,
) -> None:
    from db.repositories.adjudicaciones import lead_time_por_organo

    stats = lead_time_por_organo(
        ["Ayto. de Pruebas", "OTRO ÓRGANO"], desde_iso="2025-01-01", n_minimo=2
    )

    # Por grafía cada nombre tenía un solo expediente y no llegaba al mínimo.
    assert stats == {
        "Ayto. de Pruebas": {"n": 3, "p25": 15.0, "p50": 20.0, "p75": 25.0},
        "OTRO ÓRGANO": {"n": 2, "p25": 7.5, "p50": 10.0, "p75": 12.5},
    }
