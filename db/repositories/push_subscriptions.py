"""Dispositivos que reciben los avisos push de cada persona (v255).

Un dispositivo es un navegador con la sesión iniciada: una fila por sesión. Cerrar la
sesión lo da de baja; que caduque, no, hasta que se purga (``db/sessions.py``).

El ``endpoint`` es una URL que deja escribir en ese navegador a quien la tenga. No sale
de aquí más que hacia el servicio push: ni a los logs, ni al export, ni al MCP.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TypedDict

from db.connection import _PgConnAdapter
from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows

#: Dispositivos por persona. Al pasarse se va el que lleva más tiempo sin abrirse.
MAX_DISPOSITIVOS = 10


class Dispositivo(TypedDict):
    id: int
    user_id: int
    endpoint: str
    p256dh: str
    auth: str


_COLS = "SELECT id, user_id, endpoint, p256dh, auth FROM push_subscriptions "


def guardar(user_id: int, session_hash: str, *, endpoint: str, p256dh: str, auth: str) -> None:
    """Alta idempotente del navegador de esa sesión.

    Un navegador tiene una sola dirección: si ya estaba, con otra sesión o a nombre de
    otra persona, pasa a quien la manda ahora.
    """
    with connect() as c:
        c.execute(
            "DELETE FROM push_subscriptions WHERE session_hash = %s AND endpoint <> %s",
            (session_hash, endpoint),
        )
        c.execute(
            "INSERT INTO push_subscriptions (user_id, session_hash, endpoint, p256dh, auth) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (endpoint) DO UPDATE SET "
            "user_id = excluded.user_id, session_hash = excluded.session_hash, "
            "p256dh = excluded.p256dh, auth = excluded.auth",
            (user_id, session_hash, endpoint, p256dh, auth),
        )
        c.execute(
            "DELETE FROM push_subscriptions WHERE id IN ("
            " SELECT p.id FROM push_subscriptions p JOIN sessions s ON s.token_hash = p.session_hash"
            " WHERE p.user_id = %s ORDER BY s.created_at DESC OFFSET %s)",
            (user_id, MAX_DISPOSITIVOS),
        )


def de_sesion(user_id: int, session_hash: str) -> Dispositivo | None:
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(_COLS + "WHERE user_id = %s AND session_hash = %s", (user_id, session_hash))
        )
    return next(iter(typed_rows(Dispositivo, filas)), None)


def de_personas(user_ids: Collection[int]) -> dict[int, list[Dispositivo]]:
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(_COLS + "WHERE user_id = ANY(%s) ORDER BY id", (list(user_ids),))
        )
    por_persona: dict[int, list[Dispositivo]] = {}
    for fila in typed_rows(Dispositivo, filas):
        por_persona.setdefault(fila["user_id"], []).append(fila)
    return por_persona


def anotar_envio(dispositivo_id: int) -> None:
    with connect() as c:
        c.execute(
            "UPDATE push_subscriptions SET ultimo_envio_at = now() WHERE id = %s",
            (dispositivo_id,),
        )


def borrar(dispositivo_id: int) -> None:
    """El servicio push dice que ese navegador ya no está (404 o 410)."""
    with connect() as c:
        c.execute("DELETE FROM push_subscriptions WHERE id = %s", (dispositivo_id,))


def borrar_de_sesion(user_id: int, session_hash: str) -> None:
    with connect() as c:
        c.execute(
            "DELETE FROM push_subscriptions WHERE user_id = %s AND session_hash = %s",
            (user_id, session_hash),
        )


def dar_de_baja(conexion: _PgConnAdapter, user_id: int, salvo_sesion: str | None = None) -> None:
    """Los dispositivos de una persona, en la transacción que cierra sus sesiones.

    Por persona y no por las sesiones que se cierran: la de un móvil perdido puede haber
    caducado ya, y seguiría recibiendo.
    """
    conexion.execute(
        "DELETE FROM push_subscriptions WHERE user_id = %s AND session_hash IS DISTINCT FROM %s",
        (user_id, salvo_sesion),
    )


def borrar_de_usuario(user_id: int) -> None:
    """Lo llama el borrado GDPR."""
    with connect() as c:
        dar_de_baja(c, user_id)


def exportar_de_usuario(user_id: int) -> list[dict[str, object]]:
    """Sus dispositivos para el export RGPD: el servicio que los avisa, no su dirección."""
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT split_part(endpoint, '/', 3) AS servicio, created_at::text, "
                "ultimo_envio_at::text FROM push_subscriptions WHERE user_id = %s ORDER BY id",
                (user_id,),
            )
        )
