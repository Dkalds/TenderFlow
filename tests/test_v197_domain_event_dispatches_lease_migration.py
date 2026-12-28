"""v197: el reclamo de un canal caduca y solo lo cierra quien lo tiene.

Cada llamada a ``claim_channel`` en un ``Context`` vacío hace de otro proceso:
el token del lease se recuerda por contexto.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import Context
from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.events import (
    append_domain_event,
    claim_channel,
    complete_channel,
    mark_dispatched,
    pending_events,
    reabrir_reclamos_caducados,
    release_channel,
)


@pytest.fixture()
def evento(tmp_db: object) -> int:
    payload = {"pursuit_id": 10, "licitacion_id": "LIC-V197", "organization_id": 1}
    return append_domain_event("pursuit.created", 10, "pursuit", payload, organization_id=1)


def _caducar() -> None:
    vencido = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    with connect() as c:
        c.execute("UPDATE domain_event_dispatches SET lease_until = %s", (vencido,))


def _reclamo() -> tuple[bool, bool]:
    """``(completado, con lease)`` del único reclamo."""
    with connect() as c:
        [(completado, token)] = c.execute(
            "SELECT completed_at, lease_token FROM domain_event_dispatches"
        ).fetchall()
    return completado is not None, token is not None


def test_lease_caducado_se_retoma_y_completado_no_se_duplica(evento: int) -> None:
    assert claim_channel(evento, "webhook", lease_seconds=60) is True
    with connect() as c:
        desde, hasta = c.execute(
            "SELECT created_at, lease_until FROM domain_event_dispatches"
        ).fetchone()
    assert datetime.fromisoformat(hasta) - datetime.fromisoformat(desde) == timedelta(seconds=60)
    # Mientras el lease está vivo otro worker no puede robarlo.
    assert claim_channel(evento, "webhook", lease_seconds=60) is False

    # Muere el proceso: el lease vence y otra pasada ya había marcado el evento.
    mark_dispatched(evento)
    _caducar()
    assert reabrir_reclamos_caducados() == 1
    assert claim_channel(evento, "webhook", lease_seconds=60) is True

    complete_channel(evento, "webhook")
    assert _reclamo() == (True, False)
    _caducar()
    assert claim_channel(evento, "webhook", lease_seconds=60) is False


@pytest.mark.parametrize("cerrar", [complete_channel, release_channel])
def test_un_worker_lento_no_toca_el_reclamo_que_retomo_otro(
    evento: int, cerrar: Callable[[int, str], None]
) -> None:
    assert claim_channel(evento, "webhook")
    _caducar()
    assert Context().run(claim_channel, evento, "webhook")
    mark_dispatched(evento)

    cerrar(evento, "webhook")

    assert _reclamo() == (False, True)
    assert pending_events() == []


def test_sin_token_en_el_contexto_se_puede_completar_a_mano(evento: int) -> None:
    assert Context().run(claim_channel, evento, "webhook")
    complete_channel(evento, "webhook")
    assert _reclamo() == (True, False)


def test_liberar_un_canal_reabre_el_evento_ya_marcado(evento: int) -> None:
    assert claim_channel(evento, "digest")
    mark_dispatched(evento)
    release_channel(evento, "digest")
    assert [e["id"] for e in pending_events()] == [evento]


def test_el_evento_no_se_cierra_hasta_completar_todos_sus_canales(evento: int) -> None:
    canales = ("in_app", "webhook")
    assert claim_channel(evento, "in_app") and claim_channel(evento, "webhook")
    complete_channel(evento, "in_app")
    assert mark_dispatched(evento, expected_channels=canales) is False
    complete_channel(evento, "webhook")
    assert mark_dispatched(evento, expected_channels=canales) is True
    # Ya sellado: otra pasada no lo sella otra vez.
    assert mark_dispatched(evento, expected_channels=canales) is False
