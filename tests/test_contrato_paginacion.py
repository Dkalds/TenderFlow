"""Contrato de paginación común del API y cota de la serie de ``trends``.

``trends`` no se pagina por filas: su serie escala con el rango de fechas, así
que el contrato es la granularidad del roll-up más un techo de puntos que la
respuesta declara.
"""

from __future__ import annotations

import importlib
import inspect

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api.pagination import PageParams, pagina
from api.routes.licitaciones import listado
from services.analytics.trends import (
    MAX_TREND_POINTS,
    TrendPoint,
    TrendsFilters,
    TrendsResult,
    _clip_series,
)
from shared.dto import MAX_PAGE_LIMIT, CursorPaginatedResponse, PaginatedResponse


def test_los_sobres_conservan_sus_campos():
    """``web/src/generated/api.d.ts`` declara estas claves: cambiar una lo rompe."""
    assert set(PaginatedResponse.model_fields) == {
        "total",
        "limit",
        "offset",
        "items",
        "deprecation_notice",
    }
    assert set(CursorPaginatedResponse.model_fields) == {
        "items",
        "next_cursor",
        "has_more",
        "limit",
    }


def test_licitaciones_usa_el_envelope_compartido():
    """``Pagina`` es la misma clase con su nombre corto (docs/api-design.md)."""
    assert listado.Pagina is PaginatedResponse
    assert issubclass(listado.CursorPaginatedResponseWithTotal, CursorPaginatedResponse)


@pytest.fixture(scope="module")
def cliente() -> TestClient:
    app = FastAPI()

    @app.get("/cosas")
    def _listar(page: PageParams = Depends(pagina(25))) -> dict[str, int]:
        return {"limit": page.limit, "offset": page.offset}

    return TestClient(app)


@pytest.mark.parametrize(
    ("query", "limit", "offset"),
    [
        ("", 25, 0),
        ("limit=7&offset=14", 7, 14),
        ("limit=500", 500, 0),
        (f"offset={2**63 - 1}", 25, 2**63 - 1),
    ],
)
def test_dependencia_acepta(cliente: TestClient, query: str, limit: int, offset: int):
    assert cliente.get(f"/cosas?{query}").json() == {"limit": limit, "offset": offset}


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=501",
        "limit=abc",
        "offset=-1",
        # Por encima de `bigint` la consulta lanzaba `NumericValueOutOfRange`: un 500.
        f"offset={2**63}",
    ],
)
def test_dependencia_rechaza_fuera_del_contrato(cliente: TestClient, query: str):
    """El tope es `MAX_PAGE_LIMIT` para todas: no hay tope propio por ruta."""
    assert cliente.get(f"/cosas?{query}").status_code == 422


@pytest.mark.parametrize("default", [0, MAX_PAGE_LIMIT + 1])
def test_un_default_fuera_de_rango_falla_al_registrar(default: int):
    """Si no, toda petición sin `limit` a esa ruta respondería 422."""
    with pytest.raises(ValueError):
        pagina(default)


@pytest.mark.parametrize(
    ("modulo", "funcion", "default"),
    [
        ("api.routes.licitaciones.listado", "list_licitaciones", 50),
        ("api.routes.licitaciones.adjudicaciones", "list_adjudicaciones", 50),
        ("api.routes.competitive", "get_adjudicaciones_empresa", 25),
        ("api.routes.pursuits", "get_pursuits", 50),
        ("api.routes.pursuits", "get_pursuit_comments", 200),
        ("api.routes.radar", "get_proximas", 50),
        ("api.routes.empresas", "list_empresas", 50),
    ],
)
def test_la_primera_ola_usa_la_dependencia_compartida(modulo: str, funcion: str, default: int):
    firma = inspect.signature(getattr(importlib.import_module(modulo), funcion))
    assert "limit" not in firma.parameters and "offset" not in firma.parameters
    dependencia = firma.parameters["page"].default.dependency
    assert dependencia.__qualname__ == "pagina.<locals>._page_params"
    assert inspect.signature(dependencia).parameters["limit"].default.default == default


@pytest.mark.parametrize("sobran", [-1, 0, 25])
def test_la_serie_se_recorta_por_la_cabeza_solo_si_pasa_del_techo(sobran: int):
    serie = [
        TrendPoint(period=f"p{i:05d}", count=1, importe=1.0)
        for i in range(MAX_TREND_POINTS + sobran)
    ]
    recorte, truncada = _clip_series(serie)
    # La cola, no la cabeza: los puntos viejos son los sacrificables.
    assert recorte == serie[max(sobran, 0) :]
    assert truncada is (sobran > 0)


def test_diez_anos_a_granularidad_diaria_caben_en_el_techo():
    assert MAX_TREND_POINTS >= 3650


def test_trends_documenta_la_granularidad_y_el_recorte():
    group_by = TrendsFilters.model_fields["group_by"]
    assert group_by.default == "month"
    assert "roll-up" in (group_by.description or "")
    assert TrendsResult.model_fields["serie_truncada"].description is not None
    vacio = TrendsResult()
    assert (vacio.group_by, vacio.serie_truncada) == ("month", False)
