"""El previsto a fin de año de cada organización, guardado mes a mes (v258)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TypedDict

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows


class PrevistoMensualRow(TypedDict):
    #: Día 1 del mes.
    mes: date
    fin_previsto_eur: Decimal


def organizaciones_sin_previsto(mes: date) -> list[int]:
    """Organizaciones con alguna oportunidad que aún no tienen el previsto de ``mes``."""
    with connect_read() as conn:
        filas = conn.execute(
            "SELECT o.id FROM organizations o "
            "WHERE EXISTS (SELECT 1 FROM pursuits p WHERE p.organization_id = o.id) "
            "AND NOT EXISTS (SELECT 1 FROM previstos_mensuales m "
            "                WHERE m.organization_id = o.id AND m.mes = %s) "
            "ORDER BY o.id",
            (mes,),
        ).fetchall()
    return [int(fila[0]) for fila in filas]


def guardar(organization_id: int, mes: date, fin_previsto_eur: float) -> None:
    """Guarda el previsto de ``mes``. El primero manda: repetir la pasada no lo cambia."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO previstos_mensuales (organization_id, mes, fin_previsto_eur) "
            "VALUES (%s, %s, %s) ON CONFLICT (organization_id, mes) DO NOTHING",
            (organization_id, mes, fin_previsto_eur),
        )


def desde(organization_id: int, mes: date) -> list[PrevistoMensualRow]:
    """Los de la organización desde ``mes``, del más antiguo al último."""
    with connect_read() as conn:
        cur = conn.execute(
            "SELECT mes, fin_previsto_eur FROM previstos_mensuales "
            "WHERE organization_id = %s AND mes >= %s ORDER BY mes",
            (organization_id, mes),
        )
        return typed_rows(PrevistoMensualRow, rows_to_dicts(cur))
