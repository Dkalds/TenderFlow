"""Montajes que comparten los tests de `follows` (ADR-031). Necesitan Postgres."""

from __future__ import annotations

from typing import NamedTuple

from db.database import connect
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion

_ALTA = "2026-09-01T00:00:00+00:00"


class Seguidor(NamedTuple):
    user_id: int
    organization_id: int
    user_key: str


def crear_seguidor(correo: str) -> Seguidor:
    from shared.identity import user_key_from_email

    user_id, organizacion = crear_usuario_con_organizacion(correo)
    return Seguidor(user_id, organizacion, user_key_from_email(correo, user_id))


def crear_empresa(nombre: str) -> int:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
            "VALUES (%s, %s, %s) RETURNING empresa_id",
            (nombre, _ALTA, _ALTA),
        ).fetchone()
    return int(fila[0])


def favorito_sin_reflejar(quien: Seguidor, id_externo: str) -> None:
    """Un favorito que no pasó por la escritura doble: un backfill a medias."""
    sembrar_licitacion(id_externo, "Expediente de prueba")
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, created_at, "
            " organization_id, visibility) VALUES (%s, %s, %s, %s, %s, 'private')",
            (quien.user_key, quien.user_id, id_externo, _ALTA, quien.organization_id),
        )
