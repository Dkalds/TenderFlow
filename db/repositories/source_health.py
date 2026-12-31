"""Persistencia y lectura del SLA de ingesta por fuente."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from db.sql_fragments import ORIGEN_DE_FUENTE_SQL, instante_sql


class SourceHealthRepository:
    """Repositorio para ``source_ingestion_health`` y muestras de latencia."""

    def mark_started(self, source: str) -> None:
        now = now_utc_iso()
        with connect() as c:
            c.execute(
                "INSERT INTO source_ingestion_health "
                "(source, status, last_started_at, updated_at) "
                "VALUES (%s, 'running', %s, %s) "
                "ON CONFLICT(source) DO UPDATE SET "
                "status='running', last_started_at=excluded.last_started_at, "
                "updated_at=excluded.updated_at",
                (source, now, now),
            )

    def mark_completed(
        self,
        *,
        source: str,
        status: str,
        fetched: int,
        parsed: int,
        discarded: int,
        errors: int,
        cursor_value: str | None,
    ) -> None:
        now = now_utc_iso()
        # Un `partial` que ingirió algo también renueva la frescura: con un aviso
        # ilegible por pasada, la fuente quedaba «atrasada» para siempre. Los
        # `errors` siguen siendo la señal de calidad.
        renueva = status == "success" or (status == "partial" and parsed > 0)
        success_at = now if renueva else None
        with connect() as c:
            c.execute(
                "INSERT INTO source_ingestion_health "
                "(source, status, last_completed_at, last_success_at, fetched, "
                "parsed, discarded, errors, cursor_value, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT(source) DO UPDATE SET "
                "status=excluded.status, "
                "last_completed_at=excluded.last_completed_at, "
                "last_success_at=COALESCE(excluded.last_success_at, "
                "source_ingestion_health.last_success_at), "
                "fetched=excluded.fetched, parsed=excluded.parsed, "
                "discarded=excluded.discarded, errors=excluded.errors, "
                "cursor_value=excluded.cursor_value, updated_at=excluded.updated_at",
                (
                    source,
                    status,
                    now,
                    success_at,
                    fetched,
                    parsed,
                    discarded,
                    errors,
                    cursor_value,
                    now,
                ),
            )

    def list_health(self) -> list[dict[str, Any]]:
        with connect_read() as c:
            cur = c.execute(
                "SELECT h.source, h.status, h.last_started_at, h.last_completed_at, "
                "h.last_success_at, h.fetched, h.parsed, h.discarded, h.errors, "
                "h.cursor_value, h.updated_at, ic.last_seen_updated, "
                "ic.updated_at AS cursor_updated_at "
                "FROM source_ingestion_health h "
                "LEFT JOIN ingestion_cursors ic ON ic.source = h.source "
                "ORDER BY h.source"
            )
            return rows_to_dicts(cur)

    def altas_por_dia(self, desde: datetime) -> list[tuple[str, date, int]]:
        """``(fuente, día de Madrid, altas)`` desde ``desde``; un día sin altas no trae fila."""
        with connect_read() as c:
            filas = c.execute(
                f"SELECT {ORIGEN_DE_FUENTE_SQL}, "
                "       (primera_extraccion_ts AT TIME ZONE 'Europe/Madrid')::date, COUNT(*) "
                "FROM licitaciones "
                "WHERE primera_extraccion_ts >= %s "
                # Redundante (lo visto por primera vez se extrajo entonces), pero
                # esta columna sí tiene índice: 0,3 s en vez de 1,7 s. El día de
                # margen es porque la marca de primera vez se pone segundos después.
                "  AND fecha_extraccion_ts >= %s "
                "GROUP BY 1, 2",
                (desde, desde - timedelta(days=1)),
            ).fetchall()
        return [(str(fuente), dia, int(n)) for fuente, dia, n in filas]

    def latency_summary(self, *, limit: int = 50_000) -> dict[str, tuple[int, int]]:
        """Conteos ``{fuente: (en_24h, muestra)}`` agregados en SQL sobre las últimas ``limit`` filas."""
        orden = instante_sql("licitaciones", "fecha_extraccion")
        source_ts = instante_sql("licitaciones", "fecha_actualizacion_fuente", tipada=True)
        ingested_ts = instante_sql("licitaciones", "fecha_extraccion", tipada=True)
        with connect_read() as c:
            filas = c.execute(
                "WITH muestra AS ("
                "  SELECT COALESCE(NULLIF(fuente, ''), 'unknown') AS fuente, "
                f"        {source_ts} AS source_ts, "
                f"        {ingested_ts} AS ingested_ts "
                "  FROM licitaciones "
                "  WHERE fecha_actualizacion_fuente IS NOT NULL "
                "    AND fecha_extraccion IS NOT NULL "
                f"  ORDER BY {orden} DESC LIMIT %s"
                ") "
                "SELECT fuente, "
                "       COUNT(*) FILTER ("
                "           WHERE EXTRACT(EPOCH FROM (ingested_ts - source_ts)) <= 86400"
                "       ) AS within_24h, "
                "       COUNT(*) AS sample_size "
                "FROM muestra "
                "WHERE source_ts IS NOT NULL "
                "  AND ingested_ts IS NOT NULL "
                "  AND ingested_ts >= source_ts "
                "GROUP BY fuente",
                (max(1, min(int(limit), 100_000)),),
            ).fetchall()
        return {str(fuente): (int(en_24h), int(total)) for fuente, en_24h, total in filas}
