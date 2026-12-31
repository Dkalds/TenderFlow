"""Los conectores declaran la base del importe (ADR-032, D21).

Cada fuente publica su importe de una forma distinta; estos tests fijan la
semántica de cada una, para que ninguna fila nazca con ``importe_tipo IS NULL``.
"""

from __future__ import annotations

from typing import Any

import pytest

from scraper.connectors.base import RawNotice
from scraper.connectors.galicia import GaliciaRssConnector
from scraper.connectors.pscp import PscpConnector, _importes
from scraper.connectors.regional_rss import _tipo_de_importe
from scraper.connectors.ted import _FIELDS
from tests.conectores_comun import parsear_pscp, parsear_ted

_CAMPOS = (
    "importe",
    "importe_tipo",
    "importe_base_sin_iva",
    "importe_con_iva",
    "valor_estimado",
)


def _importes_de(parsed: Any) -> dict[str, Any]:
    """Los campos de importe que la licitación rellena."""
    valores = {campo: getattr(parsed.licitacion, campo) for campo in _CAMPOS}
    return {campo: valor for campo, valor in valores.items() if valor is not None}


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        pytest.param(
            {"pressupost_licitacio_sense": "100000", "pressupost_licitacio_amb": "121000"},
            {
                "importe": 100000.0,
                "importe_tipo": "sin_iva",
                "importe_base_sin_iva": 100000.0,
                "importe_con_iva": 121000.0,
            },
            id="sense-y-amb",
        ),
        pytest.param(
            {"pressupost_licitacio_amb": "121000"},
            {"importe": 121000.0, "importe_tipo": "con_iva", "importe_con_iva": 121000.0},
            id="solo-amb-no-se-hace-pasar-por-base",
        ),
        # La LCSP lo define sin IVA, pero no es el presupuesto base: si llegara a
        # `importe_base_sin_iva`, las bajas se medirían contra él.
        pytest.param(
            {"valor_estimat_contracte": "250000"},
            {"importe": 250000.0, "importe_tipo": "sin_iva", "valor_estimado": 250000.0},
            id="valor-estimado",
        ),
        pytest.param({}, {}, id="sin-importe-no-inventa-tipo"),
    ],
)
def test_pscp(campos: dict[str, str], esperado: dict[str, Any]) -> None:
    assert _importes_de(parsear_pscp(**campos)) == esperado


@pytest.mark.parametrize(
    ("campos", "tipo"),
    [
        pytest.param({"import_adjudicacio_amb_iva": "931.1"}, "con_iva", id="adjudicado-con-iva"),
        pytest.param({"pressupost_licitacio": "931.1"}, "desconocido", id="historico-sin-sufijo"),
    ],
)
def test_pscp_importes_sin_base_declarada(campos: dict[str, str], tipo: str) -> None:
    assert _importes(campos) == {"importe": 931.1, "importe_tipo": tipo}


