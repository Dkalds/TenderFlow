"""Outbox de ``domain_events`` y despachador idempotente (S4.1).

Integración: exige Postgres (``tmp_db``). Lo que se prueba aquí es lo único que
un backbone de eventos tiene que garantizar: que el evento se escribe una vez,
que se reparte una vez por canal, y que interrumpir el reparto a mitad no
duplica lo ya entregado.
"""

from __future__ import annotations

from functools import partial

import pytest

from db.events import (
    append_domain_event,
    append_event,
    claim_channel,
    count_pending_events,
    mark_dispatched,
    pending_events,
    release_channel,
)
from shared.events import PayloadIncompleto, TipoDeEventoDesconocido

_PAYLOAD_CREADA = {"pursuit_id": 1, "licitacion_id": "LIC-S4-1", "organization_id": 7}


def _crear_evento(**kwargs):
    return append_domain_event(
        "pursuit.created", 1, "pursuit", dict(_PAYLOAD_CREADA), organization_id=7, **kwargs
    )


def test_append_domain_event_persiste_organizacion_y_queda_pendiente(tmp_db):
    event_id = _crear_evento()
    assert event_id > 0

    pendientes = pending_events()
    assert [e["id"] for e in pendientes] == [event_id]
    assert pendientes[0]["organization_id"] == 7
    assert pendientes[0]["payload"]["licitacion_id"] == "LIC-S4-1"
    assert count_pending_events() == 1


def test_append_domain_event_rechaza_un_tipo_fuera_del_catalogo(tmp_db):
    """La validación ocurre ANTES de tocar la base: la tabla no puede acabar
    con un tipo que nadie sabe repartir."""
    with pytest.raises(TipoDeEventoDesconocido):
        append_domain_event("pursuit.inventado", 1, "pursuit", {})
    assert count_pending_events() == 0


def test_append_domain_event_rechaza_un_payload_incompleto(tmp_db):
    with pytest.raises(PayloadIncompleto):
        append_domain_event("pursuit.created", 1, "pursuit", {"pursuit_id": 1})
    assert count_pending_events() == 0


def test_append_event_legacy_no_valida_y_no_ensucia_la_cola_del_despachador(tmp_db):
    """``cache.invalidated`` y compañía se escriben con la puerta histórica y el
    despachador las saca de la cola por no tener canal (ver el test del job)."""
    event_id = append_event("cache.invalidated", "global", "cache", {})
    assert event_id > 0
    assert count_pending_events() == 1


def test_el_evento_se_escribe_en_la_transaccion_de_quien_muta(tmp_db):
    """Outbox de verdad: si la mutación se revierte, su evento se va con ella.

    Sin esto, un aviso podría entregarse por algo que la transacción deshizo —
    exactamente lo que hace irreproducible un sistema de notificaciones.
    """
    from db.database import connect

    with pytest.raises(RuntimeError):
        with connect() as c:
            append_domain_event(
                "pursuit.created",
                2,
                "pursuit",
                {"pursuit_id": 2, "licitacion_id": "LIC-ROLLBACK", "organization_id": 7},
                organization_id=7,
                conn=c,
            )
            raise RuntimeError("la mutación falla después de escribir el evento")

    assert count_pending_events() == 0


def test_claim_channel_es_idempotente_por_evento_y_canal(tmp_db):
    event_id = _crear_evento()
    assert claim_channel(event_id, "webhook") is True
    assert claim_channel(event_id, "webhook") is False
    # Otro canal del mismo evento es otra reserva.
    assert claim_channel(event_id, "cache") is True


def test_release_channel_devuelve_el_canal_a_la_cola(tmp_db):
    """Un canal que falló tiene que poder reintentarse: la idempotencia no se
    paga con mensajes perdidos."""
    event_id = _crear_evento()
    assert claim_channel(event_id, "webhook") is True
    release_channel(event_id, "webhook")
    assert claim_channel(event_id, "webhook") is True


def test_mark_dispatched_saca_el_evento_de_la_cola(tmp_db):
    event_id = _crear_evento()
    mark_dispatched(event_id)
    assert pending_events() == []
    assert count_pending_events() == 0


