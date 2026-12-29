"""Historial privado de comprobaciones y esfuerzo acumulado de la oferta."""

import json
from datetime import datetime
from decimal import Decimal
from typing import TypedDict

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows


class Esfuerzo(TypedDict):
    pursuit_id: int
    horas: Decimal | None
    coste_eur: Decimal | None
    coste_real_eur: Decimal | None


class Revision(Esfuerzo):
    evidencias: dict[str, int]
    doble: bool
    segunda: bool
    escenario: dict[str, object] | None
    revision: int
    created_at: datetime
    huella: str
    confirmada: bool
    firma: bool
    excepcion: str | None
    justificante_id: int | None
    oferta_id: int | None
    actor_user_id: int | None


def esfuerzos(organization_id: int) -> dict[int, Esfuerzo]:
    """Las horas son acumuladas: dos revisiones nunca suman dos veces."""
    with connect_read() as conn:
        cur = conn.execute(
            "SELECT DISTINCT ON (pursuit_id) pursuit_id, horas, coste_eur, coste_real_eur "
            "FROM pursuit_reviews WHERE organization_id = %s ORDER BY pursuit_id, revision DESC",
            (organization_id,),
        )
        return {r["pursuit_id"]: r for r in typed_rows(Esfuerzo, rows_to_dicts(cur))}


def historial(organization_id: int, pursuit_id: int) -> list[Revision]:
    with connect_read() as conn:
        cur = conn.execute(
            "SELECT pursuit_id, revision, created_at, actor_user_id, huella, confirmada, firma, excepcion, "
            "justificante_id, oferta_id, horas, coste_eur, coste_real_eur, "
            "evidencias, doble, segunda, escenario FROM pursuit_reviews "
            "WHERE organization_id = %s AND pursuit_id = %s ORDER BY revision DESC LIMIT 20",
            (organization_id, pursuit_id),
        )
        return typed_rows(Revision, rows_to_dicts(cur))


def guardar(
    organization_id: int,
    pursuit_id: int,
    user_id: int,
    *,
    version: int,
    revision: int,
    huella: str,
    confirmar: bool,
    firma: bool,
    excepcion: str | None,
    justificante_id: int | None,
    oferta_id: int | None,
    horas: Decimal | None,
    coste_eur: Decimal | None,
    coste_real_eur: Decimal | None,
    evidencias: dict[str, int],
    doble: bool,
    segunda: bool,
    escenario: str | None,
) -> bool:
    with connect() as conn:
        if not conn.execute(
            "SELECT id FROM pursuits WHERE organization_id = %s AND id = %s AND version = %s "
            "FOR UPDATE",
            (organization_id, pursuit_id, version),
        ).fetchone():
            return False
        for adjunto in {justificante_id, oferta_id, *evidencias.values()}:
            if (
                adjunto is not None
                and not conn.execute(
                    "SELECT id FROM pursuit_attachments WHERE organization_id = %s AND pursuit_id = %s "
                    "AND id = %s AND deleted_at IS NULL FOR SHARE",
                    (organization_id, pursuit_id, adjunto),
                ).fetchone()
            ):
                return False
        return (
            conn.execute(
                "INSERT INTO pursuit_reviews (organization_id, pursuit_id, actor_user_id, revision, "
                "huella, confirmada, firma, excepcion, justificante_id, oferta_id, horas, coste_eur, coste_real_eur, "
                "evidencias, doble, segunda, escenario) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb) "
                "ON CONFLICT DO NOTHING RETURNING revision",
                (
                    organization_id,
                    pursuit_id,
                    user_id,
                    revision + 1,
                    huella,
                    confirmar,
                    firma,
                    excepcion,
                    justificante_id,
                    oferta_id,
                    horas,
                    coste_eur,
                    coste_real_eur,
                    json.dumps(evidencias),
                    doble,
                    segunda,
                    escenario,
                ),
            ).fetchone()
            is not None
        )
