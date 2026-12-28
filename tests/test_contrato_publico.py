"""La superficie pública de la API es un contrato, y como tal se fija aquí.

La lista vive lejos del código (``api/contrato_publico.py``): estos tests evitan
que publique una ruta muerta, un spec con referencias colgando o algo interno.
"""

from __future__ import annotations

from typing import Any

import pytest

from api.app import app
from api.contrato_publico import (
    CONTRATO_PUBLICO,
    EXTENSION,
    claves_publicas,
    filtrar_publico,
    marcar_publicas,
)
from api.errors import referencias

#: Prefijos que **nunca** pueden aparecer en el spec público: la red por si
#: alguien añade a la lista blanca algo de estos árboles sin pensarlo.
_PROHIBIDOS = (
    "/api/v1/admin/",
    "/api/v1/feature-flags",
    "/api/v1/analytics/",
    "/api/v1/pursuits",
    "/api/v1/models/",
    "/api/v1/auth/",
    "/api/v1/publico/",
    "/api/v1/security/",
)

#: **Ratchet.** El contrato vigente, una línea por operación. Añadir aquí es
#: una decisión de producto; quitar es romper a alguien y va por RFC con fecha.
_CONTRATO_PINCHADO: frozenset[tuple[str, str]] = frozenset(
    {
        ("get", "/api/v1/adjudicaciones"),
        ("delete", "/api/v1/follows/{target_type}/{target_id}"),
        ("get", "/api/v1/follows"),
        ("post", "/api/v1/follows"),
        ("get", "/api/v1/empresas"),
        ("get", "/api/v1/empresas/{empresa_id}"),
        ("get", "/api/v1/exports/calendario.ics"),
        ("get", "/api/v1/exports/download"),
        ("get", "/api/v1/health"),
        ("get", "/api/v1/licitaciones"),
        ("get", "/api/v1/licitaciones/cursor"),
        ("get", "/api/v1/licitaciones/{id_externo}"),
        ("get", "/api/v1/licitaciones/{id_externo}/documentos"),
        ("post", "/api/v1/licitaciones/bulk-get"),
        ("post", "/api/v1/licitaciones/search"),
        ("get", "/api/v1/me/data"),
        ("get", "/api/v1/me/keys"),
        ("post", "/api/v1/me/keys"),
        ("post", "/api/v1/me/keys/rotate"),
        ("get", "/api/v1/meta/filters"),
        ("get", "/api/v1/meta/last-extraction"),
        ("get", "/api/v1/resoluciones"),
        ("delete", "/api/v1/watchlist/items/{id_externo}"),
        ("get", "/api/v1/watchlist/items"),
        ("post", "/api/v1/watchlist/items"),
        ("get", "/api/v1/webhooks"),
        ("post", "/api/v1/webhooks"),
        ("get", "/api/v1/webhooks/event-types"),
        ("delete", "/api/v1/webhooks/{webhook_id}"),
        ("get", "/api/v1/webhooks/{webhook_id}"),
        ("patch", "/api/v1/webhooks/{webhook_id}"),
        ("get", "/api/v1/webhooks/{webhook_id}/deliveries"),
        ("post", "/api/v1/webhooks/{webhook_id}/ping"),
        ("post", "/api/v1/webhooks/{webhook_id}/rotate-secret"),
    }
)


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return dict(app.openapi())


@pytest.fixture(scope="module")
def publico(schema: dict[str, Any]) -> dict[str, Any]:
    return filtrar_publico(schema)


def test_el_contrato_publico_es_el_pinchado() -> None:
    """Cambiar la superficie pública tiene que verse en el diff de este fichero."""
    vigente = claves_publicas()

    sobran = sorted(vigente - _CONTRATO_PINCHADO)
    assert not sobran, (
        "Operación(es) nuevas en la superficie pública sin pinchar aquí. Si "
        f"la decisión es publicarlas, añadilas a `_CONTRATO_PINCHADO`: {sobran}"
    )
    faltan = sorted(_CONTRATO_PINCHADO - vigente)
    assert not faltan, (
        "Operación(es) RETIRADAS del contrato público. Eso rompe a quien las "
        "use: no se arregla borrando la línea de este test, se arregla con un "
        f"RFC con fecha de retirada (docs/rfc/). Retiradas: {faltan}"
    )


def test_cada_operacion_es_unica_y_declara_su_motivo() -> None:
    assert len(claves_publicas()) == len(CONTRATO_PUBLICO)
    sin_motivo = [f"{op.metodo} {op.ruta}" for op in CONTRATO_PUBLICO if len(op.porque) < 15]
    assert not sin_motivo, sin_motivo


def test_la_marca_llega_a_todas_las_declaradas_y_solo_a_ellas(schema: dict[str, Any]) -> None:
    """Si falta alguna, el spec público publica una ruta que la app ya no expone."""
    assert marcar_publicas(schema) == len(CONTRATO_PUBLICO)

    con_marca = {
        (metodo.lower(), ruta)
        for ruta, operaciones in schema["paths"].items()
        for metodo, operacion in operaciones.items()
        if isinstance(operacion, dict) and operacion.get(EXTENSION) is True
    }
    assert con_marca == claves_publicas()


def test_el_spec_publico_es_usable(schema: dict[str, Any], publico: dict[str, Any]) -> None:
    """Con un ``$ref`` colgando, ningún generador de clientes acepta el fichero."""
    esquemas = publico["components"]["schemas"]
    colgando = sorted((referencias(publico["paths"]) | referencias(esquemas)) - set(esquemas))
    assert not colgando, f"la poda de `components` tiene que ser transitiva: {colgando}"

    assert publico["components"].get("securitySchemes"), "no dice cómo autenticarse"

    # Si el filtrado no reduce, es que no está filtrando.
    assert len(publico["paths"]) < len(schema["paths"]) / 2
    assert len(esquemas) < len(schema["components"]["schemas"])


def test_el_spec_publico_no_contiene_superficie_interna(publico: dict[str, Any]) -> None:
    colados = [ruta for ruta in publico["paths"] if ruta.startswith(_PROHIBIDOS)]
    assert not colados, f"publicarlas las convierte en una promesa: {colados}"
