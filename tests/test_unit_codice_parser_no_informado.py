"""Lo que CODICE publica sin informar no se guarda como si fuera un dato.

Fechas derivadas del ``updated``, importes a ``0``, años imposibles y el NUTS de un
territorio mayor que una provincia. Las garantías a ``0`` están en
``test_codice_parser_condiciones.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from scraper.codice_parser import parse_adjudicaciones
from shared.geo import es_nuts_de_pais
from tests.codice_comun import LOS_DOS_PARSERS, adjudicacion, anuncio, entry

_UPDATED = "2026-10-23T17:06:21.032+02:00"


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("cfs", "fecha_publicacion"),
    [
        pytest.param("", "2026-10-23", id="sin-anuncio-es-el-dia-del-updated"),
        pytest.param(anuncio("2026-09-30"), "2026-09-30", id="el-anuncio-gana"),
        pytest.param(anuncio("14/06/2026"), "2026-06-14", id="dia-mes-anio"),
        pytest.param(anuncio("01/02/2026"), "2026-02-01", id="dia-mes-anio-ambiguo"),
        # El mínimo es cronológico: sin normalizar antes ganaría «15/01/2026» como texto.
        pytest.param(anuncio("2026-06-14", "15/01/2026"), "2026-01-15", id="formatos-mezclados"),
    ],
)
def test_fecha_de_publicacion(parse: Any, cfs: str, fecha_publicacion: str) -> None:
    lic = parse(entry(cfs, actualizado=_UPDATED))

    assert lic.fecha_publicacion == fecha_publicacion
    # El timestamp completo no se pierde: es la fecha de actualización de la fuente.
    assert lic.fecha_actualizacion_fuente == _UPDATED


def test_adjudicacion_con_importes_a_cero_los_deja_en_none() -> None:
    """Un ``0`` sería un contrato gratis y una baja del 100 %; lo informado no se toca."""
    a_cero = adjudicacion(importe="0", pagable="0.00", minima="0", maxima="0")
    [adj] = parse_adjudicaciones(entry(a_cero), "NI-001")

    assert (adj.importe_adjudicado, adj.importe_pagable) == (None, None)
    assert (adj.oferta_minima, adj.oferta_maxima) == (None, None)
    assert (adj.nombre, adj.n_ofertas_recibidas) == ("Empresa SL", 5)


@pytest.mark.parametrize(
    ("publicada", "guardada"), [("0025-07-18", None), ("2025-07-18", "2025-07-18")]
)
def test_adjudicacion_con_anio_imposible_queda_sin_fecha(
    publicada: str, guardada: str | None
) -> None:
    """«0025-07-18» es real (una prórroga de 2025) y tumbaba el perfil de la empresa."""
    [adj] = parse_adjudicaciones(entry(adjudicacion(fecha=publicada)), "NI-001")

    assert adj.fecha_adjudicacion == guardada


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("nuts", "subentity", "provincia", "ccaa"),
    [
        ("ES", "España", None, None),
        ("ES300", "Madrid", "Madrid", "Madrid"),
        ("ES30", "Madrid", "Madrid", "Madrid"),  # uniprovincial
        ("ES70", "Canarias", None, "Canarias"),
        ("ES61", "Andalucía", None, "Andalucía"),
        ("ES4", "Centro", None, None),
    ],
)
def test_un_nuts_mayor_que_la_provincia_no_da_provincia(
    parse: Any, nuts: str, subentity: str, provincia: str | None, ccaa: str | None
) -> None:
    lic = parse(
        entry(
            "<cac:ProcurementProject><cac:RealizedLocation>"
            f"<cbc:CountrySubentity>{subentity}</cbc:CountrySubentity>"
            f"<cbc:CountrySubentityCode>{nuts}</cbc:CountrySubentityCode>"
            "</cac:RealizedLocation></cac:ProcurementProject>"
        )
    )

    assert (lic.nuts_code, lic.provincia, lic.ccaa) == (nuts, provincia, ccaa)


@pytest.mark.parametrize(
    ("nuts", "esperado"),
    [
        ("ES", True),
        (" es ", True),
        ("PT", True),
        ("ES3", False),
        ("ES30", False),
        ("ES300", False),
        ("", False),
        (None, False),
    ],
)
def test_es_nuts_de_pais(nuts: str | None, esperado: bool) -> None:
    assert es_nuts_de_pais(nuts) is esperado
