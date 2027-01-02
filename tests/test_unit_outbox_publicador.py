"""El publicador del outbox (ADR-027 §C) sobre un doble en memoria de sus dos tablas.

Lo mismo contra Postgres está en ``test_s4_outbox.py``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

import pytest

from scheduler.jobs import event_dispatch

_EVENTO_ASIGNACION: dict[str, Any] = {
    "id": 41,
    "event_type": "pursuit.assigned",
    "organization_id": 7,
    "created_at": "2026-10-25T10:00:00+00:00",
    "payload": {
        "pursuit_id": 5,
        "licitacion_id": "LIC-1",
        "responsible_user_id": 3,
        "actor_user_id": 9,
    },
}
_UNA_VEZ_CADA_CANAL = Counter({"in_app": 1, "digest": 1, "webhook": 1})


class _Outbox:
    """Doble en memoria de ``domain_events`` + ``domain_event_dispatches``."""

    def __init__(self, eventos: list[dict[str, Any]]) -> None:
        self.eventos = {int(e["id"]): dict(e) for e in eventos}
        self.despachados: set[int] = set()
        self.reclamos: set[tuple[int, str]] = set()
        self.completados: set[tuple[int, str]] = set()

    def pending_events(self, limit: int, *, salvo: Collection[int] = ()) -> list[dict[str, Any]]:
        return [
            dict(self.eventos[i])
            for i in sorted(self.eventos)
            if i not in salvo and i not in self.despachados
        ][:limit]

    def claim_channel(self, event_id: int, canal: str) -> bool:
        if (event_id, canal) in self.reclamos | self.completados:
            return False
        self.reclamos.add((event_id, canal))
        return True

    def complete_channel(self, event_id: int, canal: str) -> None:
        self.reclamos.discard((event_id, canal))
        self.completados.add((event_id, canal))

    def release_channel(self, event_id: int, canal: str) -> None:
        if (event_id, canal) in self.reclamos:
            self.reclamos.discard((event_id, canal))
            self.despachados.discard(event_id)

    def mark_dispatched(
        self, event_id: int, *, expected_channels: Collection[str] | None = None
    ) -> bool:
        if event_id in self.despachados:
            return False
        if any((event_id, canal) not in self.completados for canal in expected_channels or ()):
            return False
        self.despachados.add(event_id)
        return True


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> _Outbox:
    doble = _Outbox([_EVENTO_ASIGNACION])
    for nombre in (
        "pending_events",
        "claim_channel",
        "complete_channel",
        "release_channel",
        "mark_dispatched",
    ):
        monkeypatch.setattr(event_dispatch, nombre, getattr(doble, nombre))
    monkeypatch.setattr(event_dispatch, "caducar_viejos", lambda _horas=None: 0)
    monkeypatch.setattr(event_dispatch, "sellar_sin_canal", lambda _tipos: 0)
    return doble


def _grabar_entregas(
    monkeypatch: pytest.MonkeyPatch, *, fallan: dict[str, int] | None = None
) -> Counter[str]:
    """Sustituye los canales por un contador; ``fallan`` dice cuántas veces lanza cada uno."""
    entregas: Counter[str] = Counter()
    pendientes_de_fallo = Counter(fallan or {})

    def _despachar(canal: str, evento: dict[str, Any], spec: Any, resultado: Any) -> None:
        if pendientes_de_fallo[canal] > 0:
            pendientes_de_fallo[canal] -= 1
            raise RuntimeError(f"{canal} caído")
        entregas[canal] += 1

    monkeypatch.setattr(event_dispatch, "_despachar_canal", _despachar)
    return entregas


def test_cada_consumidor_recibe_el_evento_exactamente_una_vez(
    outbox: _Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    entregas = _grabar_entregas(monkeypatch)

    primera = event_dispatch.dispatch_pending()
    for _ in range(3):
        event_dispatch.dispatch_pending()

    assert primera.procesados == 1
    assert entregas == _UNA_VEZ_CADA_CANAL
    assert 41 in outbox.despachados


@pytest.mark.parametrize(("canal", "fallos"), [("webhook", 1), ("digest", 3)])
def test_un_canal_que_falla_se_reintenta_solo_el(
    outbox: _Outbox, monkeypatch: pytest.MonkeyPatch, canal: str, fallos: int
) -> None:
    entregas = _grabar_entregas(monkeypatch, fallan={canal: fallos})

    for _ in range(fallos):
        pasada = event_dispatch.dispatch_pending()
        assert (pasada.fallidos, pasada.procesados) == (1, 0)
    assert 41 not in outbox.despachados, "con un canal pendiente el evento sigue en la cola"
    assert entregas == _UNA_VEZ_CADA_CANAL - Counter({canal: 1})

    assert event_dispatch.dispatch_pending().procesados == 1
    event_dispatch.dispatch_pending()
    assert entregas == _UNA_VEZ_CADA_CANAL


def test_dos_pasadas_a_la_vez_no_pierden_el_canal_que_falla(
    outbox: _Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La pasada B (worker a demanda) encuentra todos los canales reclamados por
    la A (cierre), que sigue entregando: NO puede dar el evento por despachado
    mientras haya canales en vuelo. Si a la A le falla después el webhook y
    completa el resto, la pasada siguiente entrega solo el webhook y sella."""
    for canal in ("in_app", "digest", "webhook"):
        assert outbox.claim_channel(41, canal)  # la pasada A, en vuelo

    entregas = _grabar_entregas(monkeypatch)
    assert event_dispatch.dispatch_pending().procesados == 0  # la pasada B
    assert entregas == Counter()
    assert 41 not in outbox.despachados

    outbox.complete_channel(41, "in_app")
    outbox.complete_channel(41, "digest")
    outbox.release_channel(41, "webhook")  # a la pasada A le falló el webhook

    assert event_dispatch.dispatch_pending().procesados == 1
    assert entregas == Counter({"webhook": 1})
    assert 41 in outbox.despachados


