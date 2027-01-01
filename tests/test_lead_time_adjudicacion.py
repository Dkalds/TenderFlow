"""F4.4 — fecha prevista de adjudicación, y sobre todo la **abstención**.

Sin fecha límite, sin histórico suficiente o con datos malformados no hay
estimación: una fecha inventada donde se planifica un equipo cuesta más que un
hueco declarado.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest

from services.analytics.lead_time import estimar_adjudicacion
from shared.dto import ExpectedAward, PursuitSummary

#: Un órgano con lead-time conocido: mediana de 60 días, IQR de 45 a 90.
ORGANO_CONOCIDO: dict[str, Any] = {"n": 12, "p25": 45.0, "p50": 60.0, "p75": 90.0}


@pytest.mark.parametrize(
    "limite",
    [
        "2026-10-01",
        "2026-10-01T13:00:00+02:00",  # `fecha_limite` es TEXT y a veces trae la hora
        "01/10/2026",  # filas legacy
        date(2026, 10, 1),
        datetime(2026, 10, 1, 13, 0),
    ],
    ids=["iso", "iso-con-hora", "formato-espanol", "date", "datetime"],
)
def test_suma_el_historico_a_la_fecha_limite(limite: Any) -> None:
    """Con su intervalo y su ``n``: una fecha sola se lee como un compromiso."""
    assert estimar_adjudicacion(limite, ORGANO_CONOCIDO) == ExpectedAward(
        fecha=date(2026, 11, 30),
        p25=date(2026, 11, 15),
        p75=date(2026, 12, 30),
        n=12,
        metodo="estimacion",
    )


def test_redondea_las_medianas_fraccionarias() -> None:
    """`percentile_cont` interpola, así que p50 llega con decimales."""
    estimacion = estimar_adjudicacion("2026-10-01", {"n": 7, "p25": 10.4, "p50": 30.6, "p75": 60.5})
    assert estimacion is not None
    assert estimacion.fecha == date(2026, 11, 1)


@pytest.mark.parametrize(
    ("limite", "stats"),
    [
        ("2026-10-01", None),
        ("2026-10-01", {}),
        (None, ORGANO_CONOCIDO),
        ("", ORGANO_CONOCIDO),
        ("n/d", ORGANO_CONOCIDO),
        ("2026-13", ORGANO_CONOCIDO),
        ("  ", ORGANO_CONOCIDO),
        ("9999-12-31", ORGANO_CONOCIDO),
        ("2026-10-01", {"n": 9, "p50": 60.0}),
        ("2026-10-01", {"n": 0, "p25": 1, "p50": 2, "p75": 3}),
        ("2026-10-01", {"n": 9, "p25": "a", "p50": "b", "p75": "c"}),
    ],
)
def test_sin_base_no_hay_estimacion(limite: str | None, stats: Any) -> None:
    assert estimar_adjudicacion(limite, stats) is None


def test_el_contrato_solo_admite_hito_o_estimacion() -> None:
    """El hito publicado sustituirá a la estimación sin tocar el contrato."""
    dia = date(2026, 11, 30)
    assert ExpectedAward(fecha=dia, p25=dia, p75=dia, n=0, metodo="hito").metodo == "hito"
    with pytest.raises(ValueError):
        ExpectedAward(fecha=dia, p25=dia, p75=dia, metodo="adivinado")  # type: ignore[arg-type]


def test_pursuit_summary_nace_sin_estimacion() -> None:
    """Campo aditivo: una oportunidad sin órgano con histórico no cambia."""
    dia = datetime(2026, 9, 1)
    resumen = PursuitSummary(
        id=1,
        organization_id=1,
        licitacion_id="EXP-1",
        status="identified",
        decision="pending",
        outcome="pending",
        identified_at=dia,
        created_at=dia,
        updated_at=dia,
        version=1,
    )
    assert resumen.expected_award is None
    assert resumen.tender_organo is None
