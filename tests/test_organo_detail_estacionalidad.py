"""Estacionalidad del drill-down de órgano: cada mes se divide por las veces que cae en
el tramo, no por los años naturales distintos.
"""

from __future__ import annotations

import pytest

from services.analytics.organo_detail import _estacionalidad


@pytest.mark.parametrize(
    ("desde", "meses", "por_mes"),
    [
        # Tres años naturales, pero solo dos marzos.
        pytest.param((2024, 3), 24, 2, id="mar-2024-a-feb-2026"),
        # Diciembre y enero caen dos veces; junio, una.
        pytest.param((2025, 12), 14, 3, id="dic-2025-a-ene-2027"),
    ],
)
def test_la_media_no_se_diluye_al_cruzar_anios(
    desde: tuple[int, int], meses: int, por_mes: int
) -> None:
    primero = desde[0] * 12 + desde[1] - 1
    fechas = [(m // 12, m % 12 + 1) for m in range(primero, primero + meses)] * por_mes
    medias = {e.mes_numero: (e.count, e.media) for e in _estacionalidad(fechas)}
    assert medias == dict.fromkeys(range(1, 13), (por_mes, por_mes))


@pytest.mark.parametrize(
    ("fechas", "serie"),
    [
        ([], []),
        ([(2026, 1)], [(1, 1, 1.0)]),
        # Un mes sin publicaciones no aparece, y el orden es el del calendario.
        ([(2026, 5), (2026, 1), (2026, 3)], [(1, 1, 1.0), (3, 1, 1.0), (5, 1, 1.0)]),
        # Tres años: a entero, enero y marzo empatan en 1 y abril se queda en 0.
        (
            [(2024, 1), (2025, 1), (2026, 1), (2026, 1), (2024, 3), (2026, 3), (2026, 4)],
            [(1, 1, 1.3), (3, 1, 0.7), (4, 0, 0.3)],
        ),
    ],
    ids=["sin-fechas", "un-solo-mes", "con-huecos", "con-un-decimal"],
)
def test_solo_salen_los_meses_con_publicaciones(
    fechas: list[tuple[int, int]], serie: list[tuple[int, int, float]]
) -> None:
    assert [(e.mes_numero, e.count, e.media) for e in _estacionalidad(fechas)] == serie
