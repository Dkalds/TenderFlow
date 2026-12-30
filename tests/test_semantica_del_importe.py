"""El importe dice de qué base es (C1.1, ADR-032): sin IVA, con IVA o el valor estimado.

``TaxExclusiveAmount`` es la base sin IVA y ``TotalAmount`` lo incluye: mezclarlos en una
baja inventa un 21 %.
"""

from __future__ import annotations

import pytest

from db.sql_fragments import BASE_MIXTA, BASE_SIN_IVA
from scraper.codice_parser import (
    TIPO_CON_IVA,
    TIPO_SIN_IVA,
    ImportesProyecto,
    _importes_del_proyecto,
)
from services.competitive.bajas import _filtro_de_base
from tests.codice_comun import entry

_SIN_IVA = "<cbc:TaxExclusiveAmount>100000.00</cbc:TaxExclusiveAmount>"
_CON_IVA = "<cbc:TotalAmount>121000.00</cbc:TotalAmount>"
_ESTIMADO = "<cbc:EstimatedOverallContractAmount>200000.00</cbc:EstimatedOverallContractAmount>"


@pytest.mark.parametrize(
    ("publicados", "esperado"),
    [
        # `importe` es el alias de la base sin IVA que leen los consumidores.
        pytest.param(
            _SIN_IVA + _CON_IVA + _ESTIMADO,
            ImportesProyecto(100_000.0, 100_000.0, 121_000.0, 200_000.0, TIPO_SIN_IVA),
            id="los tres por separado",
        ),
        pytest.param(
            _CON_IVA,
            ImportesProyecto(121_000.0, None, 121_000.0, None, TIPO_CON_IVA),
            id="cae al que lleva IVA y lo dice",
        ),
        # `None` (la fuente no publicó importe) es distinto de `desconocido`.
        pytest.param("", ImportesProyecto(None, None, None, None, None), id="ninguno"),
        pytest.param(
            _ESTIMADO,
            ImportesProyecto(None, None, None, 200_000.0, None),
            id="el estimado no depende del presupuesto",
        ),
    ],
)
def test_importes_del_proyecto(publicados: str, esperado: ImportesProyecto) -> None:
    proyecto = (
        f"<cac:ProcurementProject><cac:BudgetAmount>{publicados}</cac:BudgetAmount>"
        "</cac:ProcurementProject>"
    )
    assert _importes_del_proyecto(entry(proyecto), ".//cac:ProcurementProject") == esperado


@pytest.mark.parametrize(
    ("estricto", "predicado", "base"),
    [
        # El histórico sin base entra, y por eso la etiqueta no puede ser «sin IVA».
        (False, "COALESCE(l.importe_tipo, 'desconocido') <> 'con_iva'", BASE_MIXTA),
        (True, "l.importe_tipo = 'sin_iva' AND l.importe_base_sin_iva IS NOT NULL", BASE_SIN_IVA),
    ],
    ids=["por defecto", "estricto"],
)
def test_una_baja_no_mezcla_bases_y_declara_la_suya(
    estricto: bool, predicado: str, base: str
) -> None:
    # Un lote solo entra si acredita su propia base: la del expediente no vale por él.
    de_lote = "CASE WHEN a.lote_id IS NOT NULL THEN lo.importe_tipo = 'sin_iva'"
    assert _filtro_de_base(estricto) == (f"({de_lote} ELSE {predicado} END)", base)
