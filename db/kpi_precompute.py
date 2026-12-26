"""SQL del precálculo de KPIs: reemplazo de ``kpi_snapshots``, lectura y Parquet.

Es el lado de persistencia de ``scheduler/kpi_precompute.py`` (ADR-022): el job
se queda con la orquestación —cronometrar, elegir entre DuckDB y pandas, escribir
los ficheros y loguear—.

Las métricas las calculan ``db/repositories/kpi_snapshots.py`` y las piezas de
``services/precalculo.py``. Las trece que se calculaban aquí (``n_ccaa``,
``top10_adjudicatarios``, ``serie_mensual_24m``…) se retiraron el 2026-12-26:
recorrían ``licitaciones`` once veces por pasada y no las leía nadie (regla 2 de
ADR-017).

Funciones de módulo y no clase: no hay estado que compartir (ADR-022 §2).

Qué universo mide el export Parquet (decisión del 2026-09-03)
-------------------------------------------------------------
El **ancho**, que es el que ve el usuario, y no la forma estrecha de
:data:`db.sql_fragments.TECHNOLOGY_OBSERVED_SQL`. A cambio pierde el índice
parcial de ``v84`` y vuelve al seq scan: es una exportación, no una petición HTTP.

Desde el 2026-10-31 (``v168``) la ancha es
:func:`db.sql_fragments.universo_producto_sql`, la del listado: suma lo que
la ingesta guarda solo por su CPV (``inclusion_reason = 'cpv_ti_universe'``).

Las métricas ``ov_*`` que añade ``db/repositories/kpi_snapshots.py`` no pasan
por aquí y **no** filtran universo: ver su propio módulo.

Imports diferidos
-----------------
``db.database.connect``, ``db.analytics``, ``pandas`` y el repository de las
``ov_*`` se importan dentro de cada función, como cuando este código vivía en
``scheduler/``. Dos motivos: importar ``scheduler.kpi_precompute`` —que carga
este módulo al arrancar— sigue sin arrastrar pandas ni el paquete
``db.repositories``, y los tests del job siguen sustituyendo
``db.database.connect`` y ``db.analytics.duckdb_query``, que un import de
módulo habría capturado antes del parche.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from db.sql_fragments import exclude_duplicados_presentacion_sql, universo_producto_sql

if TYPE_CHECKING:
    import pandas as pd

    from db.connection import _PgConnAdapter

#: El universo del radar, en su forma ancha y escrita una sola vez. El alias
#: ``l`` obliga a que todas las consultas de abajo lo declaren; ver el
#: docstring del módulo para por qué la ancha y no la estrecha. Desde
#: 2026-10-17 lleva además la exclusión de presentación de duplicados (ADR-026
#: D23), para que el Parquet cuente lo mismo que el listado.
_UNIVERSO = (
    f"{universo_producto_sql('l')} AND {exclude_duplicados_presentacion_sql('l.id_externo')}"
)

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


# ── Consultas materializadas del export Parquet (F2) ──────────────────────────

MAT_QUERIES: dict[str, str] = {
    # `substr` y no `strftime`: esta consulta la ejecuta DuckDB sólo si el
    # extra `[analytics]` está instalado; sin él —el caso de la imagen que se
    # despliega, `requirements.txt` no trae duckdb— cae al fallback de pandas
    # contra Postgres, que no tiene `strftime`. El `except` por tabla se comía
    # el error como un `.skip`, así que este Parquet no se escribía nunca y en
    # silencio. `fecha_publicacion` es texto ISO, de modo que cortar los 7
    # primeros caracteres da el mes en los dos motores sin castear.
    "mat_licitaciones_por_mes": (
        "SELECT substr(l.fecha_publicacion, 1, 7) AS mes, "
        "COUNT(*) AS n, SUM(l.importe) AS importe_total, AVG(l.importe) AS importe_medio "
        "FROM licitaciones l WHERE l.fecha_publicacion IS NOT NULL "
        f"AND {_UNIVERSO} "
        "GROUP BY mes ORDER BY mes"
    ),
    "mat_licitaciones_por_ccaa": (
        "SELECT l.ccaa AS ccaa, COUNT(*) AS n, SUM(l.importe) AS importe_total "
        "FROM licitaciones l WHERE l.ccaa IS NOT NULL "
        f"AND {_UNIVERSO} "
        "GROUP BY l.ccaa ORDER BY n DESC"
    ),
    "mat_licitaciones_por_estado": (
        "SELECT l.estado AS estado, COUNT(*) AS n FROM licitaciones l "
        "WHERE l.estado IS NOT NULL "
        f"AND {_UNIVERSO} "
        "GROUP BY l.estado ORDER BY n DESC"
    ),
    "mat_top_adjudicatarios": (
        "SELECT a.nombre, COUNT(*) AS n, SUM(a.importe_adjudicado) AS importe_total "
        "FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        "WHERE a.nombre IS NOT NULL AND a.importe_adjudicado IS NOT NULL "
        f"AND {_UNIVERSO} "
        "GROUP BY a.nombre ORDER BY importe_total DESC LIMIT 50"
    ),
    "mat_licitaciones_por_tipo": (
        "SELECT l.tipo_contrato AS tipo_contrato, COUNT(*) AS n, "
        "SUM(l.importe) AS importe_total "
        "FROM licitaciones l WHERE l.tipo_contrato IS NOT NULL "
        f"AND {_UNIVERSO} "
        "GROUP BY l.tipo_contrato ORDER BY n DESC"
    ),
}


def export_mat_query_duckdb(nombre: str, dest: str) -> None:
    """Materializa la consulta ``nombre`` de :data:`MAT_QUERIES` en ``dest`` vía DuckDB.

    Recibe el nombre y no el SQL para que el ``COPY`` solo pueda envolver
    consultas de este módulo. No captura nada: decidir si un fallo es un
    ``.skip`` de esa tabla es cosa del job, que es quien lo loguea.
    """
    from db.analytics import duckdb_query

    duckdb_query(f"COPY ({MAT_QUERIES[nombre]}) TO '{dest}' (FORMAT PARQUET)")


@contextmanager
def mat_query_reader() -> Iterator[Callable[[str], pd.DataFrame] | None]:
    """Conexión del fallback pandas, con un lector de :data:`MAT_QUERIES` por nombre.

    Se cede un lector y no la conexión para que el SQL no salga de ``db/``: el
    bucle por tabla, la escritura del Parquet y sus logs siguen en el job, con
    la misma conexión abierta durante todo el recorrido. Cede ``None`` si el
    adaptador no expone la conexión DBAPI cruda que exige ``pd.read_sql``; el
    job salta entonces todas las tablas sin error, como hacía antes.

    ``connect()`` y no ``connect_read()``: se conserva el pool que usaba el job.
    El de lectura tiene otra sesión (autocommit, read-only) y cambiarlo aquí
    mezclaría el traslado del SQL con una decisión de routing que nadie evaluó.
    """
    import pandas as pd

    from db.database import connect

    with connect() as conn:
        raw_conn = getattr(conn, "_conn", None) or getattr(conn, "connection", None)
        if raw_conn is None:
            yield None
            return

        def leer(nombre: str) -> pd.DataFrame:
            return pd.read_sql(MAT_QUERIES[nombre], raw_conn)

        yield leer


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
