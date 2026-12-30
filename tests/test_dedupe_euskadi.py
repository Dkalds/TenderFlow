"""Dedupe del RSS de Euskadi contra las agregadas de PLACSP.

El mismo anuncio llega por ``euskadi_rss`` y, días después, por ``placsp_agregadas``,
con la misma carpeta del portal vasco en la URL. El par es real (Galdakao).
"""

from __future__ import annotations

from typing import Any

import pytest

from services.dedupe import detect_duplicados_euskadi
from tests.dedupe_comun import marcas, sembrar

_RSS = {
    "id_externo": "euskadi_rss:expjaso753117",
    "url": "https://www.euskadi.eus/contenidos/anuncio_contratacion/expjaso753117/es_doc/index.html",
    "fuente": "euskadi_rss",
    "organo_contratacion": None,
    "importe": None,
    "tecnologia": "DESARROLLO",
}
_AGREGADA = {
    "id_externo": "placsp_agregadas:18512_18513_18515:9173/2026",
    "url": "https://www.contratacion.euskadi.eus/webkpe00-kpeperfi/es/contenidos/"
    "anuncio_contratacion/expjaso753117/es_doc/index.html",
    "fuente": "placsp_agregadas",
    "estado": "RES",
}


def test_integration_la_agregada_que_llega_despues_se_queda_como_canonica(db: Any) -> None:
    sembrar(_RSS)
    assert detect_duplicados_euskadi().confirmados == 0

    sembrar(_AGREGADA)
    assert detect_duplicados_euskadi().confirmados == 1
    assert marcas() == {
        _RSS["id_externo"]: (
            _AGREGADA["id_externo"],
            "confirmed",
            "carpeta_euskadi:expjaso753117",
        )
    }
    # Idempotente: la fila ya marcada no vuelve a evaluarse.
    assert detect_duplicados_euskadi().evaluadas == 0


@pytest.mark.parametrize(
    "campos",
    [{"importe": None}, {"estado": "PRE"}],
    ids=["no-publicable-sin-importe-ni-descripcion", "anuncio-previo"],
)
def test_integration_no_se_esconde_el_rss_tras_una_agregada_que_no_lo_sustituye(
    db: Any, campos: dict[str, Any]
) -> None:
    sembrar(_RSS, {**_AGREGADA, **campos})

    assert detect_duplicados_euskadi().confirmados == 0
    assert marcas() == {}
