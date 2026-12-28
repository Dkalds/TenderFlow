"""Qué etiqueta de familia sale de una fila de `ml_feedback`.

`relevante` significó «es SAP» y desde `revision_ti` significa «es TI»: una fila
vieja sin tecnología no dice nada de familias, valga lo que valga su `relevante`.
"""

from __future__ import annotations

import pytest

from db.repositories.licitaciones import etiqueta_humana


@pytest.mark.parametrize(
    ("source", "relevante", "tecnologia", "secundarias", "esperada"),
    [
        ("revision_ti", 1, "ERP", '["SAP"]', "ERP,SAP"),
        ("revision_ti", 1, None, None, ""),  # TI sin familia: negativo de todas
        ("revision_ti", 0, None, None, ""),  # no es TI: negativo de todas
        ("human", 1, "SAP", None, "SAP"),  # heredada con tecnología: vale
        ("human", 0, None, None, None),  # heredada sin tecnología: no se pronuncia
        ("human", 1, None, None, None),
        ("human", 0, "ORACLE", None, "ORACLE"),
    ],
)
def test_etiqueta_humana(source, relevante, tecnologia, secundarias, esperada) -> None:
    assert etiqueta_humana(source, relevante, tecnologia, secundarias) == esperada
