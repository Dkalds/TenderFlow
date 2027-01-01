"""El pre-cálculo de KPIs contra Postgres: qué calcula, y que reemplaza de forma atómica.

``persist_snapshots`` borra lo anterior e inserta el snapshot completo, confiando en
que las dos sentencias vayan en la transacción de ``compute_and_persist_snapshots``.
Un ``commit()`` tras el ``DELETE`` dejaría la tabla vacía para el overview durante el
``INSERT``, o hasta el ciclo siguiente si el ``INSERT`` falla.

La transacción compartida se comprueba directamente porque sus consecuencias no
bastan: un ``DELETE`` pendiente en una conexión y un ``INSERT`` confirmado antes en
otra también ocultan la tabla vacía y sobreviven a un ``INSERT`` fallido.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

import db.kpi_precompute as kpi_db
import scheduler.kpi_precompute as job
from db.connection import _PgConnAdapter
from db.database import connect
from db.kpi_precompute import compute_all_kpis, get_all_latest, persist_snapshots
from db.upsert import (
    Adjudicacion,
    Licitacion,
    replace_adjudicaciones_batch,
    upsert_licitaciones,
)
from scheduler.kpi_precompute import run_kpi_precompute

pytestmark = pytest.mark.usefixtures("tmp_db")

_COMPUTED_AT_ANTERIOR = "2020-01-01T00:00:00+00:00"

#: Lo que ``get_all_latest`` devuelve mientras el snapshot sembrado es el vigente.
_SNAPSHOT_ANTERIOR: dict[str, Any] = {
    "_computed_at": _COMPUTED_AT_ANTERIOR,
    "anterior_a": 1,
    "anterior_b": 2,
}


def _persiste(computed_at: str, *filas: dict[str, Any]) -> int:
    with connect() as c:
        return persist_snapshots(
            c, [{"dimension": "global", "computed_at": computed_at, **f} for f in filas]
        )


def _filas_guardadas() -> int:
    with connect() as c:
        return int(c.execute("SELECT COUNT(*) FROM kpi_snapshots").fetchone()[0])


@pytest.fixture
def snapshot_anterior() -> None:
    """Un snapshot confirmado de dos métricas que el job tiene que reemplazar."""
    _persiste(
        _COMPUTED_AT_ANTERIOR,
        {"metrica": "anterior_a", "valor": 1},
        {"metrica": "anterior_b", "valor": 2},
    )


def test_compute_all_kpis_cuenta_lo_que_hay() -> None:
    def _total() -> int:
        with connect() as c:
            filas = compute_all_kpis(c)
        assert {
            "ov_kpis",
            "ov_adj_indicadores",
            "ov_tasa_anulacion",
            "ov_importe_p75",
            "ov_total_activas",
            "meta_cpv_values",
        } <= {f["metrica"] for f in filas}
        assert all(f["computed_at"] for f in filas)
        (kpis,) = [f for f in filas if (f["metrica"], f["dimension"]) == ("ov_kpis", "global")]
        return int(json.loads(kpis["valor_text"])["total"])

    assert _total() == 0
    upsert_licitaciones(
        [Licitacion(id_externo=f"KPI-{i}", titulo="SAP ERP Andalucía") for i in range(2)]
    )
    assert _total() == 2


def test_una_fecha_que_no_existe_no_deja_al_precalculo_sin_escribir() -> None:
    """El plazo medio sale de los expedientes con las dos fechas legibles."""
    for lic_id, adjudicada in [("SANA", "2026-05-21"), ("ILEGIBLE", "2026-02-31")]:
        upsert_licitaciones(
            [
                Licitacion(
                    id_externo=lic_id,
                    titulo="SAP ERP",
                    organo_contratacion="Ayuntamiento de Prueba",
                    fecha_publicacion="2026-05-01",
                )
            ]
        )
        replace_adjudicaciones_batch(
            {
                lic_id: [
                    Adjudicacion(licitacion_id=lic_id, nombre="A", fecha_adjudicacion=adjudicada)
                ]
            }
        )

    run_kpi_precompute()

    guardado = get_all_latest()
    assert guardado["ov_adj_indicadores"]["lead_time_medio"] == 20
    assert "lt_organos" in guardado


def test_persistir_leer_y_vaciar() -> None:
    assert get_all_latest() == {}

    guardadas = _persiste(
        "2024-01-01",
        {"metrica": "total", "valor": 42},
        {"metrica": "por_ccaa", "dimension": "madrid", "valor_text": '{"n":10}'},
        {"metrica": "lista", "valor_text": '["72000000"]'},
        {"metrica": "json_roto", "valor_text": "NO ES JSON"},
    )

    assert guardadas == _filas_guardadas() == 4
    assert get_all_latest() == {
        "_computed_at": "2024-01-01",
        "total": 42,
        "por_ccaa__madrid": {"n": 10},
        "lista": ["72000000"],
        "json_roto": "NO ES JSON",
    }

    assert _persiste("2024-01-02") == 0
    assert _filas_guardadas() == 0


def test_el_delete_y_el_insert_comparten_transaccion(
    snapshot_anterior: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un ``commit()`` entre las dos, o cada una en su conexión, da dos identificadores."""
    xact_del_delete: list[str] = []
    xact_del_insert: list[str] = []
    execute_real = _PgConnAdapter.execute
    executemany_real = _PgConnAdapter.executemany

    def _xact_actual(adaptador: _PgConnAdapter) -> str:
        with adaptador._conn.cursor() as cur:
            cur.execute("SELECT pg_current_xact_id()::text")
            return str(cur.fetchone()[0])

    def execute_anotando(self: _PgConnAdapter, sql: str, params: Any = None) -> _PgConnAdapter:
        resultado = execute_real(self, sql, params)
        if sql.startswith("DELETE FROM kpi_snapshots"):
            xact_del_delete.append(_xact_actual(self))
        return resultado

    def executemany_anotando(self: _PgConnAdapter, sql: str, seq: Any) -> None:
        executemany_real(self, sql, seq)
        if sql.startswith("INSERT INTO kpi_snapshots"):
            xact_del_insert.append(_xact_actual(self))

    monkeypatch.setattr(_PgConnAdapter, "execute", execute_anotando)
    monkeypatch.setattr(_PgConnAdapter, "executemany", executemany_anotando)

    run_kpi_precompute()

    assert len(xact_del_insert) == 1
    assert xact_del_delete == xact_del_insert


