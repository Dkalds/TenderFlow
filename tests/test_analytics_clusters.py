"""Agrupación semántica de licitaciones: ``clustering_universe`` en SQL y sklearn sin dobles."""

from __future__ import annotations

import pytest

from services.analytics.clusters import ClustersFilters, get_clusters
from tests.analitica_comun import iso, sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")

_TITULOS = (
    "Mantenimiento sistema SAP S/4HANA financiero",
    "Implantacion Salesforce CRM atencion ciudadana",
    "Soporte Oracle base de datos y migracion",
)


def _sembrar_corpus(n: int, *, en_cataluna: int = 0) -> None:
    sembrar(
        *(
            {
                "id_externo": f"L{i:03d}",
                "titulo": f"{_TITULOS[i % 3]} expediente {i}",
                "organo_contratacion": f"Organo {i % 4}",
                "importe": 50_000.0 * (i % 5 + 1),
                "estado": "ADJ" if i % 2 else "PUB",
                "ccaa": "Cataluña" if i < en_cataluna else "Madrid",
                "fecha_publicacion": iso(-40 - i),
            }
            for i in range(n)
        ),
        tecnologia="SAP",
        cpv="72000000",
    )


def test_clusters_forma_etiquetas_y_determinismo():
    _sembrar_corpus(30)
    res = get_clusters(ClustersFilters(n_clusters=3))

    assert res.total == 30
    assert res.n_clusters_detectados == len(res.clusters) == 3
    assert res.silhouette is not None
    assert -1.0 <= res.silhouette <= 1.0
    for c in res.clusters:
        assert c.n > 0
        assert c.label
        assert c.importe_box is not None
        b = c.importe_box
        assert b.min <= b.q1 <= b.median <= b.q3 <= b.max
        assert c.items
        assert c.organo_dominante in {"Organo 0", "Organo 1", "Organo 2", "Organo 3"}
        assert c.cpv_dominante
    tamanos = [c.n for c in res.clusters]
    assert tamanos == sorted(tamanos, reverse=True)

    otra = get_clusters(ClustersFilters(n_clusters=3))
    assert [(c.cluster_id, c.n, c.label) for c in otra.clusters] == [
        (c.cluster_id, c.n, c.label) for c in res.clusters
    ]


def test_clusters_con_muy_pocas_filas_no_agrupa():
    _sembrar_corpus(5)
    res = get_clusters(ClustersFilters(n_clusters=3))
    assert res.total == 5
    assert res.clusters == []


def test_clusters_filtra_por_ccaa_antes_de_agrupar():
    _sembrar_corpus(30, en_cataluna=20)
    assert get_clusters(ClustersFilters(n_clusters=3, ccaa="Madrid")).total == 10
