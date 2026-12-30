"""La ventana de entrega de los digests se evalúa en hora peninsular."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

import pytest

from scheduler.pipeline_pasos_impl import _es_ventana_de_entrega, _segundos_hasta_la_entrega


@pytest.mark.parametrize(
    ("instante_utc", "esperado"),
    [
        # Verano (CEST = UTC+2): la pasada de las 04:00 UTC son las 06:00.
        (datetime(2026, 7, 15, 4, 0, tzinfo=UTC), True),
        (datetime(2026, 7, 15, 18, 59, tzinfo=UTC), True),
        (datetime(2026, 7, 15, 19, 0, tzinfo=UTC), False),
        (datetime(2026, 7, 15, 0, 0, tzinfo=UTC), False),
        # Invierno (CET = UTC+1): las 04:00 UTC son las 05:00, todavía no.
        (datetime(2026, 1, 15, 4, 0, tzinfo=UTC), False),
        (datetime(2026, 1, 15, 8, 0, tzinfo=UTC), True),
        # Las pasadas reales del 2026-12-29, el día que nadie recibió el resumen.
        (datetime(2026, 12, 29, 3, 31, tzinfo=UTC), False),
        (datetime(2026, 12, 29, 13, 8, tzinfo=UTC), True),
        (datetime(2026, 12, 29, 21, 55, tzinfo=UTC), False),
    ],
)
def test_ventana_de_entrega(instante_utc: datetime, esperado: bool) -> None:
    assert _es_ventana_de_entrega(instante_utc) is esperado


def test_sin_tzdata_usa_utc_mas_una_hora(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "zoneinfo", None)  # el import falla
    assert _es_ventana_de_entrega(datetime(2026, 1, 15, 6, 0, tzinfo=UTC)) is True
    # En verano y con tzdata serían las 06:00 y dentro: la imprecisión se acepta.
    assert _es_ventana_de_entrega(datetime(2026, 7, 15, 4, 0, tzinfo=UTC)) is False


@pytest.mark.parametrize(
    ("envio", "dias", "siguiente"),
    [
        # Salga a primera hora o por la tarde, el siguiente puede salir a las 6.
        (datetime(2026, 12, 29, 5, 30, tzinfo=UTC), 1, datetime(2026, 12, 30, 5, 0, tzinfo=UTC)),
        (datetime(2026, 12, 29, 19, 30, tzinfo=UTC), 1, datetime(2026, 12, 30, 5, 0, tzinfo=UTC)),
        (datetime(2026, 12, 29, 13, 8, tzinfo=UTC), 7, datetime(2027, 1, 5, 5, 0, tzinfo=UTC)),
        # La noche del cambio de hora (2027-03-28) dura una hora menos.
        (datetime(2027, 3, 27, 5, 0, tzinfo=UTC), 1, datetime(2027, 3, 28, 4, 0, tzinfo=UTC)),
    ],
)
def test_el_turno_siguiente_se_abre_por_la_manana(
    envio: datetime, dias: int, siguiente: datetime
) -> None:
    assert envio + timedelta(seconds=_segundos_hasta_la_entrega(dias, envio)) == siguiente