def test_un_evento_fuera_del_catalogo_sale_de_la_cola_sin_canales(
    outbox: _Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El que se escribe cuando la pasada ya ha sellado los demás."""
    outbox.eventos[42] = {"id": 42, "event_type": "cache.invalidated", "payload": {}}
    entregas = _grabar_entregas(monkeypatch)

    assert event_dispatch.dispatch_pending().ignorados == 1
    assert 42 in outbox.despachados
    assert entregas == _UNA_VEZ_CADA_CANAL


def test_el_worker_a_demanda_solo_reparte(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los productores del cierre (vencimientos, documentos nuevos) tienen su
    cadencia y su cursor en el paso ``event_dispatch``: la cola no los corre."""
    from scheduler import worker
    from services.jobs import TIPO_DESPACHO_EVENTOS, TIPOS_A_DEMANDA, Job

    llamadas: list[str] = []

    def _dispatch() -> event_dispatch.ResultadoDespacho:
        llamadas.append("dispatch")
        return event_dispatch.ResultadoDespacho(procesados=2, in_app=1, webhooks=1)

    monkeypatch.setattr(event_dispatch, "dispatch_pending", _dispatch)
    monkeypatch.setattr(
        event_dispatch, "run", lambda: pytest.fail("el worker no corre los productores")
    )
    ahora = datetime(2026, 10, 25, tzinfo=UTC)
    job = Job(
        id=1,
        tipo=TIPO_DESPACHO_EVENTOS,
        payload={"motivo": "pursuit.assigned"},
        organization_id=None,
        estado="running",
        intentos=1,
        run_after=ahora,
        locked_by="test",
        locked_at=ahora,
        resultado=None,
        error_detail=None,
        created_at=ahora,
        updated_at=ahora,
    )

    resultado = worker.ejecutar_despacho_eventos(job)

    assert llamadas == ["dispatch"]
    assert resultado["procesados"] == 2 and resultado["motivo"] == "pursuit.assigned"
    assert TIPOS_A_DEMANDA[TIPO_DESPACHO_EVENTOS].clave_dedupe is None
