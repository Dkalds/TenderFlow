"""De los expedientes guardados a la tabla que leen Cartera y Agenda, con Postgres."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from db.database import connect
from db.repositories.relicitacion import load_expedientes
from scheduler.kpi_precompute import run_kpi_precompute
from services.relicitacion import RELICITACION, tabla_vigente
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

TITULO = "Soporte de la sede electrónica"
OTRO_ORGANO = 99


def _sembrar(id_externo: str, organo_id: int, publicacion: date, **campos: object) -> None:
    sembrar_licitacion(
        id_externo,
        str(campos.pop("titulo", TITULO)),
        **{
            "organo_id": organo_id,
            "estado": "RES",
            "fecha_publicacion": publicacion.isoformat(),
            "fecha_inicio": "2023-01-01",
            "duracion_valor": 2,
            "duracion_unidad": "ANN",
            "importe_base_sin_iva": 100_000.0,
            "valor_estimado": 200_000.0,
            **campos,
        },
    )


def _adjudicar(id_externo: str) -> None:
    insertar(
        "adjudicaciones",
        licitacion_id=id_externo,
        nombre="Empresa",
        fecha_adjudicacion="2022-12-01",
        fecha_extraccion="2022-12-02T08:00:00+00:00",
    )


@pytest.fixture
def organos(tmp_db) -> list[int]:
    """Cuarenta órganos que repitieron un contrato de dos años con una prórroga."""
    ids = list(range(1, 41))
    with connect() as conn:
        conn.executemany(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (%s, %s, %s, '2026-01-01', '2026-01-01')",
            [(i, f"Órgano {i}", f"organo {i}") for i in [*ids, OTRO_ORGANO]],
        )
    for i, organo_id in enumerate(ids):
        _sembrar(f"A-{i}", organo_id, date(2022, 9, 1))
        _adjudicar(f"A-{i}")
        # Acabó el 1 de enero de 2025 y volvió a salir entre 10 y 12 meses después.
        _sembrar(f"B-{i}", organo_id, date(2025, 11, 1) + timedelta(days=2 * i), estado="PUB")
    return ids


def test_de_los_expedientes_a_la_tabla_guardada(organos: list[int]) -> None:
    assert tabla_vigente() is None
    run_kpi_precompute()
    tabla = tabla_vigente()
    assert tabla is not None
    assert tabla == RELICITACION.calcular()
    margen = tabla.margenes["72"]["una"]
    assert margen is not None
    assert margen.n == tabla.casos == 40
    assert 10 <= margen.p25 < margen.p50 < margen.p75 <= 12.6
    assert tabla.publicados["A-39"].licitacion_id == "B-39"


def test_que_expedientes_se_leen(organos: list[int]) -> None:
    """Ni anuncios previos, ni anulados, ni segmentos en los que nada pudo repetirse."""
    _sembrar("PREVIO", organos[0], date(2025, 9, 1), estado="PRE")
    _sembrar("ANULADO", organos[0], date(2025, 9, 1), estado="ANUL")
    _sembrar("JUNTO-1", OTRO_ORGANO, date(2025, 9, 1))
    _sembrar("JUNTO-2", OTRO_ORGANO, date(2025, 10, 1))
    filas = {f["licitacion_id"]: f for f in load_expedientes()}
    assert set(filas) == {f"{letra}-{i}" for letra in "AB" for i in range(40)}
    assert (filas["A-0"]["fin"], filas["A-0"]["duracion_meses"]) == ("2025-01-01", 24)
    # Sin adjudicar no es un contrato, aunque tenga inicio y duración.
    assert filas["B-0"]["fin"] is None
