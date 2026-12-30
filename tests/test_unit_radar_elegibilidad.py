"""Tests unitarios de la señal de elegibilidad en el Radar."""

from __future__ import annotations

import pandas as pd

from services.analytics.scoring import evaluar_elegibilidad_lote


def test_contrato_basado_en_marco_marca_no_elegible_si_nif_no_admitido() -> None:
    df = pd.DataFrame(
        [
            {
                "id_externo": "EXP-BASADO-NO",
                "sistema_contratacion": "basado_marco",
                "marco_ref": "ted:100-2026",
            },
            {
                "id_externo": "EXP-BASADO-SI",
                "sistema_contratacion": "basado_marco",
                "marco_ref": "ted:200-2026",
            },
            {
                "id_externo": "EXP-BASADO-SIN-NIF",
                "sistema_contratacion": "basado_sda",
                "marco_ref": "ted:300-2026",
            },
        ]
    )
    resultado = evaluar_elegibilidad_lote(
        df,
        nifs_org={"B12345678"},  # pragma: allowlist secret
        mejor_facturacion=1_000_000.0,
        umbrales_economicos={},
        admitidos_marcos={
            "ted:100-2026": ({"A99999999", "B88888888"}, False),
            "ted:200-2026": ({"B12345678", "A99999999"}, False),  # pragma: allowlist secret
            # Un admitido sin NIF publicado: no se afirma «no elegible» (ADR-014).
            "ted:300-2026": ({"A99999999"}, True),
        },
    )

    assert resultado["EXP-BASADO-NO"][0] == "no_elegible"
    assert "admitidos" in resultado["EXP-BASADO-NO"][1][0]
    assert resultado["EXP-BASADO-SI"] == ("sin_impedimentos", [])
    assert resultado["EXP-BASADO-SIN-NIF"][0] == "revisar"


def test_solvencia_economica_oficial_superior_a_facturacion_marca_no_elegible() -> None:
    df = pd.DataFrame(
        [
            {"id_externo": "EXP-CARA", "sistema_contratacion": None, "marco_ref": None},
            {"id_externo": "EXP-OK", "sistema_contratacion": None, "marco_ref": None},
        ]
    )
    resultado = evaluar_elegibilidad_lote(
        df,
        nifs_org=set(),
        mejor_facturacion=500_000.0,
        umbrales_economicos={"EXP-CARA": 1_500_000.0, "EXP-OK": 400_000.0},
        admitidos_marcos={},
    )

    assert resultado["EXP-CARA"][0] == "no_elegible"
    assert "1.500.000" in resultado["EXP-CARA"][1][0]
    assert resultado["EXP-OK"] == ("sin_impedimentos", [])