def test_una_interrupcion_a_mitad_no_duplica_entregas(tmp_db, monkeypatch):
    """El test que pide el criterio de aceptación de S4.1.

    Se hace fallar el canal ``cache`` la primera vez. El evento queda sin
    marcar y la pasada siguiente lo vuelve a coger entero: el canal ``webhook``
    NO se vuelve a entregar (su reserva sigue en pie) y el que falló sí.
    """
    from scheduler.jobs import event_dispatch

    entregas: list[str] = []

    def _webhook(evento, spec):
        entregas.append("webhook")
        return 1

    fallos = {"n": 0}

    def _cache():
        if fallos["n"] == 0:
            fallos["n"] += 1
            raise RuntimeError("proceso interrumpido a mitad del abanico")
        entregas.append("cache")

    monkeypatch.setattr(event_dispatch, "_canal_webhook", _webhook)
    monkeypatch.setattr(event_dispatch, "_canal_cache", _cache)

    # `ficha.extraida` sale por `webhook` y `cache`; `pursuit.*` ya no lleva
    # `cache` (una invalidación global por cada oportunidad privada).
    append_domain_event("ficha.extraida", "LIC-1", "licitacion", {"id_externo": "LIC-1"})

    primera = event_dispatch.dispatch_pending()
    assert primera.fallidos == 1
    assert primera.procesados == 0
    assert entregas == ["webhook"]
    assert count_pending_events() == 1, "un evento con un canal fallido sigue pendiente"

    segunda = event_dispatch.dispatch_pending()
    assert segunda.procesados == 1
    assert entregas == ["webhook", "cache"], "el canal ya entregado no se repite"
    assert count_pending_events() == 0

    # Y una tercera pasada no encuentra nada.
    assert event_dispatch.dispatch_pending().procesados == 0
    assert entregas == ["webhook", "cache"]


def test_un_webhook_que_lanza_no_repite_ni_bloquea_a_los_demas(tmp_db, monkeypatch):
    """``entregar_firmado`` no lanza por un fallo HTTP, pero sí si no puede dejar su fila."""
    from db.repositories.webhooks import WebhookRepository
    from scheduler.jobs import event_dispatch

    ids = [
        WebhookRepository().create(
            name=f"w{i}", url=f"https://hooks.example.test/{i}", event_types=["*"]
        )[0]
        for i in range(3)
    ]
    llamadas: list[int] = []

    def _entregar(*, webhook_id: int, **_kw: object) -> bool:
        llamadas.append(webhook_id)
        if webhook_id == ids[1] and llamadas.count(webhook_id) == 1:
            raise RuntimeError("la fila de la entrega no se pudo escribir")
        # 500 del receptor: su reintento es de `webhook_reintentos`, no de aquí.
        return webhook_id != ids[0]

    monkeypatch.setattr("db.webhooks.entregar_firmado", _entregar)
    append_domain_event("ficha.extraida", "LIC-W", "licitacion", {"id_externo": "LIC-W"})

    assert event_dispatch.dispatch_pending().fallidos == 1
    assert sorted(llamadas) == ids
    llamadas_primera = len(llamadas)
    assert event_dispatch.dispatch_pending().procesados == 1
    assert llamadas[llamadas_primera:] == [ids[1]]


def _encolar_fichas(cuantas: int) -> None:
    for i in range(cuantas):
        append_domain_event("ficha.extraida", f"LIC-{i}", "licitacion", {"id_externo": f"LIC-{i}"})


def test_run_vacia_la_cola_aunque_el_primer_lote_falle_entero(tmp_db, monkeypatch):
    """Un lote por pasada dejaba el resto 4 h en cola, y a las 48 h caducaba.

    Los que fallan no se reintentan en la misma pasada: ni bucle infinito ni un
    primer lote atascado que tape a los de detrás.
    """
    from scheduler.jobs import event_dispatch

    vistos: list[str] = []

    def _webhook(evento, spec):
        vistos.append(evento["aggregate_id"])
        if int(evento["aggregate_id"].removeprefix("LIC-")) < 3:
            raise RuntimeError("canal caído")
        return 1

    monkeypatch.setattr(
        event_dispatch, "dispatch_pending", partial(event_dispatch.dispatch_pending, 3)
    )
    monkeypatch.setattr(event_dispatch, "_canal_webhook", _webhook)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", lambda: None)
    _encolar_fichas(8)

    assert event_dispatch.run() == 5
    assert vistos == [f"LIC-{i}" for i in range(8)]
    assert count_pending_events() == 3


