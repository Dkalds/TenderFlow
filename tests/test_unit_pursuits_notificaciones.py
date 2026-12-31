"""Aviso de asignación y adjudicación detectada, con los repositorios sustituidos.

Que el aviso llegue a ``user_notifications`` lo prueba ``test_outbox_asignacion_integracion.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.pursuits as mod
from services.jobs import solicitar_despacho_de_eventos
from shared.events import ACTOR_ANONIMO_ASIGNACION, payload_asignacion, validar_payload

_ASIGNACION = {
    "pursuit_id": 5,
    "licitacion_id": "LIC-1",
    "organization_id": 7,
    "responsible_user_id": 3,
    "actor_user_id": 9,
}


def _fila(**extra: Any) -> dict[str, Any]:
    return {
        "id": 5,
        "organization_id": 7,
        "licitacion_id": "LIC-1",
        "tender_title": "Servicio TI",
        "responsible_user_id": 3,
        "status": "qualifying",
        **extra,
    }


@pytest.mark.parametrize(
    ("responsable", "actor", "avisos"),
    [(3, 3, []), (None, 3, []), (3, 9, ["pursuit.assigned"])],
    ids=["a_uno_mismo", "a_nadie", "a_otra_persona"],
)
def test_solo_asignar_a_otra_persona_avisa(responsable, actor, avisos) -> None:
    with patch.object(mod, "solicitar_despacho_de_eventos") as solicitar:
        mod._adelantar_aviso_de_asignacion(
            _fila(responsible_user_id=responsable), actor_user_id=actor
        )
    assert [llamada.args for llamada in solicitar.call_args_list] == [(a,) for a in avisos]


def test_el_aviso_dice_quien_asigno() -> None:
    payload = payload_asignacion(**_ASIGNACION, titulo="Servicio TI", actor_nombre="Luis")

    validar_payload("pursuit.assigned", payload)
    assert payload["aviso_titulo"] == "Te han asignado"
    assert payload["titulo"] == "Servicio TI"
    assert payload["detalle"].startswith("Luis te asignó esta oportunidad.")


def test_el_aviso_no_guarda_el_email_del_actor() -> None:
    """El evento vive para siempre en una tabla append-only: el actor viaja por
    nombre visible, nunca por correo."""
    payload = payload_asignacion(**_ASIGNACION, titulo=None, actor_nombre="  ")

    assert payload["detalle"].startswith(ACTOR_ANONIMO_ASIGNACION)
    assert payload["titulo"] == "LIC-1"
    assert "@" not in str(payload)


def test_una_cola_caida_no_se_propaga() -> None:
    """El evento sale en el siguiente cierre."""
    with patch("services.jobs.enqueue", side_effect=RuntimeError("cola caída")):
        assert solicitar_despacho_de_eventos("pursuit.assigned") is None


def test_sin_adjudicacion_publicada_no_hay_propuesta_de_cierre() -> None:
    with patch.object(mod._adj_repo, "list_for_licitacion", return_value=[]):
        assert mod._adjudicacion_detectada(_fila()) is None


@pytest.mark.parametrize(
    ("status", "anticipada"),
    # Con la oferta presentada manda su resultado; cerrada, ya no se espera nada.
    [("identified", True), ("submitted", False), ("won", False)],
)
def test_solo_es_renovacion_anticipada_mientras_no_haya_oferta(
    status: str, anticipada: bool
) -> None:
    with (
        patch.object(mod._adj_repo, "list_for_licitacion", return_value=[{"nombre": "Indra"}]),
        patch.object(mod._lic_repo, "get_by_id", return_value={"estado": "ADJ"}),
        patch.object(mod._repo, "es_anticipada", return_value=True),
    ):
        detectada = mod._adjudicacion_detectada(_fila(status=status))

    assert detectada is not None
    assert detectada.renovacion_anticipada is anticipada


def test_la_propuesta_agrega_importes_y_ofertas_y_declara_si_queda_cierre() -> None:
    filas = [
        {
            "nombre": "Consultora Uno",
            "nif": "B1",
            "importe_adjudicado": 100000.0,
            "fecha_adjudicacion": "2026-08-20T00:00:00",
            "n_ofertas_recibidas": 3,
            "lote_id": 1,
        },
        {
            "nombre": None,
            "nif": None,
            "importe_adjudicado": 20000.0,
            "fecha_adjudicacion": None,
            "n_ofertas_recibidas": None,
            "lote_id": 2,
        },
    ]
    with (
        patch.object(mod._adj_repo, "list_for_licitacion", return_value=filas),
        patch.object(mod._lic_repo, "get_by_id", return_value={"estado": "ADJ"}),
    ):
        detectada = mod._adjudicacion_detectada(_fila(status="submitted"))
        cerrada = mod._adjudicacion_detectada(_fila(status="won"))

    assert detectada is not None
    assert detectada.estado_licitacion == "ADJ"
    assert detectada.importe_total == 120000.0
    assert detectada.n_ofertas == 3
    assert detectada.adjudicatarios[0].fecha_adjudicacion == "2026-08-20"
    assert detectada.adjudicatarios[1].nombre == "Adjudicatario sin nombre publicado"
    assert detectada.cierre_pendiente is True
    assert cerrada is not None and cerrada.cierre_pendiente is False
