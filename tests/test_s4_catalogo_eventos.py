"""Catálogo de eventos de dominio: vocabulario cerrado y suscripciones.

El catálogo existe para que un evento con el nombre mal escrito no se pierda en
silencio en una tabla append-only.
"""

from __future__ import annotations

from typing import get_args

import pytest

from shared.events import (
    FAMILIAS,
    FORMATOS,
    TIPOS,
    Canal,
    PayloadIncompleto,
    TipoDeEventoDesconocido,
    especificacion,
    suscripcion_cubre,
    suscripciones_validas,
    validar_payload,
    validar_tipo,
)


@pytest.mark.parametrize("tipo", ["pursuit.inventado", "factura.emitida"])
def test_catalogo_rechaza_un_tipo_fuera_de_el(tipo):
    with pytest.raises(TipoDeEventoDesconocido):
        validar_tipo(tipo)


@pytest.mark.parametrize("tipo", sorted(TIPOS))
def test_cada_tipo_del_catalogo_es_coherente(tipo):
    assert validar_tipo(tipo) == tipo
    spec = especificacion(tipo)
    assert spec.canales
    assert set(spec.canales) <= set(get_args(Canal))
    if "in_app" in spec.canales:
        assert spec.tipo_notificacion, "sin él la alerta no tendría clave de deduplicación"
    if spec.preferencia_email:
        assert "digest" in spec.canales, "sin destinatario humano no hay preferencia de correo"
    if tipo.startswith("pursuit."):
        assert "cache" not in spec.canales, (
            "la señal de caché es global y esto, de una organización"
        )
    # `watchlist_match` es anterior al catálogo y no tiene familia.
    if tipo != "watchlist_match":
        assert tipo.split(".", 1)[0] in FAMILIAS, "sin familia no se puede suscribir con `x.*`"


def test_el_payload_incompleto_falla_en_el_productor():
    """El contrato mínimo del payload se comprueba al escribir, no al entregar."""
    completo = {"pursuit_id": 1, "licitacion_id": "LIC-1", "organization_id": 7}
    validar_payload("pursuit.created", completo)
    with pytest.raises(PayloadIncompleto):
        validar_payload("pursuit.created", {"pursuit_id": 1})


def test_canales_de_los_eventos_de_vigilancia():
    assert especificacion("watchlist_match").canales == ("digest", "webhook")
    regla = especificacion("watchlist_rule.matched")
    assert regla.canales == ("in_app", "digest", "webhook")
    assert regla.tipo_notificacion == "rule_match"


def test_suscripciones_validas_incluye_comodines_y_tipos():
    validas = set(suscripciones_validas())
    assert {"*", "pursuit.*", "licitacion.*", "watchlist_match"} <= validas
    assert validas >= TIPOS


@pytest.mark.parametrize(
    ("suscripciones", "tipo", "esperado"),
    [
        ({"*"}, "pursuit.created", True),
        ({"pursuit.*"}, "pursuit.created", True),
        ({"pursuit.*"}, "licitacion.cambiada", False),
        ({"pursuit.created"}, "pursuit.created", True),
        ({"pursuit.created"}, "pursuit.assigned", False),
        (set(), "pursuit.created", False),
        ({"watchlist_match"}, "watchlist_match", True),
        ({"watchlist_rule.*"}, "watchlist_match", False),
    ],
)
def test_suscripcion_cubre(suscripciones, tipo, esperado):
    assert suscripcion_cubre(suscripciones, tipo) is esperado


def test_formatos_y_hechos_que_el_producto_se_comprometio_a_publicar():
    assert set(FORMATOS) == {"json", "slack_blocks", "teams_adaptive_card"}
    assert {
        "pursuit.created",
        "pursuit.state_changed",
        "pursuit.decided",
        "pursuit.assigned",
        "pursuit.commented",
        "watchlist_rule.matched",
        "adjudicacion.detectada",
        "renovacion.en_ventana",
        "ficha.extraida",
        "licitacion.cambiada",
    } <= TIPOS
