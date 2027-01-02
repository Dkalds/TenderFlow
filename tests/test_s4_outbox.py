"""Outbox de ``domain_events`` y despachador idempotente, contra Postgres.

Lo que garantiza: el evento se escribe una vez, se reparte una vez por canal, e
interrumpir el reparto a mitad no duplica lo ya entregado.
"""

from __future__ import annotations

from datetime import timedelta
from functools import partial
from typing import Any

import pytest

from db.database import connect, now_utc
from db.events import (
    append_domain_event,
    append_event,
    claim_channel,
    count_pending_events,
    get_events,
    mark_dispatched,
    pending_events,
    release_channel,
)
from db.repositories.pursuits import PursuitRepository
from db.repositories.webhooks import WebhookRepository
from scheduler.jobs import event_dispatch
from shared.dates import hoy_peninsular
from shared.events import PayloadIncompleto, TipoDeEventoDesconocido
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion

_PAYLOAD_CREADA = {"pursuit_id": 1, "licitacion_id": "LIC-S4-1", "organization_id": 7}


def _crear_evento(**kwargs: Any) -> int:
    return append_domain_event(
        "pursuit.created", 1, "pursuit", dict(_PAYLOAD_CREADA), organization_id=7, **kwargs
    )


def _encolar_fichas(cuantas: int) -> None:
    """`ficha.extraida` sale por `webhook` y `cache`."""
    for i in range(cuantas):
        append_domain_event("ficha.extraida", f"LIC-{i}", "licitacion", {"id_externo": f"LIC-{i}"})


def test_append_domain_event_persiste_organizacion_y_queda_pendiente(tmp_db):
    event_id = _crear_evento()

    (pendiente,) = pending_events()
    assert (pendiente["id"], pendiente["organization_id"]) == (event_id, 7)
    assert pendiente["payload"]["licitacion_id"] == "LIC-S4-1"
    assert count_pending_events() == 1

    mark_dispatched(event_id)
    assert pending_events() == []
    assert count_pending_events() == 0


@pytest.mark.parametrize(
    ("tipo", "error"),
    [("pursuit.inventado", TipoDeEventoDesconocido), ("pursuit.created", PayloadIncompleto)],
)
def test_append_domain_event_valida_antes_de_escribir(tmp_db, tipo, error):
    """La tabla no puede acabar con un evento que nadie sabe repartir."""
    with pytest.raises(error):
        append_domain_event(tipo, 1, "pursuit", {"pursuit_id": 1})
    assert count_pending_events() == 0


def test_el_evento_se_escribe_en_la_transaccion_de_quien_muta(tmp_db):
    """Si la mutación se revierte, su evento se va con ella: si no, se avisaría de
    algo que la transacción deshizo."""
    with pytest.raises(RuntimeError), connect() as c:
        _crear_evento(conn=c)
        raise RuntimeError("la mutación falla después de escribir el evento")

    assert count_pending_events() == 0


def test_claim_channel_es_idempotente_por_evento_y_canal(tmp_db):
    event_id = _crear_evento()
    assert claim_channel(event_id, "webhook") is True
    assert claim_channel(event_id, "webhook") is False
    # Otro canal del mismo evento es otra reserva.
    assert claim_channel(event_id, "cache") is True

    # Un canal que falló tiene que poder reintentarse.
    release_channel(event_id, "webhook")
    assert claim_channel(event_id, "webhook") is True


def test_una_interrupcion_a_mitad_no_duplica_entregas(tmp_db, monkeypatch):
    """Falla ``cache`` la primera vez: la pasada siguiente repite ese canal y no
    ``webhook``, cuya reserva sigue en pie."""
    entregas: list[str] = []
    fallos = [RuntimeError("proceso interrumpido a mitad del abanico")]

    def _webhook(_evento, _spec):
        entregas.append("webhook")
        return 1

    def _cache():
        if fallos:
            raise fallos.pop()
        entregas.append("cache")

    monkeypatch.setattr(event_dispatch, "_canal_webhook", _webhook)
    monkeypatch.setattr(event_dispatch, "_canal_cache", _cache)
    _encolar_fichas(1)

    primera = event_dispatch.dispatch_pending()
    assert (primera.fallidos, primera.procesados) == (1, 0)
    assert entregas == ["webhook"]
    assert count_pending_events() == 1, "un evento con un canal fallido sigue pendiente"

    assert event_dispatch.dispatch_pending().procesados == 1
    assert entregas == ["webhook", "cache"], "el canal ya entregado no se repite"
    assert count_pending_events() == 0

    assert event_dispatch.dispatch_pending().procesados == 0
    assert entregas == ["webhook", "cache"]


