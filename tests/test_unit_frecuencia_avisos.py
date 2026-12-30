"""Las reglas se evalúan por días, acompasadas con el turno del resumen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from scheduler.frecuencia_avisos import toca_avisar
from scheduler.pipeline_pasos_impl import _es_ventana_de_entrega, _segundos_hasta_la_entrega

# Una pasada tardía, a las 14:08 peninsulares.
TARDIA = datetime(2026, 12, 29, 13, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    ("frecuencia", "ahora", "toca"),
    [
        ("daily", datetime(2026, 12, 29, 21, 55, tzinfo=UTC), False),
        # 04:31 peninsulares: sigue siendo el día de avisos anterior.
        ("daily", datetime(2026, 12, 30, 3, 31, tzinfo=UTC), False),
        ("daily", datetime(2026, 12, 30, 4, 50, tzinfo=UTC), True),
        ("desconocida", datetime(2026, 12, 30, 8, 23, tzinfo=UTC), True),
        ("weekly", datetime(2027, 1, 4, 13, 8, tzinfo=UTC), False),
        ("weekly", datetime(2027, 1, 5, 8, 23, tzinfo=UTC), True),
        ("immediate", TARDIA, True),
    ],
)
def test_cuando_toca_tras_una_pasada_tardia(frecuencia: str, ahora: datetime, toca: bool) -> None:
    assert toca_avisar(TARDIA.isoformat(), frecuencia, ahora) is toca


@pytest.mark.parametrize(("frecuencia", "dias"), [("daily", 1), ("weekly", 7)])
def test_ningun_resumen_sale_sin_reevaluar_antes_sus_reglas(frecuencia: str, dias: int) -> None:
    """Con 22 h corridas, el resumen de la mañana salía vacío y las
    coincidencias, encoladas dos pasadas después, esperaban un periodo entero."""
    evaluada = turno_libre = TARDIA
    enviados = 0
    # Pasadas cada 4 h con retrasos de GitHub de 0 a 3 h.
    for i in range(6 * 7 * 6):
        pasada = TARDIA + timedelta(hours=4 * i + (i * 7) % 4)
        if i and toca_avisar(evaluada.isoformat(), frecuencia, pasada):
            evaluada = pasada
        if _es_ventana_de_entrega(pasada) and pasada >= turno_libre:
            assert pasada == evaluada or pasada - evaluada < timedelta(hours=8), pasada
            turno_libre = pasada + timedelta(seconds=_segundos_hasta_la_entrega(dias, pasada))
            enviados += 1
    # 42 días desde una tarde tocan 43 fechas.
    assert enviados == 42 // dias + 1
