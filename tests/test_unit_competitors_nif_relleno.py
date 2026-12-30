"""La analítica de competidores no junta licitadores por un NIF de relleno o enmascarado."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from services.analytics import competitors


def test_el_relleno_y_el_enmascarado_no_llegan_como_clave(monkeypatch: pytest.MonkeyPatch) -> None:
    """La lista de placeholders del SQL no ve ``*****0413**``: se quita antes, en pandas."""
    nifs_al_sql: list[str | None] = []

    def resolver(**kwargs: Any) -> list[str]:
        nifs_al_sql.extend(kwargs["nifs"])
        return [f"k{i}" for i in range(len(kwargs["nifs"]))]

    monkeypatch.setattr("db.repositories.competitor_identity.resolve_identity_for_rows", resolver)
    filas = pd.DataFrame(
        {
            "nombre": ["Norte SL", "Sur SL", "Este SL", "Oeste SL"],
            "nif": ["0", "*****0413**", "N/A", "B12345674"],  # pragma: allowlist secret
        }
    ).reindex(columns=competitors._COLUMNAS)

    preparado = competitors._prepare_company_identity(filas)

    assert nifs_al_sql == [None, None, None, "B12345674"]  # pragma: allowlist secret
    assert preparado["_nif_key"].isna().tolist() == [True, True, True, False]
