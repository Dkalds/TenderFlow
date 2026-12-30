"""El ámbito de la organización acota el Radar sólo cuando nadie filtra a mano.

El resto de dimensiones del ámbito está en ``test_radar_ambito_f61.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from db.repositories.aggregates import LicitacionesFilters
from services.analytics.scoring import _ambito_como_filtros

_SAP = LicitacionesFilters(tecnologia="SAP")


@pytest.mark.parametrize(
    ("ambito", "tecnologia", "filtros"),
    [
        pytest.param(
            {"tecnologias": [" sap", "Microsoft", ""]},
            None,
            LicitacionesFilters(tecnologia="SAP,MICROSOFT"),
            id="csv_normalizado",
        ),
        pytest.param(
            {"tecnologias": ["SAP"], "ccaas": ["Madrid"]},
            "ORACLE",
            LicitacionesFilters(tecnologia="ORACLE"),
            id="el_filtro_manual_manda",
        ),
        pytest.param(
            {
                "tecnologias": ["SAP"],
                "cpvs": ["72", "48"],
                "ccaas": ["Madrid", "Cataluña"],
                "importe_min": 100_000,
            },
            None,
            LicitacionesFilters(
                tecnologia="SAP",
                cpv_prefijos="72,48",
                ccaa="Madrid,Cataluña",
                importe_min=100_000,
            ),
            id="no_se_queda_en_las_tecnologias",
        ),
        pytest.param({"tecnologias": []}, None, LicitacionesFilters(), id="vacia"),
        pytest.param({"tecnologias": "SAP"}, None, LicitacionesFilters(), id="corrupta"),
        # El modelo declara `extra="forbid"`: una clave desconocida no tira el ámbito entero.
        pytest.param(
            {"tecnologias": ["SAP"], "clave_de_otra_version": 1}, None, _SAP, id="clave_futura"
        ),
        pytest.param(RuntimeError("sin base de datos"), None, LicitacionesFilters(), id="fallo"),
    ],
)
def test_del_ambito_a_los_filtros(
    ambito: Any, tecnologia: str | None, filtros: LicitacionesFilters
) -> None:
    settings = "db.repositories.organizations.OrganizationRepository.get_settings"
    with patch(settings, side_effect=[ambito]):
        assert _ambito_como_filtros(7, tecnologia) == filtros


def test_sin_organizacion_no_acota() -> None:
    assert _ambito_como_filtros(None, None) == LicitacionesFilters()