def test_pscp_agregada_lleva_lo_adjudicado_sin_iva_y_no_lo_hace_presupuesto() -> None:
    """Contrato menor agregado tal como lo sirve la API (expediente 2302/081): sin
    presupuesto ni valor estimado, solo lo adjudicado."""
    agregada = {
        "codi_expedient": "2302/081",
        "tipus_contracte": "Subministraments",
        "procediment": "Contracte menor",
        "fase_publicacio": "Publicació agregada de contractes",
        "denominacio": "Compra de llicències Office",
        "codi_cpv": "72267000-4",
        "identificacio_adjudicatari": "B61172219",
        "denominacio_adjudicatari": "SEIDOR SOLUTIONS S.L.",
        "import_adjudicacio_sense": "769.5",
        "import_adjudicacio_amb_iva": "931.1",
        "data_adjudicacio_contracte": "2023-02-23T00:00:00.000",
        "data_publicacio_contracte": "2023-06-01T12:03:00.000",
    }
    parsed = PscpConnector(dataset_id="test-test").parse(RawNotice("2302/081", agregada))

    assert parsed is not None
    assert _importes_de(parsed) == {"importe": 769.5, "importe_tipo": "sin_iva"}
    assert parsed.adjudicaciones[0].importe_adjudicado == 769.5


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        pytest.param(
            {"estimated-value-proc": "4562500"},
            {"importe": 4562500.0, "importe_tipo": "sin_iva", "valor_estimado": 4562500.0},
            id="valor-estimado",
        ),
        # BT-161 sin valor estimado: forma real del 748601-2026.
        pytest.param(
            {
                "notice-type": "can-standard",
                "result-value-notice": "661676",
                "tender-value": ["661676"],
            },
            {"importe": 661676.0, "importe_tipo": "sin_iva"},
            id="valor-del-resultado",
        ),
        # Forma real del 509147-2026: BT-27 solo en el lote, como lista.
        pytest.param(
            {
                "notice-type": "can-social",
                "estimated-value-lot": ["332089.6"],
                "estimated-value-cur-lot": ["EUR"],
                "result-value-notice": "76000",
            },
            {"importe": 332089.6, "importe_tipo": "sin_iva", "valor_estimado": 332089.6},
            id="valor-estimado-del-lote",
        ),
        pytest.param(
            {"estimated-value-lot": ["100000", "50000.5"]},
            {"importe": 150000.5, "importe_tipo": "sin_iva", "valor_estimado": 150000.5},
            id="suma-de-lotes",
        ),
        pytest.param(
            {"estimated-value-lot": ["100000", "n/d"], "result-value-notice": "90000"},
            {"importe": 90000.0, "importe_tipo": "sin_iva"},
            id="un-lote-ilegible-no-da-suma-parcial",
        ),
        pytest.param(
            {"estimated-value-proc": "NaN", "result-value-notice": "90000"},
            {"importe": 90000.0, "importe_tipo": "sin_iva"},
            id="lo-que-no-es-un-numero-no-cuenta",
        ),
        pytest.param(
            {"estimated-value-proc": "9" * 401, "result-value-notice": 10**400},
            {},
            id="una-cifra-desmedida-no-cuenta",
        ),
        pytest.param({}, {}, id="sin-importe-no-inventa-tipo"),
    ],
)
def test_ted(campos: dict[str, Any], esperado: dict[str, Any]) -> None:
    assert _importes_de(parsear_ted(campos)) == esperado


def test_ted_pide_el_valor_estimado_del_lote() -> None:
    assert "estimated-value-lot" in _FIELDS


@pytest.mark.parametrize(
    ("texto", "importe", "tipo"),
    [
        ("Importe: 2.364.210,48 €", 2364210.48, "desconocido"),
        ("Importe (sin IVA): 1.000 €", 1000.0, "sin_iva"),
        ("Importe sen IVE: 1.000 €", 1000.0, "sin_iva"),
        ("Import sense IVA: 1.000 €", 1000.0, "sin_iva"),
        ("Importe IVA excluido: 1.000 €", 1000.0, "sin_iva"),
        ("Zenbatekoa (BEZ gabe): 1.000 €", 1000.0, "sin_iva"),
        ("Importe (IVA incluido): 1.210 €", 1210.0, "con_iva"),
        ("Importe con IVA: 1.210 €", 1210.0, "con_iva"),
        ("Importe sin IVA: 1.000 €. Importe con IVA: 1.210 €", 1000.0, "desconocido"),
        ("Sin importe publicado", None, None),
    ],
)
def test_rss_declara_la_base_en_las_lenguas_de_los_feeds(
    texto: str, importe: float | None, tipo: str | None
) -> None:
    assert _tipo_de_importe(texto, importe) == tipo


def test_rss_la_fila_de_galicia_lleva_tipo() -> None:
    aviso = {
        "title": "Servizo de mantemento SAP - ID: 1",
        "description": "<p><b>Importe:</b> 2.364.210,48 &euro; (sen IVE)</p>",
        "published": "2026-07-29T07:53:00+00:00",
        "link": "https://www.contratosdegalicia.gal/licitacion?N=1",
    }
    parsed = GaliciaRssConnector().parse(RawNotice(natural_id="1", payload=aviso))

    assert parsed is not None
    assert parsed.licitacion.importe_tipo == "sin_iva"
    assert parsed.licitacion.importe_base_sin_iva == 2364210.48
