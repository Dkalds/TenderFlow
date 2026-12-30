"""Filtros de query que comparten ``analytics.py`` y ``_analytics_resumen.py``."""

from __future__ import annotations

from typing import Annotated

from fastapi import Query

Texto = Annotated[
    str | None, Query(max_length=200, description="Free-text search (titulo, organo, id)")
]
ImporteMax = Annotated[
    float | None, Query(ge=0, description="Importe de licitación máximo, en euros (inclusive)")
]
Provincia = Annotated[
    str | None, Query(max_length=200, description="Provincia (multi-valor, separadas por comas)")
]
Procedimiento = Annotated[
    str | None,
    Query(
        max_length=100,
        description="Código CODICE de procedimiento (multi-valor); se compara normalizado",
    ),
]
