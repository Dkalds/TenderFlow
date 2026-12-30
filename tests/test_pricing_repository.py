"""``PricingRepository.load_history``: qué bajas entran en la cohorte y sobre qué presupuesto."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.pricing import PricingRepository
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones_batch,
    replace_lotes,
    upsert_licitaciones,
)
from tests.ml_comun import marcar_duplicado

pytestmark = pytest.mark.usefixtures("tmp_db")


def _sembrar(
    lic_id: str, *adjudicados: float, fuente: str = "placsp", lote: float | None = None
) -> None:
    """Un expediente de 90.000 € con una adjudicación por importe; ``lote``, su presupuesto."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic_id,
                titulo=f"Expediente {lic_id}",
                importe=90_000.0,
                organo_contratacion="Ministerio X",
                cpv="72000000",
                fecha_publicacion="2025-05-01",
                analysis_universe="technology_observed",
                fuente=fuente,
            )
        ]
    )
    lote_id = None
    if lote is not None:
        lote_id = replace_lotes(lic_id, [Lote(licitacion_id=lic_id, numero="1", importe=lote)])["1"]
    adjs = [
        Adjudicacion(
            licitacion_id=lic_id,
            nombre=f"Empresa {i} SL",
            nif=f"B0000000{i}",
            importe_adjudicado=importe,
            fecha_adjudicacion="2025-06-01",
            lote_id=lote_id,
        )
        for i, importe in enumerate(adjudicados)
    ]
    assert replace_adjudicaciones_batch({lic_id: adjs})[2] == 0  # ninguna fallida


def _historia() -> list[tuple[Any, ...]]:
    filas = PricingRepository().load_history()
    return [
        (f["licitacion_id"], f["importe_licitacion"], f["importe_adjudicado"])
        for f in sorted(filas, key=lambda f: f["licitacion_id"])
    ]


@pytest.mark.parametrize(
    ("adjudicados", "lote", "presupuesto", "adjudicado"),
    [
        # Contra el presupuesto del expediente, el lote se descartaría como outlier.
        pytest.param([18_000.0], 20_000.0, 20_000.0, 18_000.0, id="el_del_lote"),
        pytest.param([40_000.0], None, 90_000.0, 40_000.0, id="sin_lote_el_del_expediente"),
        # Fila a fila, cada tercio del presupuesto se leería como una baja del 67 %.
        pytest.param([29_000.0] * 3, None, 90_000.0, 87_000.0, id="sin_lote_es_un_solo_precio"),
    ],
)
def test_cada_precio_se_compara_con_su_presupuesto(adjudicados, lote, presupuesto, adjudicado):
    _sembrar("PRICE", *adjudicados, lote=lote)
    assert _historia() == [("PRICE", pytest.approx(presupuesto), pytest.approx(adjudicado))]


def test_ni_los_duplicados_confirmados_ni_ted_entran_en_la_cohorte(db):
    """Un contrato de dos fuentes pesaría doble, y TED no publica presupuesto base."""
    _sembrar("PRICE-CANON", 80_000.0)
    _sembrar("PRICE-DUP", 80_000.0)
    _sembrar("ted:PRICE-1", 80_000.0, fuente="ted")
    with db.connect() as c:
        marcar_duplicado(c, "PRICE-DUP", "PRICE-CANON")

    assert [fila[0] for fila in _historia()] == ["PRICE-CANON"]