def test_otra_conexion_sigue_viendo_el_snapshot_anterior_durante_el_insert(
    snapshot_anterior: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistas_durante_el_insert: list[dict[str, Any]] = []
    executemany_real = _PgConnAdapter.executemany

    def mirando_antes(self: _PgConnAdapter, sql: str, seq: Any) -> None:
        if sql.startswith("INSERT INTO kpi_snapshots"):
            vistas_durante_el_insert.append(get_all_latest())
        executemany_real(self, sql, seq)

    monkeypatch.setattr(_PgConnAdapter, "executemany", mirando_antes)

    resumen = run_kpi_precompute()

    assert vistas_durante_el_insert == [_SNAPSHOT_ANTERIOR]
    despues = get_all_latest()
    assert "anterior_a" not in despues
    assert "anterior_b" not in despues
    assert "ov_total_activas" in despues
    assert isinstance(despues["meta_cpv_values"], list)
    assert resumen["n_metricas"] == _filas_guardadas()
    assert resumen["elapsed_ms"] >= 0


def test_la_pasada_se_fecha_cuando_empieza(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo calculado antes de medianoche no puede quedar fechado al día siguiente."""
    calculado: list[str] = []
    monkeypatch.setattr(
        job, "_filas_de_servicios", lambda: calculado.append(datetime.now(UTC).isoformat()) or []
    )

    run_kpi_precompute()

    assert get_all_latest()["_computed_at"] <= calculado[0]


def test_una_pasada_mas_vieja_que_acaba_despues_no_tapa_a_la_nueva() -> None:
    """Ingesta y scoring pueden solaparse: manda la que empezó después."""
    _persiste("2026-01-01T10:05:00+00:00", {"metrica": "m", "valor": 2})
    _persiste("2026-01-01T10:00:00+00:00", {"metrica": "m", "valor": 1})
    assert get_all_latest()["m"] == 2

    # La siguiente barre las dos.
    _persiste("2026-01-01T14:00:00+00:00", {"metrica": "m", "valor": 3})
    assert _filas_guardadas() == 1


def test_si_postgres_rechaza_el_insert_queda_el_snapshot_anterior(
    snapshot_anterior: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una fila con ``metrica`` nula viola el ``NOT NULL`` con el ``DELETE`` ya ejecutado."""

    def con_fila_invalida(conn: Any) -> list[dict[str, Any]]:
        filas = compute_all_kpis(conn)
        return [*filas, {**filas[-1], "metrica": None}]

    monkeypatch.setattr(kpi_db, "compute_all_kpis", con_fila_invalida)

    with pytest.raises(psycopg.errors.NotNullViolation):
        run_kpi_precompute()

    assert get_all_latest() == _SNAPSHOT_ANTERIOR
