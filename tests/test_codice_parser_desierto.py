"""``TenderResult`` sin ganador → ``licitaciones.algun_lote_desierto``.

El caso real vive en el golden; aquí van los bordes y la persistencia.
"""

from __future__ import annotations

import pytest

from db.database import connect
from db.upsert import Licitacion, upsert_licitaciones
from scraper.connectors.pscp import _desierto
from tests.codice_comun import LOS_DOS_PARSERS, entry


def _resultado(codigo: str) -> str:
    return f"<cac:TenderResult><cbc:ResultCode>{codigo}</cbc:ResultCode></cac:TenderResult>"


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("codigos", "esperado"),
    [
        pytest.param([], None, id="sin-resultado-no-se-sabe"),
        pytest.param(["8", "9"], False, id="adjudicado-y-formalizado"),
        pytest.param(["4", "5"], False, id="desistimiento-y-renuncia-no-son-desierto"),
        pytest.param(["8", "3"], True, id="basta-un-lote"),
        pytest.param([" 7 "], True, id="definitivo"),
        pytest.param(["6"], True, id="provisional"),
    ],
)
def test_algun_lote_desierto(parse, codigos: list[str], esperado: bool | None) -> None:
    assert parse(entry("".join(map(_resultado, codigos)))).algun_lote_desierto is esperado


@pytest.mark.parametrize(
    ("resultado", "de_un_lote", "esperado"),
    [
        ("Desert", False, True),
        ("Desert", True, True),
        ("Adjudicació", False, False),
        # Un lote adjudicado no dice nada de los demás.
        ("Adjudicació", True, None),
        (None, False, None),
    ],
)
def test_desierto_en_pscp(resultado: str | None, de_un_lote: bool, esperado: bool | None) -> None:
    assert _desierto(resultado, de_un_lote=de_un_lote) is esperado


@pytest.mark.parametrize(
    ("reingesta", "guardado"),
    [
        pytest.param(None, True, id="sin-el-dato-no-borra"),
        pytest.param(False, False, id="corregido-en-la-fuente"),
    ],
)
def test_reingesta_del_desierto(tmp_db, reingesta: bool | None, guardado: bool) -> None:
    for valor in (True, reingesta):
        upsert_licitaciones(
            [Licitacion(id_externo="D-1", titulo="Soporte SAP", algun_lote_desierto=valor)]
        )
    with connect() as c:
        fila = c.execute(
            "SELECT algun_lote_desierto FROM licitaciones WHERE id_externo = 'D-1'"
        ).fetchone()
    assert fila[0] is guardado
