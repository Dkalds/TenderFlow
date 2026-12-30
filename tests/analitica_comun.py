"""Siembra de licitaciones y adjudicaciones para los tests de ``services.analytics``.

Necesita Postgres (``tmp_db``/``api_db``): escribe por ``db.upsert``, como la ingesta.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any


def iso(dias: float = 0) -> str:
    """Instante ISO 8601 en UTC a ``dias`` de ahora (negativo, en el pasado)."""
    return (datetime.now(UTC) + timedelta(days=dias)).isoformat()


def dia(dias: float = 0) -> str:
    """Como ``iso``, solo la fecha."""
    return iso(dias)[:10]


def sembrar(*filas: dict[str, Any], **comunes: Any) -> None:
    """Inserta licitaciones: ``comunes`` va en todas y cada fila añade o pisa campos."""
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones([Licitacion(**{"titulo": "Contrato TI", **comunes, **f}) for f in filas])


def sembrar_adjudicaciones(*filas: dict[str, Any]) -> None:
    """Inserta adjudicaciones de licitaciones que ya existen."""
    from db.upsert import Adjudicacion, replace_adjudicaciones_batch

    por_licitacion: dict[str, list[Adjudicacion]] = {}
    for fila in filas:
        por_licitacion.setdefault(fila["licitacion_id"], []).append(Adjudicacion(**fila))
    _total, _descartadas, fallidas = replace_adjudicaciones_batch(por_licitacion)
    assert fallidas == 0
