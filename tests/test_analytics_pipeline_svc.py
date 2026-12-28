"""Ventana de vencimientos: ``services.analytics.pipeline.get_pipeline``."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from services.analytics.pipeline import PipelineFilters, PipelineResult, get_pipeline
from tests.analitica_comun import iso, sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")


def _sembrar(*filas: tuple[str, float | None], **campos) -> None:
    """Licitaciones publicadas, por ``(id, días hasta el límite)``."""
    base = {
        "estado": "PUB",
        "fecha_publicacion": iso(-30),
        "importe": 100_000.0,
        "ccaa": "Madrid",
    }
    sembrar(
        *(
            {"id_externo": id_externo, "fecha_limite": None if dias is None else iso(dias)}
            for id_externo, dias in filas
        ),
        **{**base, **campos},
    )


def _pipeline(**filtros) -> PipelineResult:
    return get_pipeline(PipelineFilters(**{"dias": 30, "limit": 50, **filtros}))


@pytest.mark.parametrize(
    "filas",
    [(), [("SIN-LIMITE", None)], [("VENC-1", -5), ("VENC-2", -10), ("VENC-3", -1)]],
    ids=["vacio", "sin_fecha_limite", "todo_vencido"],
)
def test_sin_nada_en_plazo_devuelve_los_valores_por_defecto(filas):
    _sembrar(*filas)

    result = _pipeline()

    assert result.total_en_plazo == 0
    assert result.vencen_7d == 0
    assert result.vencen_30d == 0
    assert result.valor_total == 0.0
    assert result.upcoming == []
    assert result.por_horizonte == []


def test_horizontes_y_conteos_de_vencimiento():
    _sembrar(("D45", 45), ("D3", 3), ("D100", 100), ("D29", 29), ("D10", 10), ("D6", 6))

    result = _pipeline(dias=120)

    assert result.total_en_plazo == 6
    assert result.vencen_7d == 2
    assert result.vencen_30d == 4
    assert {h.horizonte: h.count for h in result.por_horizonte} == {
        "<7d": 2,
        "7-30d": 2,
        "30-90d": 1,
        "90+d": 1,
    }
    # De lo más urgente a lo menos.
    assert [e.id_externo for e in result.upcoming] == ["D3", "D6", "D10", "D29", "D45", "D100"]


def test_los_horizontes_sin_filas_salen_a_cero():
    _sembrar(("BK-1", 5))
    assert {h.horizonte: h.count for h in _pipeline(dias=120).por_horizonte} == {
        "<7d": 1,
        "7-30d": 0,
        "30-90d": 0,
        "90+d": 0,
    }


def test_un_importe_nulo_figura_y_no_suma():
    _sembrar(("NULO-1", 5), ("NULO-2", 10), importe=None)
    _sembrar(("CON-IMPORTE", 8), importe=200_000.0)
    _sembrar(("OTRO", 20), importe=300_000.0)

    result = _pipeline()

    assert result.total_en_plazo == 4
    assert result.valor_total == 500_000.0
    assert {e.id_externo for e in result.upcoming if e.importe is None} == {"NULO-1", "NULO-2"}


def _doble_de_score(bandas: dict[str, str]):
    """``score_dataframe`` con la banda fijada por id (Tibia si no se dice otra)."""
    puntos = {"Caliente": 80, "Atractiva": 60, "Tibia": 30}

    def _fn(_base_df, target_df, *, importe_percentiles=None):
        ids = target_df["id_externo"].astype(str).tolist()
        band = [bandas.get(i, "Tibia") for i in ids]
        return pd.DataFrame({"id_externo": ids, "score": [puntos[b] for b in band], "band": band})

    return patch("services.analytics.pipeline.score_dataframe", side_effect=_fn)


def test_score_y_banda_llegan_a_cada_entrada_y_a_los_conteos():
    _sembrar(("SC-1", 5), ("SC-2", 10), ("SC-3", 15))
    _sembrar(("SC-4", 20), importe=50_000.0)

    with _doble_de_score({"SC-1": "Caliente", "SC-2": "Atractiva", "SC-4": "Caliente"}):
        result = _pipeline()

    assert [(e.id_externo, e.score, e.band) for e in result.upcoming] == [
        ("SC-1", 80, "Caliente"),
        ("SC-2", 60, "Atractiva"),
        ("SC-3", 30, "Tibia"),
        ("SC-4", 80, "Caliente"),
    ]
    assert result.calientes == 2
    assert result.valor_calientes == 150_000.0


def test_limit_recorta_upcoming_y_no_los_conteos():
    ids = [f"LIM-{i}" for i in range(10)]
    _sembrar(*((id_externo, i + 1) for i, id_externo in enumerate(ids)))

    with _doble_de_score(dict.fromkeys(ids, "Caliente")):
        result = _pipeline(limit=2)

    assert len(result.upcoming) == 2
    assert result.total_en_plazo == 10
    assert result.calientes == 10


@pytest.mark.parametrize(
    ("filtros", "campos"),
    [
        ({"ccaa": "Cataluña"}, {"ccaa": "Cataluña"}),
        ({"q": "sap"}, {"titulo": "Suministro de licencias SAP"}),
        ({"importe_min": 200_000.0}, {"importe": 500_000.0}),
        ({"estado": "EV"}, {"estado": "EV"}),
    ],
    ids=["ccaa", "q", "importe_min", "estado"],
)
def test_filtros_globales(filtros, campos):
    _sembrar(("RESTO", 5))
    _sembrar(("ESPERADA", 5), **campos)

    result = _pipeline(**filtros)

    assert result.total_en_plazo == 1
    assert result.upcoming[0].id_externo == "ESPERADA"
