"""SQL del informe mensual de costes y SLO (``scheduler/jobs/informe_mensual.py``).

Cada función devuelve lo medido o ``None`` cuando no hay con qué medirlo: el
informe escribe entonces «sin medir», nunca una estimación.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import pairwise

from db.connection import fila_obligatoria
from db.database import connect_read
from shared.estados import abierta_sql


def tamano_bd_bytes() -> int:
    with connect_read() as conn:
        return int(fila_obligatoria(conn.execute("SELECT pg_database_size(current_database())"))[0])


def pasadas_de_ingesta(desde: datetime) -> tuple[int, int]:
    """``(terminadas en ok, total)`` de ``extraction_runs`` desde ``desde``."""
    with connect_read() as conn:
        ok, total = fila_obligatoria(
            conn.execute(
                "SELECT COUNT(*) FILTER (WHERE status = 'ok'), COUNT(*) "
                "FROM extraction_runs WHERE started_at >= %s",
                (desde.isoformat(),),
            )
        )
    return int(ok), int(total)


def mayor_hueco_de_ingesta_horas(desde: datetime, hasta: datetime) -> float | None:
    """La frescura en su peor momento: horas entre dos ingestas correctas seguidas.

    Cuenta también el tramo abierto hasta ``hasta``. ``None`` sin ninguna ingesta
    correcta en la ventana.
    """
    with connect_read() as conn:
        filas = conn.execute(
            "SELECT ended_at FROM extraction_runs "
            "WHERE status = 'ok' AND started_at >= %s AND ended_at IS NOT NULL ORDER BY ended_at",
            (desde.isoformat(),),
        ).fetchall()
    if not filas:
        return None
    marcas = [datetime.fromisoformat(str(f[0])) for f in filas] + [hasta]
    huecos = [b - a for a, b in pairwise(marcas)]
    return max(huecos, default=timedelta(0)).total_seconds() / 3600


def cobertura_de_importe() -> tuple[int, int]:
    """``(con importe, total)`` de las licitaciones abiertas (SLO 5)."""
    with connect_read() as conn:
        con_importe, total = fila_obligatoria(
            conn.execute(
                "SELECT COUNT(*) FILTER (WHERE importe IS NOT NULL), COUNT(*) "
                f"FROM licitaciones WHERE {abierta_sql()}"
            )
        )
    return int(con_importe), int(total)


def suma_eventos_desde(tipo: str, desde: datetime) -> float:
    """La suma de lo que contó cada ``ops_events`` de ``tipo`` desde ``desde``."""
    with connect_read() as conn:
        return float(
            fila_obligatoria(
                conn.execute(
                    "SELECT COALESCE(SUM(value), 0) FROM ops_events "
                    "WHERE event_type = %s AND ts >= %s",
                    (tipo, desde.isoformat()),
                )
            )[0]
        )


def eventos_desde(tipo: str, desde: datetime) -> int:
    """Cuántos ``ops_events`` de ``tipo`` hay desde ``desde`` (se guardan 30 días)."""
    with connect_read() as conn:
        return int(
            fila_obligatoria(
                conn.execute(
                    "SELECT COUNT(*) FROM ops_events WHERE event_type = %s AND ts >= %s",
                    (tipo, desde.isoformat()),
                )
            )[0]
        )
