"""``NoticeTypeCode`` de ``ValidNoticeInfo`` → ``licitaciones.tipos_anuncio``.

El caso completo vive en el golden (``15_anuncio_previo_notice_type_code``); aquí van
los bordes y la persistencia.
"""

from __future__ import annotations

import pytest

from db.database import connect
from db.upsert import Licitacion, upsert_licitaciones
from tests.codice_comun import LOS_DOS_PARSERS, anuncio, entry


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("anuncios", "esperado"),
    [
        pytest.param([anuncio("2026-06-01")], None, id="sin-codigo-es-none"),
        pytest.param(
            [
                anuncio("2026-06-01", codigo="DOC_CN"),
                anuncio("2026-03-10", codigo="DOC_PIN_RTL"),
                anuncio("2026-06-15", codigo=" DOC_CN "),
            ],
            "DOC_CN,DOC_PIN_RTL",
            id="crudos-distintos-y-ordenados",
        ),
        pytest.param(
            [anuncio("2026-06-01", codigo="DOC_CD"), anuncio("2026-06-01", codigo="   ")],
            "DOC_CD",
            id="uno-vacio-no-cuenta",
        ),
    ],
)
def test_tipos_de_anuncio(parse, anuncios: list[str], esperado: str | None) -> None:
    assert parse(entry("".join(anuncios))).tipos_anuncio == esperado


@pytest.mark.parametrize(
    ("reingesta", "guardado"),
    [
        pytest.param({"estado": "ADJ"}, "DOC_PIN_RTL", id="sin-el-dato-no-borra"),
        pytest.param(
            {"tipos_anuncio": "DOC_CD,DOC_PIN_RTL"}, "DOC_CD,DOC_PIN_RTL", id="uno-nuevo-sustituye"
        ),
    ],
)
def test_reingesta_de_los_anuncios(tmp_db, reingesta: dict[str, str], guardado: str) -> None:
    base = {"id_externo": "NTC-DB-1", "titulo": "Soporte SAP", "estado": "PUB"}
    upsert_licitaciones([Licitacion(**base, tipos_anuncio="DOC_PIN_RTL")])
    upsert_licitaciones([Licitacion(**(base | reingesta))])

    with connect() as c:
        fila = c.execute(
            "SELECT tipos_anuncio FROM licitaciones WHERE id_externo = 'NTC-DB-1'"
        ).fetchone()
    assert fila[0] == guardado
