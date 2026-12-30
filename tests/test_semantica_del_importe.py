"""El importe dice de qué base es (C1.1, ADR-032): sin IVA, con IVA o el valor estimado.

``TaxExclusiveAmount`` es la base sin IVA y ``TotalAmount`` lo incluye: mezclarlos en una
baja inventa un 21 %.
"""

from __future__ import annotations

import pytest

from db.repositories.bajas import filas_bajas_agregadas
from db.sql_fragments import BASE_MIXTA, BASE_SIN_IVA
from scraper.codice_parser import (
    TIPO_CON_IVA,
    TIPO_SIN_IVA,
    ImportesProyecto,
    _importes_del_proyecto,
)
from services.competitive.bajas import _filtro_de_base
from tests.codice_comun import entry
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_adjudicacion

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


#: ``(órgano, importe_tipo, importe, importe_base_sin_iva)``; el órgano es también el id.
_EXPEDIENTES = (
    ("Declarada", "sin_iva", 121.0, 100.0),
    ("Sin la cifra", "sin_iva", 100.0, None),
    ("Desconocido", "desconocido", 100.0, 100.0),
    ("Sin tipo", None, 100.0, None),
    ("Con IVA", "con_iva", 121.0, None),
)


@pytest.mark.parametrize(
    ("estricto", "base", "entran"),
    [
        # El histórico sin base entra, y por eso la etiqueta no puede ser «sin IVA». Un
        # `sin_iva` sin la cifra de la base no: es el valor estimado o lo adjudicado (ADR-049).
        (False, BASE_MIXTA, {"Declarada", "Desconocido", "Sin tipo"}),
        (True, BASE_SIN_IVA, {"Declarada"}),
    ],
    ids=["por defecto", "estricto"],
)
def test_una_baja_no_mezcla_bases_y_declara_la_suya(
    db, estricto: bool, base: str, entran: set[str]
) -> None:
    adjudicado = {"importe_adjudicado": 80.0, "fecha_adjudicacion": "2026-03-15"}
    for organo, tipo, importe, sin_iva in _EXPEDIENTES:
        sembrar_licitacion(
            organo,
            "Soporte TI",
            organo_contratacion=organo,
            importe=importe,
            importe_base_sin_iva=sin_iva,
            importe_tipo=tipo,
        )
        sembrar_adjudicacion(organo, "ALFA SA", **adjudicado)
    # Un lote solo entra si acredita su propia base: la del expediente no vale por él.
    for organo, del_expediente, del_lote in (
        ("Lote declarado", "con_iva", "sin_iva"),
        ("Lote sin declarar", "sin_iva", None),
    ):
        sembrar_licitacion(
            organo,
            "Soporte TI",
            organo_contratacion=organo,
            importe=1_000.0,
            importe_base_sin_iva=1_000.0,
            importe_tipo=del_expediente,
        )
        lote = insertar(
            "lotes",
            licitacion_id=organo,
            numero="1",
            importe=100.0,
            importe_tipo=del_lote,
            fecha_extraccion="2026-09-01T08:00:00+00:00",
        )
        sembrar_adjudicacion(organo, "ALFA SA", lote_id=lote, **adjudicado)

    filtro, declarada = _filtro_de_base(estricto)
    filas = filas_bajas_agregadas(
        group_by="organo",
        filtro_base=filtro,
        min_contratos=1,
        cpv_prefix=None,
        ccaa=None,
        limit=50,
        fecha_desde=None,
        fecha_hasta=None,
        importe_min=None,
    )
    assert declarada == base
    assert {f["grupo"]: f["baja_media_pct"] for f in filas} == dict.fromkeys(
        entran | {"Lote declarado"}, 20.0
    )
