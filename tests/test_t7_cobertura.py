"""Cobertura declarada (T7 / D16): estados, exclusiones y endpoint público.

La página `/cobertura` no puede volver a ser prosa: las fuentes y sus estados salen del
inventario y viajan por ``GET /api/v1/publico/cobertura``. Sin BD: el endpoint no consulta
nada, así que se monta un router pelado.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import get_args
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.publico import EstadoCoberturaApi, router
from scheduler.healthcheck import comprobar_frescura_fuentes
from scraper.connectors import (
    FUERA_DE_ALCANCE,
    REGISTERED_SOURCES,
    REGISTERED_SOURCES_BY_ID,
    VIA_DE_ENTRADA_FUERA_DE_ALCANCE,
    EstadoCobertura,
)
from scripts.check_openapi_contract import _is_opaque

_RUTA = "/api/v1/publico/cobertura"


@pytest.fixture(scope="module")
def app() -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return app


def test_el_contrato_publico_declara_los_mismos_tres_estados() -> None:
    """``api.routes.publico`` copia el ``Literal`` para no arrastrar el scraper al arranque."""
    assert set(get_args(EstadoCoberturaApi)) == set(get_args(EstadoCobertura))
    assert set(get_args(EstadoCobertura)) == {"activa", "opcional", "fuera_de_alcance"}


@pytest.mark.parametrize(
    ("source_id", "estado"),
    [
        *((s, "opcional") for s in ("pscp", "tacrc", "placsp_watched_company_awards")),
        *((s, "activa") for s in ("placsp", "ted", "galicia_rss", "euskadi_rss")),
    ],
)
def test_opcional_sigue_derivandose_del_estado(source_id: str, estado: str) -> None:
    """``scheduler/healthcheck.py`` pregunta ``fuente.opcional``, no el estado."""
    fuente = REGISTERED_SOURCES_BY_ID[source_id]
    assert (fuente.estado, fuente.opcional) == (estado, estado == "opcional")


def test_una_fuente_fuera_de_alcance_no_se_le_exige_frescura() -> None:
    """Sin esto, retirar una fuente seguiría alertando cada seis horas."""
    retirada = replace(REGISTERED_SOURCES[0], estado="fuera_de_alcance")
    with patch("scraper.connectors.REGISTERED_SOURCES", (retirada,)):
        resultado = comprobar_frescura_fuentes(MagicMock(list_health=list))

    assert resultado["sin_registro"] == []
    assert resultado["fuentes"] == {}


def test_lo_que_queda_fuera_esta_declarado_con_fecha_y_decision() -> None:
    ambitos = " | ".join(a.ambito.lower() for a in FUERA_DE_ALCANCE)
    assert "contratos menores" in ambitos
    assert "boe" in ambitos
    assert "portales autonómicos" in ambitos
    assert {a.decision for a in FUERA_DE_ALCANCE} == {"D16"}
    # Fecha ISO y no prosa: sin ella no se distingue de «todavía no llegamos».
    assert [a for a in FUERA_DE_ALCANCE if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.desde)] == []

    assert "por escrito" in VIA_DE_ENTRADA_FUERA_DE_ALCANCE.lower()


#: Marcas de relleno de ``web/src/lib/legal-placeholder.ts``: estos campos son copy
#: publicado que entra por el JSON sin pasar por él.
_RELLENO = re.compile(
    "placeholder|por completar|pendiente de|sin definir|a rellenar|cambiar esto"
    "|no desplegar|sin validez|lorem|dummy|tbd|xxx",
    re.IGNORECASE,
)


@pytest.mark.parametrize(
    "texto",
    [
        *(t for f in REGISTERED_SOURCES for t in (f.nombre, f.alcance)),
        *(t for a in FUERA_DE_ALCANCE for t in (a.ambito, a.motivo)),
        VIA_DE_ENTRADA_FUERA_DE_ALCANCE,
    ],
)
def test_ningun_texto_publicado_es_un_relleno_ni_va_vacio(texto: str) -> None:
    assert texto.strip()
    assert not _RELLENO.search(texto)


def test_publica_las_dos_listas_sin_autenticacion_y_nada_mas(app: FastAPI) -> None:
    """Igualdad exacta: ni ``modulo`` ni ``motivo`` del umbral, que son operativos, ni un
    recuento, que se leería como cuota de mercado (``docs/regional-source-coverage.md``)."""
    respuesta = TestClient(app).get(_RUTA)

    assert respuesta.status_code == 200
    assert "public" in respuesta.headers["cache-control"]
    assert respuesta.json() == {
        "fuentes": [
            {
                "source_id": f.source_id,
                "nombre": f.nombre,
                "estado": f.estado,
                "alcance": f.alcance,
                "max_lag_hours": f.max_lag_hours,
            }
            for f in REGISTERED_SOURCES
        ],
        "fuera_de_alcance": [
            {"ambito": a.ambito, "motivo": a.motivo, "decision": a.decision, "desde": a.desde}
            for a in FUERA_DE_ALCANCE
        ],
        "via_de_entrada": VIA_DE_ENTRADA_FUERA_DE_ALCANCE,
    }


def test_la_operacion_nace_tipada_y_no_opaca(app: FastAPI) -> None:
    """Invariante 5 de AGENTS.md, con el predicado del gate sobre el esquema de ahora mismo."""
    spec = app.openapi()
    respuesta = spec["paths"][_RUTA]["get"]["responses"]["200"]
    esquema = respuesta["content"]["application/json"]["schema"]
    assert esquema["$ref"].endswith("/Cobertura")

    componentes = spec["components"]["schemas"]
    for tipo in ("Cobertura", "FuenteCobertura", "AmbitoFueraDeAlcance"):
        assert not _is_opaque(componentes[tipo]), tipo
    # Enumeración cerrada: el cliente TS distingue los tres casos sin repetir la lista.
    estado = componentes["FuenteCobertura"]["properties"]["estado"]
    assert set(estado["enum"]) == set(get_args(EstadoCobertura))