def test_un_webhook_que_lanza_no_repite_ni_bloquea_a_los_demas(tmp_db, monkeypatch):
    """``entregar_firmado`` no lanza por un fallo HTTP, pero sí si no puede dejar su fila."""
    ids = [
        WebhookRepository().create(
            name=f"w{i}", url=f"https://hooks.example.test/{i}", event_types=["*"]
        )[0]
        for i in range(3)
    ]
    llamadas: list[int] = []
    fallos = [RuntimeError("la fila de la entrega no se pudo escribir")]

    def _entregar(*, webhook_id: int, **_kw: object) -> bool:
        llamadas.append(webhook_id)
        if webhook_id == ids[1] and fallos:
            raise fallos.pop()
        # 500 del receptor: su reintento es de `webhook_reintentos`, no de aquí.
        return webhook_id != ids[0]

    monkeypatch.setattr("db.webhooks.entregar_firmado", _entregar)
    _encolar_fichas(1)

    assert event_dispatch.dispatch_pending().fallidos == 1
    assert sorted(llamadas) == ids
    llamadas.clear()
    assert event_dispatch.dispatch_pending().procesados == 1
    assert llamadas == [ids[1]]


@pytest.fixture()
def pasada(tmp_db, monkeypatch):
    """``run()`` con lotes de tres eventos y sin avisos ni caché."""
    monkeypatch.setattr(
        event_dispatch, "dispatch_pending", partial(event_dispatch.dispatch_pending, 3)
    )
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _ev, _sp: 1)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", lambda: None)
    _encolar_fichas(8)
    return event_dispatch.run


def test_run_vacia_la_cola_aunque_el_primer_lote_falle_entero(pasada, monkeypatch):
    """Los que fallan no se reintentan en la misma pasada: ni bucle infinito ni un
    primer lote atascado que tape a los de detrás."""
    vistos: list[str] = []

    def _webhook(evento, _spec):
        vistos.append(evento["aggregate_id"])
        if len(vistos) <= 3:
            raise RuntimeError("canal caído")
        return 1

    monkeypatch.setattr(event_dispatch, "_canal_webhook", _webhook)

    assert pasada() == 5
    assert vistos == [f"LIC-{i}" for i in range(8)]
    assert count_pending_events() == 3


def test_run_para_al_agotar_el_presupuesto(pasada, monkeypatch):
    """El step del cierre lo comparten otros pasos: lo que no entre, a la pasada siguiente."""
    monkeypatch.setattr(event_dispatch, "PRESUPUESTO_PASADA_S", 0)
    assert pasada() == 3
    assert count_pending_events() == 5


def _encolar_oportunidades(organization_id: int | None, cuantas: int, *, horas: int = 0) -> None:
    creado = (now_utc() - timedelta(hours=horas)).isoformat()
    with connect() as c:
        for i in range(cuantas):
            event_id = append_domain_event(
                "pursuit.created",
                i,
                "pursuit",
                {**_PAYLOAD_CREADA, "organization_id": organization_id},
                organization_id=organization_id,
                conn=c,
            )
            c.execute("UPDATE domain_events SET created_at=%s WHERE id=%s", (creado, event_id))


@pytest.fixture()
def repartidos(tmp_db, monkeypatch) -> list[int | None]:
    """De qué organización es cada evento que sale, en orden."""
    salidos: list[int | None] = []
    monkeypatch.setattr(
        event_dispatch,
        "_canal_webhook",
        lambda evento, _sp: salidos.append(evento["organization_id"]) or 1,
    )
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    return salidos


def test_cada_organizacion_tiene_su_turno_en_el_lote(repartidos):
    """Los eventos sin organización (``None``) también tienen el suyo."""
    _encolar_oportunidades(7, 20)
    _encolar_oportunidades(8, 1)
    _encolar_oportunidades(None, 1)

    primera = event_dispatch.dispatch_pending(5)

    assert repartidos == [7, 8, None, 7, 7]
    assert (primera.procesados, primera.quedan) == (5, True)


def test_los_lotes_seguidos_no_se_saltan_ni_repiten_eventos(repartidos):
    _encolar_oportunidades(7, 8)
    _encolar_oportunidades(8, 3)

    resultado = event_dispatch.dispatch_pending(4)
    while resultado.quedan:
        event_dispatch.dispatch_pending(4, continuar=resultado)

    assert sorted(repartidos) == [7] * 8 + [8] * 3
    assert (resultado.procesados, count_pending_events()) == (11, 0)


def test_lo_que_nunca_tuvo_un_intento_no_caduca_a_las_48_horas(repartidos):
    """No llegó tarde por un canal roto: no le tocó. Pasados siete días ya no es noticia."""
    _encolar_oportunidades(7, 1, horas=72)
    _encolar_oportunidades(8, 1, horas=24 * 8)

    resultado = event_dispatch.dispatch_pending(max_age_hours=48)

    assert repartidos == [7]
    assert (resultado.procesados, resultado.caducados) == (1, 1)


def test_lo_que_ya_se_intento_si_caduca_a_las_48_horas(repartidos):
    _encolar_oportunidades(7, 1, horas=72)
    (evento,) = pending_events()
    assert claim_channel(evento["id"], "in_app")

    assert event_dispatch.dispatch_pending(max_age_hours=48).caducados == 1
    assert repartidos == []


