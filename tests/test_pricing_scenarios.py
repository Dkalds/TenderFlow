"""Escenarios de precio del expediente: cohorte relajada, base del IVA y expediente ausente.

La respuesta completa con una muestra robusta la fija el golden de
``test_s3_1_predicciones_lote.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from services.ml.pricing_scenarios import PriceScenariosResult, get_price_scenarios

_EXPEDIENTE = {
    "id_externo": "TARGET",
    "titulo": "Migración ERP",
    "organo_contratacion": "Órgano A",
    "cpv": "72000000",
    "importe": 100_000.0,
    "importe_tipo": "sin_iva",
    "importe_base_sin_iva": 100_000.0,
}


def _escenarios(expediente: dict[str, Any] | None) -> PriceScenariosResult | None:
    """Sobre un histórico de tres bajas de otro órgano."""
    historico = [
        {
            "licitacion_id": f"H-{i}",
            "organo_contratacion": "Otro órgano",
            "cpv": "72000000",
            "importe_licitacion": 100_000.0,
            "importe_adjudicado": 90_000.0 - i * 1_000,
            "n_ofertas_recibidas": 3,
        }
        for i in range(3)
    ]
    repo = Mock()
    repo.get_target.return_value = expediente
    repo.load_history.return_value = historico
    return get_price_scenarios("TARGET", expected_competition=3, repository=repo)


def test_price_scenarios_relax_cohort_and_flag_small_sample() -> None:
    result = _escenarios(_EXPEDIENTE)

    assert result is not None
    assert result.sample_quality == "insuficiente"
    assert result.cohort == ["cpv4", "importe", "competencia"]
    assert result.distribution is not None
    assert result.distribution.n == 3
    payload = result.model_dump()
    assert payload["win_probability_gate"]["available"] is False
    assert "win_probability" not in payload
    assert all("probability" not in scenario for scenario in payload["scenarios"])


@pytest.mark.parametrize(
    ("importe_tipo", "base"),
    [
        ("sin_iva", "sin_iva"),
        ("con_iva", "con_iva"),
        ("desconocido", "desconocido"),
        (None, "desconocido"),
    ],
)
def test_price_scenarios_declaran_la_base_del_presupuesto(importe_tipo, base) -> None:
    """El presupuesto conserva su base; solo se calculan precios si es sin IVA."""
    result = _escenarios({**_EXPEDIENTE, "importe_tipo": importe_tipo})
    assert result is not None
    assert result.tender_amount_base == base
    assert bool(result.scenarios) == (base == "sin_iva")


def test_price_scenarios_missing_tender_returns_none() -> None:
    assert _escenarios(None) is None
