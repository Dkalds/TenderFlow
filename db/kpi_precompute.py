"""SQL del precálculo de KPIs: reemplazo de ``kpi_snapshots`` y su lectura.

Es el lado de persistencia de ``scheduler/kpi_precompute.py`` (ADR-022): el job
se queda con la orquestación —cronometrar y loguear—.

Las métricas las calculan ``db/repositories/kpi_snapshots.py`` y las piezas de
``services/precalculo.py``. Las trece que se calculaban aquí (``n_ccaa``,
``top10_adjudicatarios``, ``serie_mensual_24m``…) se retiraron el 2026-12-26:
recorrían ``licitaciones`` once veces por pasada y no las leía nadie (regla 2 de
ADR-017).

Funciones de módulo y no clase: no hay estado que compartir (ADR-022 §2).

Las métricas ``ov_*`` que calcula ``db/repositories/kpi_snapshots.py`` **no**
filtran universo: ver su propio módulo.

Imports diferidos
-----------------
``db.database.connect`` y el repository de las ``ov_*`` se importan dentro de
cada función, como cuando este código vivía en ``scheduler/``. Dos motivos:
importar ``scheduler.kpi_precompute`` —que carga este módulo al arrancar— sigue
sin arrastrar el paquete ``db.repositories``, y los tests del job siguen
sustituyendo ``db.database.connect``, que un import de módulo habría capturado
antes del parche.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: Una fila de ``kpi_snapshots`` antes de persistirse: ``metrica``,
#: ``dimension``, ``valor``, ``valor_text`` y ``computed_at``. ``valor`` es un
#: número o ``None`` según la métrica; el resto, texto. Es la forma de
#: ``db.repositories.kpi_snapshots._fila`` más ``computed_at``, que añade
#: :func:`compute_all_kpis` al final y sin el que :func:`persist_snapshots`
#: lanza ``KeyError``.
FilaSnapshot = dict[str, float | str | None]


# ── Definición de KPIs a pre-calcular ────────────────────────────────────────


def compute_all_kpis(conn: _PgConnAdapter) -> list[FilaSnapshot]:
    """Las filas de ``db/repositories/kpi_snapshots.py``, con la hora de la pasada.

    Las calcula aquel módulo con el mismo ``AggregateRepository`` que sirve
    ``/analytics/overview``: aquí no se repite su SQL.

    Returns:
        Lista de {metrica, dimension, valor, valor_text, computed_at}.
    """
    from db.repositories.kpi_snapshots import compute_overview_snapshot_rows

    now = datetime.now(UTC).isoformat()
    return [{**fila, "computed_at": now} for fila in compute_overview_snapshot_rows(conn)]


def persist_snapshots(conn: _PgConnAdapter, snapshots: list[FilaSnapshot]) -> int:
    """Reemplaza el snapshot anterior. Devuelve el número de filas insertadas.

    Lo de una pasada que empezó después no se toca: la ingesta y el scoring de ML
    precalculan por su cuenta, y si se solapan la que acaba última puede ser la de
    los datos más viejos. Los lectores toman la fila más reciente.
    """
    if not snapshots:
        conn.execute("DELETE FROM kpi_snapshots")
        return 0
    conn.execute(
        "DELETE FROM kpi_snapshots WHERE computed_at <= %s", (snapshots[0]["computed_at"],)
    )
    rows = [
        (s["computed_at"], s["metrica"], s["dimension"], s.get("valor"), s.get("valor_text"))
        for s in snapshots
    ]
    # executemany: una sola sentencia en vez de N round-trips a la BD.
    conn.executemany(
        "INSERT INTO kpi_snapshots (computed_at, metrica, dimension, valor, valor_text) "
        "VALUES (%s, %s, %s, %s, %s)",
        rows,
    )
    return len(rows)


def compute_and_persist_snapshots(
    adicionales: Sequence[FilaSnapshot] = (), *, computed_at: str | None = None
) -> int:
    """Calcula el snapshot completo y reemplaza el anterior en una transacción.

    ``computed_at`` es la hora a la que empezó la pasada, **antes** de calcular
    ``adicionales``. Con la de después, lo calculado justo antes de medianoche
    quedaría fechado al día siguiente, y las piezas que cuentan días desde hoy lo
    darían por bueno.

    ``adicionales`` son las filas que trae ya calculadas el job —las piezas de
    ``services/precalculo.py``, que ``db/`` no puede importar—: entran en el
    mismo reemplazo y con el mismo ``computed_at``, porque lo que escribiera
    otro paso lo borraría el ``DELETE`` de la pasada siguiente.

    El ``DELETE`` y el ``INSERT`` de :func:`persist_snapshots` van en la misma
    transacción, cuyo commit llega al salir de ``connect()``: otra conexión no
    ve la tabla vacía entre las dos sentencias, y si el ``INSERT`` falla el
    rollback deja el snapshot anterior. Es el "reemplazo atómico" que da por
    supuesto ``db/repositories/kpi_snapshots.py``. Lo fijan los tres tests de
    ``tests/test_kpi_precompute_transaccion.py``: las dos sentencias con el
    mismo ``pg_current_xact_id()``, la vista desde otra conexión justo antes del
    ``INSERT`` y el snapshot anterior intacto tras un ``INSERT`` rechazado.

    El cálculo usa esa misma conexión porque así lo hacía el job antes de
    traer el SQL aquí, no porque añada una garantía: ``connect()`` no cambia el
    aislamiento por defecto de Postgres (``READ COMMITTED``), así que cada
    consulta del cálculo ve su propia foto y calcular en otra conexión antes
    del reemplazo dejaría la tabla igual.

    Returns:
        Número de filas insertadas.
    """
    from db.database import connect

    with connect() as c:
        propias = compute_all_kpis(c)
        marca = computed_at or propias[0]["computed_at"]
        return persist_snapshots(
            c, [{**fila, "computed_at": marca} for fila in (*propias, *adicionales)]
        )


# ── Lecturas del último snapshot ──────────────────────────────────────────────


def get_all_latest() -> dict[str, Any]:  # Any: cada métrica es un JSON distinto
    """Devuelve todos los snapshots más recientes como un dict plano.

    Útil para cargar todos los KPIs pre-calculados de una vez.
    """
    from db.database import connect

    with connect() as c:
        # Obtener la fecha del snapshot más reciente
        row = c.execute("SELECT MAX(computed_at) FROM kpi_snapshots").fetchone()
        if not row or not row[0]:
            return {}
        latest_ts = row[0]

        rows = c.execute(
            "SELECT metrica, dimension, valor, valor_text FROM kpi_snapshots WHERE computed_at = %s",
            [latest_ts],
        ).fetchall()

    result: dict[str, Any] = {"_computed_at": latest_ts}
    for metrica, dimension, valor, valor_text in rows:
        key = metrica if dimension == "global" else f"{metrica}__{dimension}"
        if valor_text:
            try:
                result[key] = json.loads(valor_text)
            except json.JSONDecodeError:
                result[key] = valor_text
        else:
            result[key] = valor
    return result
