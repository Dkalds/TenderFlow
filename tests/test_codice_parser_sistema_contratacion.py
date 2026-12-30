"""``cbc:ContractingSystemCode`` → ``licitaciones.sistema_contratacion``.

El corpus real no trae el establecimiento de un marco ni de un SDA: esos códigos se
prueban con una entry mínima y la lista oficial (``shared/sistema_contratacion.py``).
Su escritura con COALESCE está en ``test_codice_parser_procedimiento.py``.
"""

from __future__ import annotations

import pytest

from scraper.codice_parser import parse_entry_unfiltered
from shared.sistema_contratacion import BASADOS, MARCOS, SISTEMAS, desde_codice
from tests.codice_comun import LOS_DOS_PARSERS, entry, entry_real


@pytest.mark.parametrize(
    ("fixture", "esperado"),
    [
        # CBA4573/2026, «… Am02 Lote 4»: basado en el AM 02 de la DGRCC.
        ("22_pyme_real.xml", "basado_marco"),
        # CESDA 1750/2026, «Contrato específico basado en el SDA-TIC 3-23 CC».
        ("20_lotes_repiten_presupuesto_real.xml", "basado_sda"),
        ("23_ambos_periodos_real.xml", "basado_sda"),
        ("24_documentos_real.xml", "basado_sda"),
        # Un abierto corriente publica «0»: la fuente dice que no aplica.
        ("21_solvencia_umbral_real.xml", "ninguno"),
    ],
)
def test_expedientes_reales(fixture: str, esperado: str) -> None:
    lic = parse_entry_unfiltered(entry_real(fixture))

    assert lic is not None and lic.sistema_contratacion == esperado


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("codigo", "esperado"),
    [
        ("1", "marco"),
        ("2", "sda"),
        ("3", "basado_marco"),
        ("4", "basado_sda"),
        ("0", "ninguno"),
        # Un código que la lista no trae no se asimila a «ninguno»: no se sabe.
        ("", None),
        ("9", None),
        ("AM", None),
    ],
)
def test_cada_codigo_de_la_lista(parse, codigo: str, esperado: str | None) -> None:
    lic = parse(
        entry(
            f"<cac:TenderingProcess><cbc:ContractingSystemCode>{codigo}"
            "</cbc:ContractingSystemCode></cac:TenderingProcess>"
        )
    )

    assert lic.sistema_contratacion == esperado


@LOS_DOS_PARSERS
def test_sin_codigo_queda_sin_dato(parse) -> None:
    assert parse(entry("<cac:TenderingProcess/>")).sistema_contratacion is None


def test_el_vocabulario_separa_marcos_de_basados() -> None:
    assert MARCOS | BASADOS | {"ninguno"} == set(SISTEMAS)
    assert not MARCOS & BASADOS
    assert desde_codice(" 3 ") == "basado_marco"