@pytest.mark.parametrize(
    ("faltan", "caduca"), [(-2, True), (0, True), (1, True), (2, False), (28, False), (None, False)]
)
def test_el_aviso_de_un_plazo_caduca_a_las_48_horas_si_su_fecha_esta_encima(
    repartidos, faltan, caduca
):
    """Con margen, o sin fecha, llegar tarde es mejor que no llegar."""
    vence = None if faltan is None else (hoy_peninsular() + timedelta(days=faltan)).isoformat()
    with connect() as c:
        for horas in (72, 1):
            event_id = append_event(
                "plazo.recordatorio", "x", "licitacion", {"vence": vence}, organization_id=7, conn=c
            )
            creado = (now_utc() - timedelta(hours=horas)).isoformat()
            c.execute("UPDATE domain_events SET created_at=%s WHERE id=%s", (creado, event_id))
        # Un payload ilegible no impide caducar los demás.
        roto = append_event("cache.invalidated", "global", "cache", {}, conn=c)
        c.execute(
            "UPDATE domain_events SET created_at = %s, payload_json = 'no es JSON' WHERE id = %s",
            ((now_utc() - timedelta(hours=72)).isoformat(), roto),
        )

    assert event_dispatch.dispatch_pending(max_age_hours=48).caducados == int(caduca)
    # El reciente sale siempre.
    assert repartidos == [7] * (1 if caduca else 2)


def test_el_despachador_saca_de_la_cola_los_eventos_sin_canal(tmp_db):
    """``cache.invalidated`` y compañía se escriben con ``append_event``, que no
    valida; sin sellarlos la cola crecería con filas que nadie va a repartir."""
    append_event("cache.invalidated", "global", "cache", {})
    assert count_pending_events() == 1
    resultado = event_dispatch.dispatch_pending()
    assert (resultado.ignorados, resultado.procesados) == (1, 0)
    assert count_pending_events() == 0


def test_los_eventos_sin_canal_no_gastan_el_lote_de_los_avisos(repartidos):
    for _ in range(5):
        append_event("cache.invalidated", "global", "cache", {})
    _encolar_oportunidades(None, 1)

    resultado = event_dispatch.dispatch_pending(1)

    assert repartidos == [None]
    assert (resultado.ignorados, resultado.procesados, count_pending_events()) == (5, 1, 0)


# ── Ciclo de vida de una oportunidad: `pursuit.created/state_changed/decided` ──

_PURSUITS = PursuitRepository()


@pytest.fixture()
def alta(tmp_db) -> dict[str, Any]:
    """Los argumentos con los que se crea una oportunidad."""
    owner, organization_id = crear_usuario_con_organizacion("ciclo@example.test")
    sembrar_licitacion("LIC-CICLO-1", "Servicio SAP")
    return {
        "organization_id": organization_id,
        "licitacion_id": "LIC-CICLO-1",
        "responsible_user_id": owner,
        "actor_user_id": owner,
        "idempotency_key": "crear-1",
    }


def _cambio(alta: dict[str, Any], pursuit: Any, **changes: str) -> dict[str, Any]:
    return {
        "organization_id": alta["organization_id"],
        "pursuit_id": pursuit["id"],
        "actor_user_id": alta["actor_user_id"],
        "changes": changes,
        "expected_version": pursuit["version"],
        "event_payload": {},
        "idempotency_key": "cambio-1",
    }


def _payloads(pursuit: Any, tipo: str) -> list[dict[str, Any]]:
    return [e["payload"] for e in get_events("pursuit", pursuit["id"], event_type=tipo)]


def test_crear_una_oportunidad_publica_created_una_vez(alta):
    pursuit, _ = _PURSUITS.create(**alta)
    _PURSUITS.create(**alta)  # reintento idempotente: no inserta, no publica

    (payload,) = _payloads(pursuit, "pursuit.created")
    assert (payload["licitacion_id"], payload["titulo"]) == ("LIC-CICLO-1", "Servicio SAP")
    assert "@" not in str(payload)


def test_cambiar_estado_y_decidir_publica_en_la_transaccion_y_el_reintento_no(alta):
    pursuit, _ = _PURSUITS.create(**alta)
    cambio = _cambio(alta, pursuit, status="go_no_go", decision="go", decision_reason="encaja")
    _PURSUITS.update(**cambio)
    _PURSUITS.update(**cambio)  # misma clave: retorna antes de escribir nada

    (estado,) = _payloads(pursuit, "pursuit.state_changed")
    assert (estado["estado_anterior"], estado["estado_nuevo"]) == ("identified", "go_no_go")
    (decision,) = _payloads(pursuit, "pursuit.decided")
    assert decision["decision"] == "go"
    assert "encaja" not in str(decision)


def test_un_cambio_sin_estado_ni_decision_no_publica(alta):
    pursuit, _ = _PURSUITS.create(**alta)
    _PURSUITS.update(**_cambio(alta, pursuit, next_action="Llamar al órgano"))
    assert _payloads(pursuit, "pursuit.state_changed") == []
    assert _payloads(pursuit, "pursuit.decided") == []