def test_run_para_al_agotar_el_presupuesto(tmp_db, monkeypatch):
    """El step del cierre lo comparten otros pasos: lo que no entre, a la pasada siguiente."""
    from scheduler.jobs import event_dispatch

    monkeypatch.setattr(
        event_dispatch, "dispatch_pending", partial(event_dispatch.dispatch_pending, 3)
    )
    monkeypatch.setattr(event_dispatch, "PRESUPUESTO_PASADA_S", 0)
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _ev, _sp: 1)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", lambda: None)
    _encolar_fichas(8)

    assert event_dispatch.run() == 3
    assert count_pending_events() == 5


def test_el_despachador_saca_de_la_cola_los_eventos_sin_canal(tmp_db):
    """``cache.invalidated`` y la señal de tecnología no tienen canal.

    Sin esta rama, ``domain_events_pending`` crecería para siempre por filas
    que nadie va a repartir jamás — y la alerta de la cola sería ruido.
    """
    from scheduler.jobs import event_dispatch

    append_event("cache.invalidated", "global", "cache", {})
    resultado = event_dispatch.dispatch_pending()
    assert resultado.ignorados == 1
    assert resultado.procesados == 0
    assert count_pending_events() == 0


# ── Ciclo de vida de una oportunidad: `pursuit.created/state_changed/decided` ──


def _oportunidad(tmp_db, *, idempotency_key=None):
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.pursuits import PursuitRepository
    from db.users import create_user

    db_mod, _ = tmp_db
    owner = create_user(email="ciclo@example.test", password_hash="h", display_name="ciclo")
    organization_id = int(OrganizationRepository().create_organization("Ciclo", owner)["id"])
    with db_mod.connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            ("LIC-CICLO-1", "Servicio SAP", "2026-07-30T10:00:00+00:00"),
        )
    repo = PursuitRepository()
    kwargs = {
        "organization_id": organization_id,
        "licitacion_id": "LIC-CICLO-1",
        "responsible_user_id": owner,
        "actor_user_id": owner,
        "idempotency_key": idempotency_key,
    }
    pursuit, _ = repo.create(**kwargs)
    return repo, pursuit, owner, kwargs


def _eventos(pursuit_id, tipo):
    from db.events import get_events

    return get_events("pursuit", pursuit_id, event_type=tipo)


def test_crear_una_oportunidad_publica_created_una_vez(tmp_db):
    repo, pursuit, _owner, kwargs = _oportunidad(tmp_db, idempotency_key="crear-1")
    repo.create(**kwargs)  # reintento idempotente: no inserta, no publica

    (evento,) = _eventos(pursuit["id"], "pursuit.created")
    assert evento["payload"]["licitacion_id"] == "LIC-CICLO-1"
    assert evento["payload"]["titulo"] == "Servicio SAP"
    assert "@" not in str(evento["payload"])


def test_cambiar_estado_y_decidir_publica_en_la_transaccion_y_el_reintento_no(tmp_db):
    repo, pursuit, owner, _ = _oportunidad(tmp_db)
    cambio = {
        "organization_id": pursuit["organization_id"],
        "pursuit_id": pursuit["id"],
        "actor_user_id": owner,
        "changes": {"status": "go_no_go", "decision": "go", "decision_reason": "encaja"},
        "expected_version": pursuit["version"],
        "event_payload": {},
        "idempotency_key": "cambio-1",
    }
    repo.update(**cambio)
    repo.update(**cambio)  # misma clave: retorna antes de escribir nada

    (estado,) = _eventos(pursuit["id"], "pursuit.state_changed")
    assert (estado["payload"]["estado_anterior"], estado["payload"]["estado_nuevo"]) == (
        "identified",
        "go_no_go",
    )
    (decision,) = _eventos(pursuit["id"], "pursuit.decided")
    assert decision["payload"]["decision"] == "go"
    assert "encaja" not in str(decision["payload"])


def test_un_cambio_sin_estado_ni_decision_no_publica(tmp_db):
    repo, pursuit, owner, _ = _oportunidad(tmp_db)
    repo.update(
        organization_id=pursuit["organization_id"],
        pursuit_id=pursuit["id"],
        actor_user_id=owner,
        changes={"next_action": "Llamar al órgano"},
        expected_version=pursuit["version"],
        event_payload={},
    )
    assert _eventos(pursuit["id"], "pursuit.state_changed") == []
    assert _eventos(pursuit["id"], "pursuit.decided") == []
