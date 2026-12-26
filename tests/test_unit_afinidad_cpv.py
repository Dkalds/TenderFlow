"""La similitud por CPV respeta la jerarquía del código que puso el usuario."""

from __future__ import annotations

import pytest

from services.analytics.affinity import _cpv_similarity


@pytest.mark.parametrize(
    ("licitacion", "perfil", "esperado"),
    [
        # Raíz de división: es lo que sugiere el campo de «Mi perfil», y al
        # compararse como «7200» dejaba fuera casi toda la división 72.
        ("72267000", "72000000", 0.8),
        ("72500000", "72000000", 0.8),
        ("48800000", "72000000", 0.0),
        # Grupo: cubre sus clases, no el resto de la división.
        ("72267000", "72200000", 0.8),
        ("72500000", "72200000", 0.0),
        # Lo que ya casaba sigue igual.
        ("72000000", "72000000", 1.0),
        ("72267000", "72267000", 1.0),
        ("72262000", "72267000", 0.8),
        ("72262000", "7226", 0.8),
        ("72212000", "72267000", 0.0),
        # El cero de «30» y «90» es parte de la división, no relleno.
        ("30200000", "30000000", 0.8),
        ("39160000", "30000000", 0.0),
        ("03100000", "03000000", 0.8),
        # Sin CPV no hay nada que comparar.
        (None, "72000000", 0.0),
        ("", "72000000", 0.0),
    ],
)
def test_similitud_por_nivel(licitacion: str | None, perfil: str, esperado: float) -> None:
    assert _cpv_similarity(licitacion, (perfil,)) == esperado


def test_gana_el_mejor_de_varios_y_sin_cpvs_no_hay_similitud() -> None:
    assert _cpv_similarity("72267000", ("72000000", "72267000")) == 1.0
    assert _cpv_similarity("72267000", ()) == 0.0
