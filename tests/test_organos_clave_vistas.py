"""Las vistas por órgano agrupan por la clave del maestro, no por la grafía (ADR-032).

El escenario: un órgano resuelto en el maestro con tres grafías y otro sin
resolver con dos que solo difieren en mayúsculas. Agrupando por texto, cada uno
salía en tantas filas como grafías y su importe se repartía.
"""

from __future__ import annotations

import pytest

from db.database import connect, connect_read, now_utc_iso
from db.repositories.adjudicaciones import lead_time_de_todos, lead_time_por_organo
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion

CANONICO = "Ayuntamiento de Pruebas"
_TODO = LicitacionesFilters()


def _adjudicada(lic_id: str, grafia: str, organo_id: int | None, importe: float, dias: int) -> None:
    """Un expediente adjudicado ``dias`` después de publicarse."""
    sembrar_licitacion(
        lic_id,
        f"Expediente {lic_id}",
        organo_contratacion=grafia,
        organo_id=organo_id,
        importe=importe,
        tipo_contrato="2",
        tecnologia="sap",
        estado="ADJ",
        fecha_publicacion="2026-01-01",
    )
    sembrar_adjudicacion(
        lic_id,
        "EMPRESA",
        importe_adjudicado=importe,
        fecha_adjudicacion=f"2026-01-{1 + dias:02d}",
    )


@pytest.fixture
def sembrado(tmp_db: object) -> AggregateRepository:
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (1, %s, 'ayuntamiento de pruebas', %s, %s)",
            (CANONICO, ahora, ahora),
        )
    _adjudicada("R1", CANONICO, 1, 100.0, 10)
    _adjudicada("R2", "AYUNTAMIENTO DE PRUEBAS", 1, 200.0, 20)
    _adjudicada("R3", "Ayto. de Pruebas", 1, 300.0, 30)
    # Sin `organo_id`: la lectura dual los junta por el nombre plegado.
    _adjudicada("T1", "Otro Órgano", None, 250.0, 5)
    _adjudicada("T2", "OTRO ÓRGANO", None, 20.0, 15)
    return AggregateRepository()


def test_top_organos_del_resumen_junta_las_grafias(sembrado: AggregateRepository) -> None:
    filas = sembrado.overview_top_organos(_TODO)

    assert [(f["organo_contratacion"], f["n"], f["importe"]) for f in filas] == [
        (CANONICO, 3, 600.0),
        # Sin maestro se enseña una de sus grafías, la que no va en mayúsculas.
        ("Otro Órgano", 2, 270.0),
    ]


def test_concentracion_suma_el_organo_entero(sembrado: AggregateRepository) -> None:
    """Por grafía, el mayor «órgano» eran 300 de los 600 del ayuntamiento."""
    assert sembrado.overview_concentracion_organos(_TODO, top_n=1) == (600.0, 870.0)


def test_treemap_da_un_nodo_por_organo(sembrado: AggregateRepository) -> None:
    filas = sembrado.organos_treemap(_TODO, q_folded=None, top_organos=2)

    assert sorted((f["organo"], f["tipo_contrato"], f["importe"]) for f in filas) == [
        (CANONICO, "2", 600.0),
        ("Otro Órgano", "2", 270.0),
    ]


def test_cruce_tecnologia_cuenta_el_organo_entero(sembrado: AggregateRepository) -> None:
    filas = sembrado.tecnologias_cross_organo(_TODO, top_organos=2, top_techs=5)

    assert sorted((f["organo"], f["code"], f["count"]) for f in filas) == [
        (CANONICO, "sap", 3),
        ("Otro Órgano", "sap", 2),
    ]


def test_ranking_y_total_cuentan_los_mismos_organos(sembrado: AggregateRepository) -> None:
    ranking = sembrado.organos_ranking(_TODO, q_folded=None, limit=10)
    _filas, n_organos, _importe = sembrado.organos_totales(_TODO, q_folded=None)

    assert [(f["organo_contratacion"], f["count"], f["organo_id"]) for f in ranking] == [
        (CANONICO, 3, 1),
        ("Otro Órgano", 2, None),
    ]
    assert n_organos == len(ranking)


def test_lead_time_de_una_grafia_a_medio_resolver_cuenta_tambien_sus_filas_sin_id(
    sembrado: AggregateRepository,
) -> None:
    """Una fila nueva con la grafía de un órgano ya resuelto, antes de que el
    paso `organos_resolve` le ponga `organo_id`, sigue siendo de ese órgano."""
    _adjudicada("R4", "AYTO. DE PRUEBAS ", None, 10.0, 30)

    stats = lead_time_por_organo(["Ayto. de Pruebas"], desde_iso="2025-01-01", n_minimo=4)

    assert stats == {"Ayto. de Pruebas": {"n": 4, "p25": 17.5, "p50": 25.0, "p75": 30.0}}

    # El precálculo de todos los órganos da a cada grafía lo mismo que pedirla.
    grafias = [
        CANONICO,
        "AYUNTAMIENTO DE PRUEBAS",
        "Ayto. de Pruebas",
        "Otro Órgano",
        "OTRO ÓRGANO",
        "AYTO. DE PRUEBAS ",
    ]
    pedidas = lead_time_por_organo(grafias, desde_iso="2025-01-01", n_minimo=1)
    with connect_read() as c:
        todos = lead_time_de_todos(c, desde_iso="2025-01-01", n_minimo=1)
    assert set(todos) == set(grafias)
    assert todos == pedidas


def test_lead_time_usa_la_muestra_del_organo_y_responde_por_el_nombre_pedido(
    sembrado: AggregateRepository,
) -> None:
    stats = lead_time_por_organo(
        ["Ayto. de Pruebas", "OTRO ÓRGANO"], desde_iso="2025-01-01", n_minimo=2
    )

    # Por grafía cada nombre tenía un solo expediente y no llegaba al mínimo.
    assert stats == {
        "Ayto. de Pruebas": {"n": 3, "p25": 15.0, "p50": 20.0, "p75": 25.0},
        "OTRO ÓRGANO": {"n": 2, "p25": 7.5, "p50": 10.0, "p75": 12.5},
    }
