"""Filtros del listado de licitaciones: el ámbito multi-valor y la ventana de cierre.

Multi-valor (CCAA/tecnología, con el CSV de tecnologías de cada fila) y
``cierre_desde``/``cierre_hasta`` sobre ``fecha_limite``, en el repositorio y
en la ruta.
"""

from __future__ import annotations

import pytest
from sqlalchemy import and_, select

from db.models import compile_query, licitaciones
from db.repositories.licitaciones import LicitacionRepository
from db.upsert import Licitacion, upsert_licitaciones
from shared.dates import to_iso_datetime
from shared.dto import FiltrosLicitacion


def _where(**kwargs) -> tuple[str, list]:
    """SQL y parámetros del ``WHERE`` que arma ``_base_filters``, sin tocar base."""
    clauses = LicitacionRepository._base_filters(FiltrosLicitacion(**kwargs), solo_universo=False)
    return compile_query(select(licitaciones.c.id_externo).where(and_(*clauses)))


def _ids(**kwargs) -> set[str]:
    items, _ = LicitacionRepository().list_paginated(FiltrosLicitacion(**kwargs))
    return {row["id_externo"] for row in items}


# ── El ámbito global: multi-valor y CSV de tecnologías ──
#
# La barra de ámbito manda ``tecnologia=SAP,ORACLE`` y ``licitaciones.tecnologia``
# guarda un CSV por fila (``"SAP,SALESFORCE"``). Se resuelve igual que en
# ``db/repositories/aggregates.py`` para que la tabla y los KPIs de la misma
# pantalla midan lo mismo.


def test_un_valor_es_igualdad_y_varios_un_in():
    assert "licitaciones.ccaa = %s" in _where(ccaa="Madrid")[0]
    sql, _ = _where(ccaa="Madrid,Cataluña", estado="PUB,EV")
    assert "licitaciones.ccaa IN (%s, %s)" in sql
    assert "licitaciones.estado IN (%s, %s)" in sql


def test_la_tecnologia_casa_contra_el_csv():
    """El listado solapa arrays sobre ``tecnologia_tokens_sql``, la expresión de
    los agregados y del índice GIN propuesto. La columna va literal —no como
    parámetros ligados— para que coincida con la del índice."""
    sql, params = _where(tecnologia="SAP,ORACLE")
    assert "string_to_array(replace(COALESCE(licitaciones.tecnologia, ''), ' ', ''), ',')" in sql
    assert "&& CAST(ARRAY[%s, %s] AS TEXT[])" in sql
    assert "LIKE" not in sql
    assert params == ["SAP", "ORACLE"]


def test_listado_multivalor_y_multitecnologia(db):
    corpus = (
        ("P1", "Madrid", "SAP"),
        ("P2", "Madrid", "SAP,SALESFORCE"),
        ("P3", "Cataluña", "SALESFORCE"),
        ("P4", "Galicia", "ORACLE"),
        # ``SAP`` no arrastra ``SAPHANA``: el casado es por elemento del CSV.
        ("P5", "Galicia", "SAPHANA"),
        ("P6", "Galicia", "OTRA,SAPHANA"),
    )
    upsert_licitaciones(
        [Licitacion(id_externo=i, titulo=i, ccaa=c, tecnologia=t) for i, c, t in corpus]
    )

    # Dos comunidades: unión, no vacío.
    assert _ids(ccaa="Madrid,Cataluña") == {"P1", "P2", "P3"}
    # Una tecnología incluye el expediente que además lleva otra.
    assert _ids(tecnologia="SAP") == {"P1", "P2"}
    assert _ids(tecnologia="SALESFORCE") == {"P2", "P3"}
    # Dos tecnologías: unión.
    assert _ids(tecnologia="SAP,ORACLE") == {"P1", "P2", "P4"}
    # Y se sigue combinando con el resto del ámbito.
    assert _ids(ccaa="Cataluña", tecnologia="SAP") == set()


# ── Ventana de cierre (`cierre_desde` / `cierre_hasta` sobre `fecha_limite`) ──
#
# `fecha_limite` es un eje distinto de `fecha_publicacion` y guarda la **hora**
# de cierre en UTC, no sólo el día — de ahí que la cota superior sea «antes de la
# medianoche peninsular que sigue» y no `<= ese día`.


@pytest.fixture()
def cierres(db) -> None:
    corpus = (
        ("C1", "2026-08-01", to_iso_datetime("2026-08-25", "11:00")),
        ("C2", "2026-08-20", to_iso_datetime("2026-08-27", "23:59")),
        ("C3", "2026-08-20", "2026-09-02"),
        ("C4", "2026-08-20", None),
    )
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=i, titulo=i, tecnologia="SAP", fecha_publicacion=pub, fecha_limite=lim
            )
            for i, pub, lim in corpus
        ]
    )


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        ({"cierre_desde": "2026-08-26", "cierre_hasta": "2026-08-27"}, {"C2"}),
        # El día entero: `'2026-08-25T09:00:00' <= '2026-08-25'` es falso, y un `<=`
        # a secas vaciaría justo la tarjeta de plazos que motiva el filtro.
        ({"cierre_hasta": "2026-08-27"}, {"C1", "C2"}),
        ({"cierre_hasta": "2026-08-25"}, {"C1"}),
        ({"cierre_desde": "2026-08-27"}, {"C2", "C3"}),
        # Sin `fecha_limite` no hay plazo que quepa en la ventana, igual que en
        # `vencen_48h`: si C4 colara, el listado enseñaría más que la cifra que lo abre.
        ({"cierre_desde": "1900-01-01", "cierre_hasta": "2999-12-31"}, {"C1", "C2", "C3"}),
        # Otro eje que el de publicación: se combinan con AND.
        ({"fecha_desde": "2026-08-10", "cierre_hasta": "2026-08-27"}, {"C2"}),
        # Pasa el regex de la ruta pero no existe: se descarta, no revienta.
        ({"cierre_hasta": "2026-13-45"}, {"C1", "C2", "C3", "C4"}),
    ],
)
def test_listado_acota_por_ventana_de_cierre(cierres, filtros, esperados):
    assert _ids(**filtros) == esperados


def test_la_ventana_de_cierre_lleva_guard_iso_una_sola_vez():
    sql, params = _where(cierre_desde="2026-08-26", cierre_hasta="2026-08-27")
    assert sql.count("licitaciones.fecha_limite >= '1900'") == 1
    assert sql.count("licitaciones.fecha_limite < '3000'") == 1
    # De la medianoche peninsular del primer día a la que sigue al último.
    assert params == ["2026-08-25T22:00:00+00:00", "2026-08-27T22:00:00+00:00"]


def test_ruta_licitaciones_filtra_por_ventana_de_cierre(client, auth, cierres):
    data = client.get("/api/v1/licitaciones?cierre_hasta=2026-08-27", headers=auth).json()
    assert {row["id_externo"] for row in data["items"]} == {"C1", "C2"}
    assert data["total"] == 2


@pytest.mark.parametrize("fecha", ["27-08-2026", "2027-02-31"])
@pytest.mark.parametrize("parametro", ["cierre_desde", "cierre_hasta"])
def test_ruta_licitaciones_rechaza_una_fecha_de_cierre_que_no_es(client, auth, parametro, fecha):
    """Mismo 422 que `fecha_desde`: se valida en el borde. Sin él, el filtro se ignora."""
    response = client.get(f"/api/v1/licitaciones?{parametro}={fecha}", headers=auth)
    assert response.status_code == 422
    assert parametro in response.json()["detail"]
