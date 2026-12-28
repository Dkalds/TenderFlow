"""La analítica de competidores no junta licitadores por un NIF de relleno o enmascarado.

La identidad se calcula en SQL con una lista literal de placeholders, que no ve
``*****0413**``: el relleno se quita antes, en pandas, igual que en
``services/entity_resolution.py``. Sin Postgres: el resolvedor SQL se sustituye
por uno que anota los NIF que recibe.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from services.analytics import competitors


@pytest.fixture()
def nifs_al_sql(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    recibidos: list[str | None] = []

    def resolver(**kwargs: Any) -> list[str]:
        recibidos.extend(kwargs["nifs"])
        return [f"k{i}" for i in range(len(kwargs["nifs"]))]

    monkeypatch.setattr("db.repositories.competitor_identity.resolve_identity_for_rows", resolver)
    return recibidos


def test_el_relleno_y_el_enmascarado_no_llegan_como_clave(nifs_al_sql: list[str | None]) -> None:
    filas = pd.DataFrame(
        {
            "nombre": ["Norte SL", "Sur SL", "Este SL", "Oeste SL"],
            "nif": ["0", "*****0413**", "N/A", "B12345674"],  # pragma: allowlist secret
        }
    ).reindex(columns=competitors._COLUMNAS)

    preparado = competitors._prepare_company_identity(filas)

    assert nifs_al_sql == [None, None, None, "B12345674"]  # pragma: allowlist secret
    assert preparado["_nif_key"].isna().tolist() == [True, True, True, False]
