"""El plazo por órgano de ``/pursuits`` sale del precálculo de cada ingesta."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import services.pursuits_metricas as metricas_mod
from db.kpi_precompute import persist_snapshots
from db.repositories.base import rows_to_dicts
from db.repositories.kpi_snapshots import read_lead_time_snapshot
from db.upsert import (
    Adjudicacion,
    Licitacion,
    replace_adjudicaciones_batch,
    upsert_licitaciones,
)
from scheduler.kpi_precompute import run_kpi_precompute

CON_MUESTRA = "Órgano con histórico"
SIN_MUESTRA = "Órgano con dos expedientes"
#: Cinco expedientes, el mínimo que se publica (``LEAD_TIME_N_MINIMO``).
_ESPERADO = {CON_MUESTRA: {"n": 5, "p25": 20.0, "p50": 30.0, "p75": 40.0}}


@pytest.fixture
def sembrado(db: Any) -> Any:
    publicada = datetime.now(UTC).date() - timedelta(days=90)
    plazos = [(CON_MUESTRA, dias) for dias in (10, 20, 30, 40, 50)]
    plazos += [(SIN_MUESTRA, dias) for dias in (10, 20)]
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=f"L{i}",
                titulo=f"Expediente {i}",
                organo_contratacion=organo,
                estado="ADJ",
                fecha_publicacion=publicada.isoformat(),
            )
            for i, (organo, _) in enumerate(plazos)
        ]
    )
    replace_adjudicaciones_batch(
        {
            f"L{i}": [
                Adjudicacion(
                    licitacion_id=f"L{i}",
                    nombre="EMPRESA",
                    fecha_adjudicacion=(publicada + timedelta(days=dias)).isoformat(),
                )
            ]
            for i, (_, dias) in enumerate(plazos)
        }
    )
    return db


def test_tras_la_ingesta_no_se_recalcula_y_da_lo_mismo(
    sembrado: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _revienta(*_a: object, **_k: object) -> None:
        raise AssertionError("recalculado en vivo")

    organos = [CON_MUESTRA, SIN_MUESTRA, "Órgano desconocido"]
    en_vivo = metricas_mod._lead_time_por_organo(organos)
    run_kpi_precompute()
    monkeypatch.setattr(metricas_mod, "lead_time_por_organo", _revienta)

    assert en_vivo == _ESPERADO
    # Un órgano sin muestra suficiente tampoco vuelve al cálculo en vivo: su
    # ausencia en el precálculo ya es la respuesta.
    assert metricas_mod._lead_time_por_organo(organos) == en_vivo


#: Cada manera de que la fila del precálculo no sirva.
_ESTROPEAR = {
    "ausente": "DELETE FROM kpi_snapshots WHERE metrica = 'lt_organos'",
    "caducado": "UPDATE kpi_snapshots SET computed_at = '2020-01-01T00:00:00+00:00'",
    "sin-valor": "UPDATE kpi_snapshots SET valor_text = NULL WHERE metrica = 'lt_organos'",
    "json-roto": "UPDATE kpi_snapshots SET valor_text = 'no es json' WHERE metrica = 'lt_organos'",
    "otra-forma": """UPDATE kpi_snapshots SET valor_text = '{"Órgano con histórico": {"n": 5}}'
                     WHERE metrica = 'lt_organos'""",
}


def test_sin_precalculo_utilizable_se_calcula_en_vivo(sembrado: Any) -> None:
    """Un solo precálculo; cada caso lo repone entero antes de estropearlo."""
    run_kpi_precompute()
    with sembrado.connect() as c:
        buenas = rows_to_dicts(c.execute("SELECT * FROM kpi_snapshots"))

    for caso, sentencia in _ESTROPEAR.items():
        with sembrado.connect() as c:
            persist_snapshots(c, buenas)
        assert read_lead_time_snapshot([CON_MUESTRA]) == _ESPERADO, caso
        with sembrado.connect() as c:
            c.execute(sentencia)

        assert read_lead_time_snapshot([CON_MUESTRA]) is None, caso
        assert metricas_mod._lead_time_por_organo([CON_MUESTRA]) == _ESPERADO, caso
