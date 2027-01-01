"""Los filtros de competidores van en el ``WHERE`` de ``load_for_competitors``.

La resolución de identidad se prueba en ``tests/test_analytics_competitors.py``
con la carga sustituida; aquí la carga es la de verdad.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.repositories.adjudicaciones import AdjudicacionRepository
from services.analytics.competitors import CompetitorFilters, get_competitors
from tests.analitica_comun import dia, sembrar, sembrar_adjudicaciones

pytestmark = pytest.mark.usefixtures("tmp_db")


def _insert(
    lic_id: str,
    empresa: str,
    *,
    adjudicada_hace: int,
    importe_adjudicado: float = 90.0,
    sede: str = "Asturias",
    **licitacion,
) -> None:
    """Una licitación (SAP, adjudicada, Madrid salvo que se diga otra cosa) y su adjudicación.

    ``sede`` es la comunidad de quien gana, que es lo que guarda ``adjudicaciones.ccaa``.
    """
    lic = {"tecnologia": "SAP", "estado": "ADJ", "importe": 100.0, "ccaa": "Madrid", **licitacion}
    sembrar({"id_externo": lic_id, "fecha_publicacion": dia(-500), **lic})
    sembrar_adjudicaciones(
        {
            "licitacion_id": lic_id,
            "nombre": empresa,
            "importe_adjudicado": importe_adjudicado,
            "fecha_adjudicacion": dia(-adjudicada_hace),
            "ccaa": sede,
        }
    )


def _hace(dias: int):
    return (datetime.now(UTC) - timedelta(days=dias)).date()


@pytest.mark.parametrize(
    ("filtros", "total", "empresas"),
    [
        ({}, 3, {"Accenture", "Indra"}),
        ({"tecnologia": "SAP"}, 2, {"Accenture", "Indra"}),
        ({"estado": "ADJ"}, 1, {"Accenture"}),
        ({"estado": "ADJ,ANUL"}, 2, {"Accenture", "Indra"}),
        ({"importe_min": 150_000}, 1, {"Indra"}),
        ({"fecha_desde": _hace(20)}, 2, {"Accenture", "Indra"}),
        ({"fecha_hasta": _hace(50)}, 1, {"Accenture"}),
        ({"ccaa": "Cataluña"}, 1, {"Indra"}),
        ({"tecnologia": "SAP", "estado": "ADJ"}, 1, {"Accenture"}),
        ({"tecnologia": "ORACLE"}, 0, set()),
    ],
    ids=lambda v: "-".join(v) or "sin_filtros" if isinstance(v, dict) else "",
)
def test_filtros_de_competidores(filtros, total, empresas):
    _insert("CF-01", "Accenture", adjudicada_hace=10, importe=100_000.0)
    _insert(
        "CF-02",
        "Accenture",
        adjudicada_hace=100,
        tecnologia="SALESFORCE",
        estado="PUB",
        importe=50_000.0,
    )
    _insert("CF-03", "Indra", adjudicada_hace=5, estado="ANUL", importe=200_000.0, ccaa="Cataluña")

    res = get_competitors(CompetitorFilters(**filtros))

    assert res.total_adjudicaciones == sum(c.count for c in res.competitors) == total
    assert {c.nombre for c in res.competitors} == empresas


def test_el_cpv_se_filtra_antes_del_tope_de_filas():
    """Con el filtro después del ``LIMIT``, el tope se gastaba en otro CPV más reciente."""
    _insert("CPV-72", "Indra", adjudicada_hace=30, cpv="72260000")
    _insert("CPV-48", "Accenture", adjudicada_hace=1, cpv="48000000")

    filas = AdjudicacionRepository().load_for_competitors(cpv_prefijo="72", limit=1)

    assert [f["licitacion_id"] for f in filas] == ["CPV-72"]


def test_presupuesto_efectivo_prefiere_la_base_sin_iva():
    """La baja se mide contra la misma base que ``VALID_PAIR_LOTE`` (ADR-032 §B)."""
    _insert(
        "CF-IVA",
        "Accenture",
        adjudicada_hace=10,
        importe=121_000.0,
        importe_base_sin_iva=100_000.0,
        importe_adjudicado=80_000.0,
    )

    (fila,) = AdjudicacionRepository().load_for_competitors()
    assert fila["presupuesto_efectivo"] == pytest.approx(100_000.0)


def test_la_comunidad_es_la_del_contrato_y_no_la_sede_de_quien_gana():
    _insert("CC-1", "Accenture", adjudicada_hace=1, ccaa="Andalucía", sede="Madrid")

    assert AdjudicacionRepository().load_for_competitors(ccaa="Madrid") == []
    (celda,) = get_competitors(CompetitorFilters(ccaa="Andalucía")).heatmap_ccaa
    assert (celda.ccaa, celda.empresa) == ("Andalucía", "Accenture")


def test_varias_ccaa_separadas_por_comas():
    for i, ccaa in enumerate(("Madrid", "Galicia", "Aragón")):
        _insert(f"CC-{i}", f"Empresa {ccaa}", adjudicada_hace=i, ccaa=ccaa)

    filas = AdjudicacionRepository().load_for_competitors(ccaa="Madrid,Galicia")

    assert [f["ccaa"] for f in filas] == ["Madrid", "Galicia"]
