"""``services/partners.py``: grafo de partners y rankings."""

from __future__ import annotations

import pandas as pd
import pytest

from services.partners import build_partnership_graph, segment_winners, suggest_partners

_BASE = {
    "organo_contratacion": "ORGANO1",
    "importe_adjudicado": 100_000,
    "ccaa": "Madrid",
    "cpv": "45000000",
    "titulo": "Obra genérica",
    "es_ute": False,
    "es_pyme": 0,
    "fecha_adjudicacion": "2024-01-15",
}


def _adjudicaciones(*filas: dict) -> pd.DataFrame:
    """Un DataFrame de adjudicaciones; cada fila trae ``nombre`` y lo que cambie de ``_BASE``."""
    completas = [
        {
            **_BASE,
            "id": i,
            "nombre_canonico": fila["nombre"],
            "empresa_key": fila["nombre"].lower(),
            **fila,
        }
        for i, fila in enumerate(filas)
    ]
    columnas = ["id", "nombre", "nombre_canonico", "empresa_key", *_BASE]
    df = pd.DataFrame(completas, columns=columnas)
    df["fecha_adjudicacion"] = pd.to_datetime(df["fecha_adjudicacion"])
    return df


def _utes(*nombres: str) -> pd.DataFrame:
    return _adjudicaciones(*({"nombre": f"UTE {n}", "es_ute": True} for n in nombres))


@pytest.mark.parametrize(
    ("adj", "min_contratos"),
    [
        pytest.param(_adjudicaciones(), 1, id="vacio"),
        pytest.param(_adjudicaciones({"nombre": "ACME"}), 1, id="sin_utes"),
        pytest.param(_utes("X / Y"), 2, id="por_debajo_del_minimo"),
    ],
)
def test_grafo_vacio(adj, min_contratos):
    assert build_partnership_graph(adj, min_contratos=min_contratos) == {"nodes": [], "edges": []}


def test_dos_utes_de_las_mismas_empresas_acumulan_contratos_e_importe():
    """Con dos nodos no hay agrupación que mostrar: ``community`` es ``None``."""
    adj = _utes("ACME / BETA", "ACME / BETA")
    adj["importe_adjudicado"] = [100_000, 200_000]
    grafo = build_partnership_graph(adj)
    acumulado = {"contratos": 2, "importe": 300_000.0}
    assert sorted(grafo["nodes"], key=lambda n: n["name"]) == [
        {"name": "ACME", **acumulado, "community": None},
        {"name": "BETA", **acumulado, "community": None},
    ]
    assert grafo["edges"] == [{"source": "ACME", "target": "BETA", **acumulado}]


def test_dos_triadas_desconectadas_son_dos_comunidades():
    pares = ["A / B", "B / C", "A / C", "X / Y", "Y / Z", "X / Z"]
    grafo = build_partnership_graph(_utes(*pares, *pares))
    comunidad = {n["name"]: n["community"] for n in grafo["nodes"]}
    assert None not in comunidad.values()
    assert comunidad["A"] == comunidad["B"] == comunidad["C"]
    assert comunidad["X"] == comunidad["Y"] == comunidad["Z"]
    assert comunidad["A"] != comunidad["X"]


# Un CPV no es texto libre: como subcadena, «72» casaba con «lote 72».
@pytest.mark.parametrize("filtro", [{"ccaa": "Madrid"}, {"cpv_prefijo": "72"}])
def test_suggest_partners_filtra_por_ccaa_y_por_prefijo_de_cpv(filtro):
    adj = _adjudicaciones(
        {"nombre": "ACME", "cpv": "72200000", "titulo": "Desarrollo"},
        {"nombre": "BETA", "ccaa": "Cataluña", "titulo": "Obra del lote 72"},
    )
    assert list(suggest_partners(adj, **filtro)["empresa"]) == ["ACME"]


def test_suggest_partners_sin_coincidencias():
    assert suggest_partners(_adjudicaciones({"nombre": "ACME"}), ccaa="Cataluña").empty


def test_segment_winners_da_las_de_mas_importe():
    importes = {"SMALL": 10_000, "BIG": 999_000, "MEDIUM": 50_000}
    adj = _adjudicaciones(
        *({"nombre": n, "importe_adjudicado": importe} for n, importe in importes.items())
    )
    assert list(segment_winners(adj, top_n=2)["empresa_key"]) == ["big", "medium"]


def test_segment_winners_sin_adjudicaciones():
    assert segment_winners(_adjudicaciones()).empty
