"""Los dos bordes que repite cada pantalla: filtros hacia ``db/`` y filas hacia el DTO."""

from __future__ import annotations

from dataclasses import fields
from typing import Any

import pandas as pd
from pydantic import BaseModel

from db.repositories.aggregates import LicitacionesFilters

_CAMPOS = {campo.name for campo in fields(LicitacionesFilters)}


def to_repo_filters(filters: BaseModel) -> LicitacionesFilters:
    """Los campos homónimos de ``filters``, con las fechas en ISO.

    Un campo que el DTO de la pantalla no declara es un filtro que no se aplica.
    """
    return LicitacionesFilters(**filters.model_dump(mode="json", include=_CAMPOS))


# Any: celdas crudas de pandas; el tipo lo valida Pydantic al construir el modelo.
def filas_sin_nulos(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Las filas como diccionarios, con ``None`` en vez de NaN/NaT, que Pydantic rechaza."""
    objetos = df.astype(object).where(df.notna(), None)
    return [dict(zip(df.columns, fila, strict=True)) for fila in objetos.to_numpy()]
