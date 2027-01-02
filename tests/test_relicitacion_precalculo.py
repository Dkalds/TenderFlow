"""De los expedientes guardados a la tabla que leen Cartera y Agenda, con Postgres."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from db.database import connect
from db.repositories.relicitacion import load_expedientes
from scheduler.kpi_precompute import run_kpi_precompute
from services.relicitacion import RELICITACION, tabla_vigente
from tests.relicitacion_comun import (
    CASOS,
    sembrar_contratos_que_volvieron_a_salir,
    sembrar_expediente,
    sembrar_organos,
)


def test_de_los_expedientes_a_la_tabla_guardada(tmp_db) -> None:
    sembrar_contratos_que_volvieron_a_salir()
    assert tabla_vigente() is None
    run_kpi_precompute()
    tabla = tabla_vigente()
    assert tabla is not None
    assert tabla == RELICITACION.calcular()
    margen = tabla.margenes["72"]["una"]
    assert margen is not None
    assert margen.n == tabla.casos == CASOS
    assert 10 <= margen.p25 < margen.p50 < margen.p75 <= 12.6
    assert tabla.publicados["A-39"].licitacion_id == "B-39"


def test_la_tabla_aguanta_una_semana_sin_ingesta(tmp_db) -> None:
    """Sin ella, los contratos en prórroga saldrían de la Agenda por una ingesta parada."""
    sembrar_contratos_que_volvieron_a_salir()
    run_kpi_precompute()
    for dias, sirve in ((6, True), (8, False)):
        with connect() as conn:
            conn.execute(
                "UPDATE kpi_snapshots SET computed_at = %s WHERE metrica = %s",
                ((datetime.now(UTC) - timedelta(days=dias)).isoformat(), RELICITACION.metrica),
            )
        assert (tabla_vigente() is not None) is sirve


def test_que_expedientes_se_leen(tmp_db) -> None:
    """Ni anuncios previos, ni anulados, ni segmentos en los que nada pudo repetirse."""
    fin = sembrar_contratos_que_volvieron_a_salir()
    sembrar_organos(99)
    sembrar_expediente("PREVIO", 1, fin, estado="PRE")
    sembrar_expediente("ANULADO", 1, fin, estado="ANUL")
    sembrar_expediente("JUNTO-1", 99, date(2025, 9, 1))
    sembrar_expediente("JUNTO-2", 99, date(2025, 10, 1))
    filas = {f["licitacion_id"]: f for f in load_expedientes()}
    assert set(filas) == {f"{letra}-{i}" for letra in "AB" for i in range(CASOS)}
    assert (filas["A-0"]["fin"], filas["A-0"]["duracion_meses"]) == (fin.isoformat(), 24)
    # Sin adjudicar no es un contrato, aunque se sepa lo que iba a durar.
    assert filas["B-0"]["fin"] is None
