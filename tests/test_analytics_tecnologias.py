"""Reparto por tecnología (``services.analytics.tecnologias``) sobre un dataset fijo.

El dataset queda por debajo de los recortes top-N: con empates en el corte, el
orden no está definido y no es lo que se prueba aquí.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from services.analytics.tecnologias import (
    TecnologiaDetalleFilters,
    TecnologiasFilters,
    get_tecnologia_detalle,
    get_tecnologias,
)
from tests.analitica_comun import iso, sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")

_CAMPOS = ("id_externo", "tecnologia", "estado", "organo_contratacion", "ccaa", "importe", "dias")
_ROWS = [
    dict(zip(_CAMPOS, fila, strict=True))
    for fila in (
        ("TE-01", "SAP", "ADJ", "Org1", "Madrid", 100000.0, -10),
        ("TE-02", "SAP,SALESFORCE", "PUB", "Org2", "Madrid", 200000.0, -20),
        ("TE-03", "SALESFORCE", "ADJ", "Org3", "Cataluña", 50000.0, -40),
        ("TE-04", "ORACLE", "EV", "Org4", "Cataluña", 300000.0, -400),
        ("TE-05", "", "PUB", "Org5", "Valencia", 10000.0, -15),
        ("TE-06", None, "RES", "Org6", "Valencia", 20000.0, -25),
        ("TE-07", "SAP", "ADJ", "Org7", "Andalucía", 400000.0, -5),
        ("TE-08", "MICROSOFT", "PUB", "Org8", "Andalucía", 500000.0, -60),
        ("TE-09", "IBM", "ADJ", "Org9", "Galicia", 60000.0, -70),
        ("TE-10", "SERVICENOW", "PUB", "Org10", "Galicia", 70000.0, -80),
        ("TE-11", "WORKDAY", "ADJ", "Org1", "Madrid", 80000.0, -90),
        ("TE-12", "SAP", "EV", "Org2", "Madrid", 90000.0, -100),
        ("TE-13", "SALESFORCE", "ADJ", "Org3", "Cataluña", 110000.0, -110),
    )
]
_LABELS = {
    "SAP": "SAP",
    "SALESFORCE": "Salesforce",
    "ORACLE": "Oracle",
    "MICROSOFT": "Microsoft Dynamics / Azure",
    "IBM": "IBM",
    "SERVICENOW": "ServiceNow",
    "WORKDAY": "Workday",
}
# Una fila con dos tecnologías cuenta en las dos.
_EXPLODED = [
    {**fila, "label": _LABELS[codigo]}
    for fila in _ROWS
    for codigo in (fila["tecnologia"] or "").split(",")
    if codigo
]


@pytest.fixture()
def dataset(tmp_db) -> None:
    sembrar(
        *(
            {k: v for k, v in fila.items() if k != "dias"}
            | {"fecha_publicacion": iso(fila["dias"])}
            for fila in _ROWS
        )
    )


@pytest.mark.usefixtures("dataset")
def test_entradas_y_kpis():
    res = get_tecnologias(TecnologiasFilters())

    por_label: defaultdict[str, list[dict]] = defaultdict(list)
    for fila in _EXPLODED:
        por_label[fila["label"]].append(fila)
    esperado = {}
    for label, filas in por_label.items():
        importe = sum(f["importe"] for f in filas)
        adjudicadas = sum(f["estado"] == "ADJ" for f in filas)
        esperado[label] = (
            len(filas),
            pytest.approx(importe),
            pytest.approx(importe / len(filas)),
            pytest.approx(round(len(filas) / len(_ROWS) * 100, 2)),
            pytest.approx(round(adjudicadas / len(filas) * 100, 1)),
        )
    assert {
        e.tecnologia: (e.count, e.importe, e.importe_medio, e.pct, e.pct_adjudicado)
        for e in res.tecnologias
    } == esperado

    assert res.total == 13
    assert res.sin_clasificar == 2
    assert res.n_tecnologias == 7
    assert (res.tecnologia_lider, res.lider_count) == ("SAP", 4)
    # Medias de los valores por tecnología, no de las licitaciones.
    assert res.importe_medio_global == pytest.approx(
        round(sum(f["importe"] for f in _EXPLODED) / 7, 2)
    )
    assert res.tasa_adjudicacion_media == pytest.approx(
        round(sum(e.pct_adjudicado for e in res.tecnologias) / 7, 1)
    )


@pytest.mark.usefixtures("dataset")
def test_cruces_con_organo_y_ccaa_y_evolucion_mensual():
    res = get_tecnologias(TecnologiasFilters())

    assert {(c.organo, c.tecnologia): c.count for c in res.cross_organo} == Counter(
        (f["organo_contratacion"], f["label"]) for f in _EXPLODED
    )
    assert {(c.ccaa, c.tecnologia): c.count for c in res.cross_geo} == Counter(
        (f["ccaa"], f["label"]) for f in _EXPLODED
    )

    por_mes: defaultdict[tuple[str, str], list[float]] = defaultdict(list)
    for fila in _EXPLODED:
        por_mes[iso(fila["dias"])[:7], fila["label"]].append(fila["importe"])
    assert {(e.mes, e.tecnologia): (e.count, e.importe) for e in res.evolucion_mensual} == {
        clave: (len(importes), pytest.approx(sum(importes))) for clave, importes in por_mes.items()
    }


@pytest.mark.usefixtures("dataset")
def test_filtros():
    madrid = get_tecnologias(TecnologiasFilters(ccaa="Madrid"))
    assert (madrid.total, madrid.sin_clasificar) == (4, 0)

    hace_30_dias = (datetime.now(UTC) - timedelta(days=30)).date()
    recientes = get_tecnologias(TecnologiasFilters(fecha_desde=hace_30_dias))
    assert (recientes.total, recientes.sin_clasificar) == (5, 2)


def test_sin_licitaciones():
    res = get_tecnologias(TecnologiasFilters())
    assert res.total == 0
    assert res.n_tecnologias == 0
    assert res.tecnologias == []
    assert res.modulos_sap == []


@pytest.mark.usefixtures("dataset")
def test_detalle_de_mayor_a_menor_importe_y_con_el_estado_legible():
    res = get_tecnologia_detalle("SAP", TecnologiaDetalleFilters(limit=100))

    assert res.tecnologia == "SAP"
    assert res.n == 4
    assert res.importe_total == pytest.approx(790_000)
    assert res.importe_medio == pytest.approx(790_000 / 4)
    # TE-02 lleva dos tecnologías y sale una vez.
    assert [(i.id_externo, i.estado) for i in res.items] == [
        ("TE-07", "Adjudicada"),
        ("TE-02", "Publicada"),
        ("TE-01", "Adjudicada"),
        ("TE-12", "Evaluación"),
    ]


def test_modulos_sap_detectados_en_el_titulo():
    """SAP por dentro: solo lo etiquetado SAP y con el código como palabra entera."""
    campos = ("id_externo", "titulo", "tecnologia", "importe", "fecha_publicacion")
    sembrar(
        *(
            dict(zip(campos, fila, strict=True))
            for fila in (
                ("MO-01", "Implantación SAP Ariba", "SAP", 100_000.0, iso(-30)),
                ("MO-02", "Renovación SAP ARIBA", "SAP", 80_000.0, iso(-400)),
                ("MO-03", "Migración a SAP S/4hana y SAP Ariba", "SAP,ORACLE", 60_000.0, iso(-10)),
                ("MO-04", "Mantenimiento de licencias", "SAP", 999_000.0, iso(-10)),  # sin módulo
                # «financiero» es una keyword de SAP FI, pero esto no es SAP.
                ("MO-05", "Asesoramiento financiero externo", "ORACLE", 40_000.0, iso(-10)),
                # Contienen «sap co», «sap fi» y «fico», pero no nombran el módulo.
                ("MO-06", "SAP corporativa: entorno gráfico SAP Fiori", "SAP", 70_000.0, iso(-10)),
                ("MO-07", "Soporte de SAP CO", "SAP", 30_000.0, iso(-10)),
                ("MO-08", "Soporte SAP CO y SAP MM", "SAP", None, iso(-10)),  # sin importe
            )
        )
    )

    modulos = get_tecnologias(TecnologiasFilters()).modulos_sap
    assert modulos[0].modulo == "Ariba"  # por número de licitaciones
    por_nombre = {m.modulo: (m.count, m.importe, m.importe_medio) for m in modulos}
    assert por_nombre["Ariba"] == (3, 240_000.0, 80_000.0)
    # Un título con dos módulos cuenta en los dos.
    assert por_nombre["S/4HANA"][0] == 1
    assert {"FI", "FICO"}.isdisjoint(por_nombre)
    # El importe medio no cuenta las que no lo publican.
    assert (por_nombre["CO"][0], por_nombre["CO"][2]) == (2, 30_000.0)
    assert por_nombre["MM"][2] is None

    desde = (datetime.now(UTC) - timedelta(days=90)).date()
    recientes = get_tecnologias(TecnologiasFilters(fecha_desde=desde)).modulos_sap
    assert {m.modulo: m.count for m in recientes}["Ariba"] == 2


@pytest.mark.usefixtures("dataset")
def test_detalle_de_una_tecnologia_sin_licitaciones():
    res = get_tecnologia_detalle("WORKDAY_INEXISTENTE", TecnologiaDetalleFilters())
    assert res.n == 0
    assert res.items == []
