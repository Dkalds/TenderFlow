"""``shared/dto``: propiedades de los DTOs que no dependen de una ruta.

El contrato API↔web de licitaciones, adjudicaciones, clusters y KPIs se verifica en
``tests/test_contract_dto.py``.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

import shared.dto as dto
from shared.dto import (
    LicitacionPublica,
    LotePublico,
    PaginatedResponse,
    PursuitDetail,
    PursuitSummary,
)

_MINIMA = {"ref": "r", "expediente": "X", "titulo": "T", "fuente": "placsp"}


def test_licitacion_publica_optional_fields():
    publica = LicitacionPublica(**_MINIMA)
    assert publica.importe is None
    assert publica.ccaa is None
    assert publica.descripcion is None
    assert publica.lotes == []


@pytest.mark.parametrize("campo", list(_MINIMA))
def test_licitacion_publica_no_sale_sin_sus_campos_obligatorios(campo):
    with pytest.raises(ValidationError) as exc:
        LicitacionPublica(**{k: v for k, v in _MINIMA.items() if k != campo})
    assert [e["loc"] for e in exc.value.errors()] == [(campo,)]


@pytest.mark.parametrize(
    ("modelo", "campos"), [(LicitacionPublica, _MINIMA), (LotePublico, {"numero": "1"})]
)
def test_importe_negativo_rechazado(modelo, campos):
    """Un importe negativo no puede publicarse como si fuera un dato de mercado."""
    with pytest.raises(ValidationError, match="importe"):
        modelo(**campos, importe=-1.0)


def test_el_detalle_de_una_oportunidad_extiende_al_resumen():
    """Si dejara de heredar, la ficha perdería campos que el listado sí trae."""
    assert issubclass(PursuitDetail, PursuitSummary)
    extra = set(PursuitDetail.model_fields) - set(PursuitSummary.model_fields)
    assert {"events", "adjudicacion"} <= extra


def test_paginated_response_total_desconocido():
    """``total = -1`` es parte del contrato: la página vale, el conteo no se hizo."""
    resp = PaginatedResponse[LicitacionPublica](items=[], total=-1, limit=50, offset=0)
    assert resp.total == -1


def test_from_attributes_orm_compat():
    """Los repositorios los construyen desde filas, con sus columnas vacías a ``None``."""
    nulos = dict.fromkeys(LicitacionPublica.model_fields) | {"lotes": []}
    fila = SimpleNamespace(**nulos | _MINIMA | {"importe": 100.0})
    publica = LicitacionPublica.model_validate(fila)
    assert publica.ref == "r"
    assert publica.importe == pytest.approx(100.0)


def test_pg_datetime_acepta_iso_8601():
    publica = LicitacionPublica(
        **_MINIMA,
        fecha_publicacion="2024-01-15T10:00:00Z",
        fecha_limite="2024-02-01T00:00:00+00:00",
    )
    assert isinstance(publica.fecha_publicacion, datetime)
    assert isinstance(publica.fecha_limite, datetime)
    assert publica.fecha_publicacion.year == 2024


def test_search_request_ya_no_vive_en_shared():
    """Con dos homónimos en el esquema, FastAPI los renombraría y rompería el cliente TS."""
    assert not hasattr(dto, "SearchRequest"), (
        "shared/dto.py vuelve a definir SearchRequest, homónimo del de "
        "api/routes/licitaciones.py. Ver el ratchet _HOMONIMOS_TOLERADOS."
    )
