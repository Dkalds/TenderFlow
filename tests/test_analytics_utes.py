"""Analítica de UTE (``services.analytics.utes``) sobre adjudicaciones reales."""

from __future__ import annotations

from datetime import date

import pytest

from services.analytics.utes import UTEFilters, get_utes
from tests.analitica_comun import sembrar, sembrar_adjudicaciones

pytestmark = pytest.mark.usefixtures("tmp_db")

_UTE = "UTE CONSTRUCCIONES ALFA - OBRAS BETA"
_ENERO = (_UTE, 1000.0, "2025-01-10", "Madrid")
_FEBRERO = (_UTE, 2000.0, "2025-02-10", "Cataluña")
_INDIVIDUAL = ("EMPRESA SOLA SL", 300.0, "2025-01-15", "Madrid")


def _sembrar(*filas: tuple[str, float, str, str]) -> None:
    """Una licitación por adjudicación ``(nombre, importe, fecha, ccaa)``."""
    campos = ("nombre", "importe_adjudicado", "fecha_adjudicacion", "ccaa")
    sembrar(*({"id_externo": f"UTE-LIC-{i}"} for i in range(len(filas))))
    sembrar_adjudicaciones(
        *(
            {"licitacion_id": f"UTE-LIC-{i}", **dict(zip(campos, fila, strict=True))}
            for i, fila in enumerate(filas)
        )
    )


def test_kpis_comparativa_socios_y_evolucion():
    _sembrar(_ENERO, _FEBRERO, _INDIVIDUAL)

    res = get_utes(UTEFilters())

    assert res.kpis.total_ute == 2
    assert res.kpis.importe_ute == 3000.0
    assert res.kpis.ticket_medio_ute == 1500.0
    assert res.kpis.ticket_medio_individual == 300.0
    assert res.kpis.empresas_distintas == 1  # el nombre completo de la UTE

    comparativa = res.tabla_comparativa
    assert (comparativa.ute.count, comparativa.ute.importe_total) == (2, 3000.0)
    assert (comparativa.individual.count, comparativa.individual.importe_total) == (1, 300.0)

    (par,) = res.socios_frecuentes
    assert (par.contratos, par.importe) == (2, 3000.0)
    assert [(m.nombre, m.count, m.importe) for m in res.top_miembros] == [(_UTE, 2, 3000.0)]
    assert [(e.period, e.contratos, e.importe) for e in res.evolucion] == [
        ("2025-01", 1, 1000.0),
        ("2025-02", 1, 2000.0),
    ]


@pytest.mark.parametrize(
    ("filtros", "importe_ute", "individuales", "periodo"),
    [
        ({"fecha_desde": date(2025, 2, 1)}, 2000.0, 0, "2025-02"),
        ({"ccaa": "Madrid"}, 1000.0, 1, "2025-01"),
    ],
    ids=["fecha_desde", "ccaa"],
)
def test_filtros(filtros, importe_ute, individuales, periodo):
    _sembrar(_ENERO, _FEBRERO, _INDIVIDUAL)

    res = get_utes(UTEFilters(**filtros))

    assert res.kpis.total_ute == 1
    assert res.kpis.importe_ute == importe_ute
    assert res.tabla_comparativa.individual.count == individuales
    assert [e.period for e in res.evolucion] == [periodo]


def test_sin_utes_no_hay_socios():
    _sembrar(_INDIVIDUAL)
    res = get_utes(UTEFilters())
    assert res.socios_frecuentes == []
    assert res.kpis.total_ute == 0


def test_union_temporal_tambien_es_una_ute():
    _sembrar(("UNIÓN TEMPORAL DE EMPRESAS GAMMA Y DELTA", 500.0, "2025-03-01", "Madrid"))
    assert get_utes(UTEFilters()).kpis.total_ute == 1
