"""F1.4 — la tasa de anulación o desierto por órgano, calculada en Postgres."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

from db.repositories.tasas_anulacion import recalcular, tasas_por_organos
from services.analytics._scoring_core import tasa_anulacion
from services.analytics.scoring import _load_tasas_anulacion
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion

_ORGANO = "Ayuntamiento de Anulaciones"
_CUMPLIDORA = "Diputación Cumplidora"


@pytest.fixture(autouse=True)
def _corpus(tmp_db: tuple[ModuleType, Path]) -> None:
    """Diez resueltos (6 adjudicados, 3 anulados, 1 desierto) y cinco abiertos, que no cuentan."""
    estados = ["ADJ"] * 6 + ["ANUL"] * 3 + ["RES"] + ["PUB"] * 5
    filas = [(_ORGANO, e) for e in estados] + [(_CUMPLIDORA, "ADJ")] * 10
    for i, (organo, estado) in enumerate(filas):
        sembrar_licitacion(
            f"{estado}-{i}",
            f"Contrato {i}",
            organo_contratacion=organo,
            estado=estado,
            cpv="72260000",
            fecha_publicacion="2025-06-01",
        )
    # El desierto llega por el resultado de adjudicación, no por el estado.
    sembrar_adjudicacion("RES-9", "Empresa", result_code="3")
    assert recalcular(desde_iso="2024-09-01") > 0


def test_la_tasa_sale_de_sql_con_sus_conteos() -> None:
    tasas = tasas_por_organos([_ORGANO.lower(), _CUMPLIDORA.lower()])
    assert tasas[(_ORGANO.lower(), "*")] == (10, 4)
    assert tasas[(_ORGANO.lower(), "7226")] == (10, 4)
    assert tasas[(_CUMPLIDORA.lower(), "*")] == (10, 0)


def test_recalcular_reemplaza_y_respeta_la_ventana() -> None:
    """Una ventana posterior a todo lo sembrado vacía la tabla: no se acumulan pasadas."""
    assert recalcular(desde_iso="2026-01-01") == 0
    assert tasas_por_organos([_ORGANO.lower()]) == {}


def test_el_scoring_marca_el_organo() -> None:
    casos = [(_ORGANO, "72260000"), (_CUMPLIDORA, "72")]
    tasas = _load_tasas_anulacion(pd.DataFrame(casos, columns=["organo_contratacion", "cpv"]))
    assert tasas is not None
    assert [tasa_anulacion(organo, cpv, tasas) for organo, cpv in casos] == [(0.4, 10), (0.0, 10)]
