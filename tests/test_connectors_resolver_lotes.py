"""``resolver_lotes_adjudicaciones``: cada adjudicación a su lote, y cuántas no.

El recuento ``sin_lote`` delata un formato de lote que el parser no lee: hasta
2026-10 era el 100 % de los expedientes multilote, y nadie lo vio.
"""

from __future__ import annotations

import pytest

from db.upsert import Adjudicacion
from scraper.connectors.base import resolver_lotes_adjudicaciones


@pytest.mark.parametrize(
    ("numeros", "lotes", "lote_ids", "recuento"),
    [
        (["1", "2"], {"1": 10, "2": 20}, [10, 20], (2, 0)),
        ([None, "9"], {"1": 10, "2": 20}, [None, None], (0, 2)),
        # Con un solo lote, ``NULL`` es el «lote único implícito» de siempre.
        ([None], {"1": 10}, [None], (0, 0)),
        (["1"], {}, [None], (0, 0)),
    ],
    ids=["resueltas", "multilote_sin_lote", "lote_unico_sin_referencia", "sin_lotes"],
)
def test_resuelve_y_cuenta(
    numeros: list[str | None],
    lotes: dict[str, int],
    lote_ids: list[int | None],
    recuento: tuple[int, int],
) -> None:
    adjs = [Adjudicacion(licitacion_id="L1", nombre="E", lote_numero_raw=n) for n in numeros]

    assert resolver_lotes_adjudicaciones({"L1": adjs}, {"L1": lotes}) == recuento
    assert [a.lote_id for a in adjs] == lote_ids
