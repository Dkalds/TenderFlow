"""SQL de los cambios que se encienden y apagan solos (``scheduler/jobs/cambios_solos.py``)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from db import registros_mantenimiento as registros
from db.connection import fila_obligatoria
from db.database import connect, connect_read, now_utc_iso
from db.feature_flags import FLAGS_DECLARADAS

#: Lo que ``ops_events`` conserva (``scheduler/healthcheck.py``).
_VENTANA = timedelta(days=30)


def serie_diaria(evento: str) -> list[tuple[date, float]]:
    """El peor valor de cada día con medición, del más nuevo al más viejo."""
    desde = (datetime.now(UTC) - _VENTANA).isoformat()
    with connect_read() as c:
        # `ts` es texto ISO en UTC: sus diez primeros caracteres son el día.
        filas = c.execute(
            "SELECT left(ts, 10), max(value) FROM ops_events "
            "WHERE event_type = %s AND ts >= %s AND value IS NOT NULL GROUP BY 1 ORDER BY 1 DESC",
            (evento, desde),
        ).fetchall()
    return [(date.fromisoformat(dia), float(valor)) for dia, valor in filas]


def indices_sin_servir(nombres: Sequence[str]) -> list[str]:
    """Los de ``nombres`` que no existen o quedaron a medio crear."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT n FROM unnest(%s::text[]) AS n "
            "LEFT JOIN pg_index i ON i.indexrelid = to_regclass(n) "
            "WHERE i.indisvalid IS NOT TRUE",
            (list(nombres),),
        ).fetchall()
    return [str(f[0]) for f in filas]


def sesion_en_utc() -> bool:
    """¿Es una fecha sin hora la medianoche UTC, en invierno y en verano?

    Así se comparan los filtros de fecha con las columnas nuevas. Por el efecto y no
    por el nombre de la zona, que puede ser ``UTC`` o ``Etc/UTC``.
    """
    with connect_read() as c:
        fila = fila_obligatoria(
            c.execute(
                "SELECT DATE '2026-01-01' = TIMESTAMPTZ '2026-01-01 00:00+00' "
                "AND DATE '2026-07-01' = TIMESTAMPTZ '2026-07-01 00:00+00'"
            )
        )
    return bool(fila[0])


def vigente(flag: str) -> bool | None:
    """Encendida para todos, apagada, o ``None`` si está encendida solo para algunos."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT enabled, rollout_pct FROM feature_flags WHERE name = %s", (flag,)
        ).fetchone()
    if fila is None or not fila[0]:
        return False
    return True if int(fila[1] or 0) >= 100 else None


def poner(flag: str, *, encendida: bool, motivo: str) -> None:
    """Cambia la flag y apunta que fue el proceso, en la misma transacción.

    Sin ese apunte, la siguiente pasada tomaría el valor por el de una persona.
    Conserva la descripción y los correos de la fila que hubiera.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO feature_flags "
            "(name, enabled, rollout_pct, user_emails, description, updated_at) "
            "VALUES (%s, %s, 100, '', %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET enabled = excluded.enabled, "
            "rollout_pct = excluded.rollout_pct, updated_at = excluded.updated_at",
            (flag, int(encendida), FLAGS_DECLARADAS[flag], now_utc_iso()),
        )
        registros.registrar_en(
            c,
            registros.CAMBIO,
            flag,
            ok=True,
            datos={"encendida": encendida, "motivo": motivo},
        )
