"""Contrato de los modelos de respuesta que consume ``web/src/generated/api.d.ts``.

Un renombre de campo, un cambio de tipo o una colisión de nombres rompe el
frontend en runtime sin que mypy ni tsc digan una palabra. Se comprueba contra
el esquema OpenAPI de la app real, sin base de datos.
"""

from __future__ import annotations

import inspect
import sys
from typing import Any

import pytest
from pydantic import BaseModel

import shared.dto as shared_dto
from api.app import app
from api.routes.licitaciones import AdjudicacionSummary, LicitacionDetail, LicitacionSummary
from services.analytics.clusters import ClusterEntry
from services.analytics.organo_detail import OrganoKpis


@pytest.fixture(scope="module")
def schema_components() -> dict[str, Any]:
    components: dict[str, Any] = app.openapi()["components"]["schemas"]
    return components


def test_openapi_has_no_module_prefixed_schema_names(schema_components: dict[str, Any]) -> None:
    """Ningún componente puede llevar el prefijo de módulo de FastAPI.

    Con dos modelos homónimos en el esquema, FastAPI los renombra
    (``api__routes__licitaciones__LicitacionSummary``) y el cliente TypeScript se
    reescribe entero. La solución es renombrar uno, no regenerar el cliente.
    """
    prefixed = sorted(name for name in schema_components if "__" in name)
    assert prefixed == [], f"componentes desambiguados por colisión de nombres: {prefixed}"


def _modelos(module: Any) -> dict[str, type[BaseModel]]:
    return {
        name: obj
        for name, obj in vars(module).items()
        if inspect.isclass(obj) and issubclass(obj, BaseModel)
    }


def test_shared_dto_does_not_shadow_route_models() -> None:
    """``shared.dto`` no puede redefinir el nombre de un modelo de ruta.

    Mientras solo uno alcance el esquema no pasa nada, y el test de arriba no lo
    ve; el día que una ruta use el de ``shared``, se renombran los dos.
    """
    compartidos = {
        name
        for name, obj in _modelos(shared_dto).items()
        if obj.__module__.startswith(f"{shared_dto.__name__}.")
    }
    # Importar `api.app` ya cargó todas las rutas.
    rutas = {n: m for n, m in sys.modules.items() if n.startswith("api.routes.") and m}
    definidos = {
        name: mod_name
        for mod_name, module in rutas.items()
        for name, obj in _modelos(module).items()
        if obj.__module__ == mod_name
    }
    assert compartidos and definidos, "sin modelos que comparar el test pasaría vacío"
    assert {n: definidos[n] for n in compartidos & definidos.keys()} == {}


@pytest.mark.parametrize(
    ("modelo", "obligatorios", "opcionales"),
    [
        (LicitacionSummary, {"id_externo", "titulo"}, {"importe", "ccaa", "tecnologia"}),
        (
            LicitacionDetail,
            {"id_externo", "titulo"},
            {*LicitacionSummary.model_fields, "descripcion", "tipo_contrato", "fecha_extraccion"},
        ),
        # El frontend enlaza la fila por ``id`` y pinta ``nombre`` sin comprobar nulos.
        (AdjudicacionSummary, {"id", "licitacion_id", "nombre"}, {"nif", "importe_adjudicado"}),
        (
            ClusterEntry,
            {"cluster_id", "label", "n", "importe_medio", "importe_total"},
            {"items"},
        ),
    ],
)
def test_el_componente_es_el_modelo_de_la_ruta(
    schema_components: dict[str, Any],
    modelo: type[BaseModel],
    obligatorios: set[str],
    opcionales: set[str],
) -> None:
    """Campo a campo: «el nombre está» no es «apunta a lo que el frontend cree»."""
    componente = schema_components[modelo.__name__]
    assert set(componente["properties"]) == set(modelo.model_fields)
    assert set(componente["required"]) == obligatorios
    assert opcionales <= set(modelo.model_fields)


@pytest.mark.parametrize("modelo", ["LicitacionSummary", "LicitacionDetail"])
def test_las_fechas_viajan_como_string(schema_components: dict[str, Any], modelo: str) -> None:
    """Como las devuelve el repositorio: sin ``format: date-time`` en el cliente."""
    props = schema_components[modelo]["properties"]
    fechas = {campo: props[campo]["anyOf"] for campo in props if campo.startswith("fecha_")}

    assert {"fecha_publicacion", "fecha_limite"} <= fechas.keys()
    assert all(tipos == [{"type": "string"}, {"type": "null"}] for tipos in fechas.values()), fechas


@pytest.mark.parametrize(
    "nombre",
    [
        "PaginatedResponse_LicitacionSummary_",
        "PaginatedResponse_AdjudicacionSummary_",
        # Con `total` opcional desde el 2026-09-19 (RFC 2026-09-06).
        "CursorPaginatedResponseWithTotal_LicitacionSummary_",
        "CursorPaginatedResponse_AuditEntryOut_",
    ],
)
def test_paginated_component_names_are_stable(
    schema_components: dict[str, Any], nombre: str
) -> None:
    """``api.d.ts`` referencia los envelopes por su nombre literal."""
    assert nombre in schema_components


def test_kpis_defaults() -> None:
    """En cero y no en ``None``: con ``null`` el tablero pinta «—» en vez de «0»."""
    kpis = OrganoKpis()
    assert (kpis.total_licitaciones, kpis.importe_total, kpis.importe_medio) == (0, 0, 0)
    assert kpis.lead_time_medio is None
