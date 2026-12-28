"""`calientes` del Resumen se documenta como «Grandes en plazo» en las tres
superficies que lo sirven, para no confundirlo con la banda `Caliente` del score."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from api.routes.notifications import HoyCounters
from services.analytics.overview import OverviewResult
from services.analytics.resumen import ResumenHoyResult
from shared.dto import DESCRIPCION_GRANDES_EN_PLAZO


@pytest.mark.parametrize(
    ("modelo", "campo"),
    [
        (ResumenHoyResult, "calientes"),
        (HoyCounters, "calientes"),
        (OverviewResult, "calientes_hoy"),
    ],
)
def test_el_campo_declara_su_definicion(modelo: type[BaseModel], campo: str) -> None:
    info = modelo.model_fields[campo]
    assert info.description == DESCRIPCION_GRANDES_EN_PLAZO
    assert info.default == 0
