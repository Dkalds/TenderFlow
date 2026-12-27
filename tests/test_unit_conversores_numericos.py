"""Los conversores numéricos que reciben ``object`` degradan lo que no es un número.

``numeric`` llega de Postgres como ``Decimal``; un valor que no es número ni
texto (``None``, un objeto cualquiera) cae al valor por defecto de cada uno en
vez de lanzar, igual que hacía el ``TypeError`` que antes capturaban.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from api.routes.feedback import _safe_float
from services.competitive.batallas import _entero, tramo_de
from services.ml.pricing_scenarios import _competition_band
from shared.numeric import formatear_euros


@pytest.mark.parametrize("valor", [None, object(), "abc"])
def test_lo_que_no_es_numero_degrada(valor: object) -> None:
    assert _safe_float(valor) == 0.0
    assert _entero(valor) is None
    assert tramo_de(valor) is None
    assert formatear_euros(valor) == "—"
    assert _competition_band(valor) is None


def test_decimal_se_lee_como_numero() -> None:
    assert _safe_float(Decimal("2.5")) == 2.5
    assert _entero(Decimal("7")) == 7
    assert formatear_euros(Decimal("1500")) == "1.500 €"
    assert _competition_band(Decimal("3")) == "2-4"
