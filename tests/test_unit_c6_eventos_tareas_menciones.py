"""Tareas que vencen y menciones en comentarios, por el outbox. Sin BD.

- El productor escribe un evento del catálogo, no una notificación.
- El despachador respeta lo que el usuario apagó en Ajustes.

Los repositorios y la cola son dobles: se prueba la decisión (a quién, cuándo,
cuántas veces), no el SQL.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

import scheduler.jobs.event_dispatch as despachador
import services.pursuit_comments as comentarios
import services.pursuit_tasks as tareas
from config.settings import settings
from db.repositories.notification_preferences import TIPOS, frecuencia_por_defecto
from shared.dto import PursuitCommentCreate
from shared.events import CATALOGO, especificacion, validar_payload
from tests.dobles_tenencia import alcance_fijo

_HOY = "2026-09-18"
_VENCE = especificacion("pursuit.task_due")
_MENCION = especificacion("pursuit.mentioned")
_ASIGNADO = especificacion("pursuit.assigned")


def _lanza(mensaje: str) -> Any:
    def _doble(*_: object, **__: object) -> Any:
        raise RuntimeError(mensaje)

    return _doble


# ── Catálogo ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("spec", [_VENCE, _MENCION], ids=lambda s: s.tipo)
def test_los_eventos_personales_avisan_en_la_app_y_por_digest(spec: Any) -> None:
    assert {"in_app", "digest"} <= set(spec.canales)
    assert spec.tipo_notificacion, "sin tipo de notificación no hay clave de deduplicación"


def test_la_clave_de_ajustes_existe_en_la_pantalla_de_ajustes() -> None:
    """Una `clave_ajustes` que Ajustes no pinta es un interruptor que nadie puede tocar."""
    en_ajustes = {clave for clave, _ in TIPOS}
    for spec in CATALOGO.values():
        if spec.clave_ajustes is not None:
            assert spec.clave_ajustes in en_ajustes, spec.tipo
            assert {"in_app", "digest"} & set(spec.canales), spec.tipo


# ── Productor de tareas que vencen ───────────────────────────────────────────


@pytest.fixture
def cola(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Outbox en memoria: `append_domain_event` valida como el real y apunta."""
    estado: dict[str, Any] = {"escritos": [], "previos": []}

    def _append(
        event_type: str,
        aggregate_id: Any,
        aggregate_type: str,
        payload: dict[str, Any],
        **kwargs: Any,
    ) -> int:
        validar_payload(event_type, payload)
        estado["escritos"].append(
            {
                "event_type": event_type,
                "aggregate_type": aggregate_type,
                "payload": payload,
                **kwargs,
            }
        )
        return len(estado["escritos"])

    def _get_events(aggregate_type: str, aggregate_id: Any, **_: object) -> list[dict[str, Any]]:
        assert (aggregate_type, int(aggregate_id)) == ("pursuit_task", 1)
        return estado["previos"]

    monkeypatch.setattr("db.events.append_domain_event", _append)
    monkeypatch.setattr("db.events.get_events", _get_events)
    return estado


@pytest.fixture
def tarea(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """La única tarea del repositorio, que vence hoy."""
    fila: dict[str, Any] = {
        "id": 1,
        "pursuit_id": 41,
        "organization_id": 7,
        "titulo": "Tarea 1",
        "responsable_user_id": 5,
        "vence": _HOY,
        "licitacion_id": "LIC-1",
    }
    repo = SimpleNamespace(vencen_en=lambda *, fecha: [fila] if fila["vence"] == fecha else [])
    monkeypatch.setattr(tareas, "_repo", repo)
    return fila


def test_una_tarea_que_vence_hoy_escribe_un_evento_para_su_responsable(
    tarea: dict[str, Any], cola: dict[str, Any]
) -> None:
    assert tareas.emitir_tareas_que_vencen(_HOY) == 1

    (evento,) = cola["escritos"]
    assert evento["event_type"] == "pursuit.task_due"
    assert evento["aggregate_type"] == "pursuit_task"
    assert evento["organization_id"] == 7
    assert evento["payload"]["destinatarios"] == [5]
    assert evento["payload"]["licitacion_id"] == "LIC-1"
    assert evento["payload"]["vence"] == _HOY


@pytest.mark.parametrize(
    ("ya_avisado", "avisos"), [(_HOY, 0), ("2026-09-10", 1)], ids=["mismo-dia", "re-fechada"]
)
def test_se_avisa_una_vez_por_cada_vencimiento(
    tarea: dict[str, Any], cola: dict[str, Any], ya_avisado: str, avisos: int
) -> None:
    """El despachador corre varias veces al día; el correo, una."""
    cola["previos"].append({"payload": {"vence": ya_avisado}})

    assert tareas.emitir_tareas_que_vencen(_HOY) == avisos
    assert len(cola["escritos"]) == avisos


def test_una_tarea_sin_responsable_sale_sin_destinatario_personal(
    tarea: dict[str, Any], cola: dict[str, Any]
) -> None:
    """Adivinar a quién le toca sería peor que no avisar; el webhook sí la recibe."""
    tarea["responsable_user_id"] = None

    assert tareas.emitir_tareas_que_vencen(_HOY) == 1
    assert cola["escritos"][0]["payload"]["destinatarios"] == []


def test_sin_fecha_usa_hoy_en_espana(
    monkeypatch: pytest.MonkeyPatch, tarea: dict[str, Any], cola: dict[str, Any]
) -> None:
    monkeypatch.setattr(tareas, "hoy_peninsular", lambda: date.fromisoformat(_HOY))

    assert tareas.emitir_tareas_que_vencen() == 1


# ── Productor de menciones ───────────────────────────────────────────────────


@pytest.fixture
def hilo(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Servicio de comentarios con repositorios en memoria."""
    estado: dict[str, Any] = {"creado": True, "guardadas": []}

    class _Repo:
        def create(self, **campos: Any) -> tuple[dict[str, Any], bool]:
            fila = {
                "id": 55,
                "pursuit_id": campos["pursuit_id"],
                "organization_id": campos["organization_id"],
                "author_user_id": campos["author_user_id"],
                "author_name": "Luis Gomez",
                "body": campos["body"],
                "created_at": "2026-09-18T08:00:00+00:00",
            }
            return fila, estado["creado"]

        def guardar_menciones(self, comment_id: int, user_ids: list[int]) -> int:
            estado["guardadas"].append((comment_id, user_ids))
            return len(user_ids)

    monkeypatch.setattr(comentarios, "alcance_resuelto", alcance_fijo(7, "member"))
    monkeypatch.setattr(comentarios, "_repo", _Repo())
    monkeypatch.setattr(
        comentarios,
        "_pursuits",
        SimpleNamespace(
            get=lambda org, pid: {"id": pid, "licitacion_id": "LIC-9", "organization_id": org}
        ),
    )
    monkeypatch.setattr(
        comentarios,
        "_organizations",
        SimpleNamespace(
            list_members=lambda _org: [
                {"user_id": 1, "display_name": "Ana Ruiz", "status": "active"},
                {"user_id": 3, "display_name": "Luis Gomez", "status": "active"},
            ]
        ),
    )
    return estado


def _comentar(texto: str) -> Any:
    """Escribe Luis (3)."""
    return comentarios.add_comment(3, 12, PursuitCommentCreate(body=texto))


def test_mencionar_a_un_companero_escribe_pursuit_mentioned(
    hilo: dict[str, Any], cola: dict[str, Any]
) -> None:
    _comentar("@{Ana Ruiz} ¿revisas la garantía?")

    assert hilo["guardadas"] == [(55, [1])]
    (evento,) = cola["escritos"]
    assert evento["event_type"] == "pursuit.mentioned"
    assert evento["organization_id"] == 7
    assert evento["actor_id"] == 3
    payload = evento["payload"]
    assert payload["destinatarios"] == [1]
    assert payload["comment_id"] == 55
    assert payload["pursuit_id"] == 12
    assert payload["licitacion_id"] == "LIC-9"


@pytest.mark.parametrize(
    ("texto", "creado", "guardadas"),
    [
        pytest.param("nota para mí, @{Luis Gomez}", True, [(55, [3])], id="a-uno-mismo"),
        pytest.param("sin nadie a quien avisar", True, [], id="sin-menciones"),
        # Reenviar tras un corte no avisa dos veces ni vuelve a resolver nombres.
        pytest.param("@{Ana Ruiz} ¿revisas la garantía?", False, [], id="reintento-idempotente"),
    ],
)
def test_un_comentario_que_no_avisa_a_nadie(
    hilo: dict[str, Any], cola: dict[str, Any], texto: str, creado: bool, guardadas: list[Any]
) -> None:
    hilo["creado"] = creado

    _comentar(texto)

    assert hilo["guardadas"] == guardadas
    assert cola["escritos"] == []


def test_un_fallo_de_la_cola_no_pierde_el_comentario(
    hilo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("db.events.append_domain_event", _lanza("outbox caído"))

    assert _comentar("@{Ana Ruiz} ¿revisas la garantía?").id == 55


# ── Despachador: clave de deduplicación y preferencias de Ajustes ─────────────


@pytest.mark.parametrize(
    ("spec", "uno", "otro"),
    [
        (_VENCE, {"task_id": 1, "vence": _HOY}, {"task_id": 1, "vence": "2026-09-25"}),
        (_MENCION, {"comment_id": 5}, {"comment_id": 6}),
    ],
    ids=["vencimiento", "mencion"],
)
def test_cada_vencimiento_y_cada_mencion_son_avisos_distintos(
    spec: Any, uno: dict[str, Any], otro: dict[str, Any]
) -> None:
    tipo = despachador._tipo_notificacion
    assert tipo({"payload": uno}, spec) != tipo({"payload": otro}, spec)


def _destinatario(user_id: int) -> Any:
    return despachador.Destinatario(
        user_key=f"uk-{user_id}", organization_id=7, user_id=user_id, email=f"u{user_id}@b.es"
    )


@pytest.fixture
def despacho(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Despachador con un destinatario (el usuario 1) y las puertas de salida grabadas."""
    estado: dict[str, Any] = {
        "destinatarios": [_destinatario(1)],
        # `(user_id, tipo, canal)` → frecuencia explícita, o una excepción a lanzar.
        # Sin entrada, el usuario «no dijo nada».
        "frecuencias": {},
        "lecturas_explicitas": 0,
        "notificaciones": [],
        "digests": [],
        "modo_email_de": 0,
    }
    monkeypatch.setattr(
        "db.repositories.organizations.OrganizationRepository.membresias_activas",
        lambda _self, orgs: {(org, d.user_id) for org in orgs for d in estado["destinatarios"]},
    )

    def _explicita(user_id: int, tipo: str, canal: str) -> str | None:
        valor = estado["frecuencias"].get((user_id, tipo, canal))
        if isinstance(valor, Exception):
            raise valor
        return valor

    def _resolver(user_id: int, *, tipo: str, canal: str, organization_id: int | None) -> str:
        return _explicita(user_id, tipo, canal) or frecuencia_por_defecto(canal)

    def _resolver_explicita(
        user_id: int, *, tipo: str, canal: str, organization_id: int | None
    ) -> str | None:
        estado["lecturas_explicitas"] += 1
        return _explicita(user_id, tipo, canal)

    def _modo_email_de(*_: object, **__: object) -> str:
        estado["modo_email_de"] += 1
        return "immediate"

    prefs = "db.repositories.notification_preferences"
    monkeypatch.setattr(despachador, "_destinatarios", lambda _evento: estado["destinatarios"])
    monkeypatch.setattr(despachador, "entregas_registradas", lambda *_: set())
    monkeypatch.setattr(despachador, "registrar_entrega", lambda *_: None)
    monkeypatch.setattr(f"{prefs}.resolver", _resolver)
    monkeypatch.setattr(f"{prefs}.resolver_explicita", _resolver_explicita)
    monkeypatch.setattr("services.notifications.modo_email_de", _modo_email_de)
    monkeypatch.setattr(
        "db.notifications.insert_user_notification",
        lambda **kw: estado["notificaciones"].append(kw) or True,
    )
    monkeypatch.setattr(
        "services.watchlist.store_pending_digest", lambda *a, **kw: estado["digests"].append(a)
    )
    return estado


_EVENTO_VENCE = {
    "id": 900,
    "event_type": "pursuit.task_due",
    "organization_id": 7,
    "payload": {
        "pursuit_id": 41,
        "licitacion_id": "LIC-1",
        "task_id": 1,
        "vence": _HOY,
        "destinatarios": [1],
        "titulo": "Tarea 1",
    },
}
_EVENTO_MENCION = {
    "id": 901,
    "event_type": "pursuit.mentioned",
    "organization_id": 7,
    "payload": {
        "pursuit_id": 12,
        "licitacion_id": "LIC-9",
        "comment_id": 55,
        "actor_user_id": 3,
        "destinatarios": [1],
    },
}
_EVENTO_ASIGNADO = {
    "id": 902,
    "event_type": "pursuit.assigned",
    "organization_id": 7,
    "payload": {"pursuit_id": 1, "licitacion_id": "L", "responsible_user_id": 1},
}


def test_in_app_apagado_en_ajustes_no_escribe_notificacion(despacho: dict[str, Any]) -> None:
    despacho["frecuencias"][(1, "pursuit.task_due", "in_app")] = "off"

    assert despachador._canal_in_app(_EVENTO_VENCE, _VENCE) == 0
    assert despacho["notificaciones"] == []


def test_in_app_por_defecto_si_notifica(despacho: dict[str, Any]) -> None:
    assert despachador._canal_in_app(_EVENTO_VENCE, _VENCE) == 1
    (fila,) = despacho["notificaciones"]
    assert fila["type_"] == "pursuit_tarea_vence:1:2026-09-18"
    assert fila["licitacion_id"] == "LIC-1"


@pytest.mark.parametrize("preferencia", [None, RuntimeError("tabla a medio migrar")])
def test_el_correo_sin_preferencia_legible_va_al_digest_diario(
    despacho: dict[str, Any], preferencia: Exception | None
) -> None:
    """El defecto del correo en Ajustes es `daily`. No se consulta
    `user_event_prefs`, que es de otros eventos."""
    despacho["frecuencias"][(1, "pursuit.task_due", "email")] = preferencia

    assert despachador._canal_digest(_EVENTO_VENCE, _VENCE) == (1, 0)
    assert despacho["modo_email_de"] == 0


def test_correo_apagado_en_ajustes_no_encola_nada(despacho: dict[str, Any]) -> None:
    despacho["frecuencias"][(1, "pursuit.mention", "email")] = "off"

    assert despachador._canal_digest(_EVENTO_MENCION, _MENCION) == (0, 0)
    assert despacho["digests"] == []


def test_un_evento_sin_clave_de_ajustes_sigue_leyendo_user_event_prefs(
    despacho: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    enviados: list[Any] = []
    monkeypatch.setattr("services.email_digest.render_evento", lambda **_: ("texto", "<p>html</p>"))
    monkeypatch.setattr(
        "observability.alerts.enviar_email_transaccional",
        lambda **kw: enviados.append(kw) or True,
    )

    despachador._canal_digest(_EVENTO_ASIGNADO, _ASIGNADO)

    assert despacho["modo_email_de"] == 1
    assert len(enviados) == 1


# ── Canal webhook: la preferencia personal sobre la suscripción de organización ──


@pytest.fixture
def webhook_org(despacho: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Un webhook de la organización 7 suscrito a ``pursuit.*``; la salida HTTP se graba.

    Se prueba si el despachador **decide** entregar, no cómo firma ni cómo conecta.
    """
    suscriptor = {
        "id": 31,
        "url": "https://hooks.example.test/outvey",
        "secret": "secreto",  # pragma: allowlist secret
        "event_types": ["pursuit.*"],
        "formato": "json",
        "organization_id": 7,
    }
    despacho.update(entregas=[], registros=[], suscriptor=suscriptor)

    def _intento(*, headers: dict[str, str], **_: object) -> tuple[int, None]:
        despacho["entregas"].append(headers)
        return 200, None

    def _crear_entrega(**campos: Any) -> int:
        despacho["registros"].append(campos)
        return len(despacho["registros"])

    monkeypatch.setattr(
        "db.repositories.webhooks.WebhookRepository",
        lambda: SimpleNamespace(
            list_active_subscribers=lambda *, organization_id=None: [suscriptor]
        ),
    )
    monkeypatch.setattr("db.webhooks._resolve_secret", lambda webhook_id, stored: stored)
    monkeypatch.setattr("db.webhooks.validate_outbound_url", lambda url, **_: url)
    monkeypatch.setattr("db.webhooks._intentar_entrega", _intento)
    monkeypatch.setattr("db.webhooks.crear_entrega", _crear_entrega)
    monkeypatch.setattr("db.webhooks._aplicar_decision", lambda **_: None)
    # En prod/staging el canal exige allowlist; el test no prueba eso.
    monkeypatch.setattr(settings, "WEBHOOK_ALLOWED_HOSTS", "hooks.example.test")
    return despacho


@pytest.mark.parametrize(
    "preferencia",
    [
        pytest.param("immediate", id="immediate"),
        # Un webhook no tiene digest: cualquier valor distinto de `off` entrega ya.
        pytest.param("daily", id="daily"),
        # El defecto `off` de Ajustes es de presentación: aplicarlo cortaría de golpe
        # las integraciones ya dadas de alta.
        pytest.param(None, id="sin-preferencia"),
        # Un fallo de lectura no puede callar el webhook de toda la organización.
        pytest.param(RuntimeError("tabla caída"), id="ilegible"),
    ],
)
def test_el_webhook_sale_si_nadie_lo_apago(
    webhook_org: dict[str, Any], preferencia: str | Exception | None
) -> None:
    webhook_org["frecuencias"][(1, "pursuit.task_due", "webhook")] = preferencia

    assert despachador._canal_webhook(_EVENTO_VENCE, _VENCE) == 1
    (cabeceras,) = webhook_org["entregas"]
    assert cabeceras["X-Webhook-Event"] == "pursuit.task_due"
    (registro,) = webhook_org["registros"]
    assert registro["success"] is True
    assert webhook_org["lecturas_explicitas"] == 1, "la preferencia sí se consultó"


def test_el_webhook_no_sale_si_lo_apagaron_todos_los_destinatarios(
    webhook_org: dict[str, Any],
) -> None:
    """El opt-out tiene que ser unánime: el aviso sale entero o no sale."""
    webhook_org["destinatarios"].append(_destinatario(2))
    webhook_org["frecuencias"][(1, "pursuit.task_due", "webhook")] = "off"

    assert despachador._canal_webhook(_EVENTO_VENCE, _VENCE) == 1

    webhook_org["frecuencias"][(2, "pursuit.task_due", "webhook")] = "off"
    assert despachador._canal_webhook(_EVENTO_VENCE, _VENCE) == 0
    # No hubo intento que registrar.
    assert len(webhook_org["entregas"]) == len(webhook_org["registros"]) == 1


def test_webhook_sin_destinatarios_sale(webhook_org: dict[str, Any]) -> None:
    """Sin nadie a quien preguntar no hay opt-out posible: la suscripción decide."""
    webhook_org["destinatarios"].clear()

    assert despachador._canal_webhook(_EVENTO_VENCE, _VENCE) == 1
    assert webhook_org["lecturas_explicitas"] == 0


@pytest.mark.parametrize("formato", ["json", "slack_blocks", "teams_adaptive_card"])
def test_el_texto_del_comentario_llega_a_la_persona_y_no_al_webhook(
    webhook_org: dict[str, Any], formato: str
) -> None:
    """Es texto libre para el equipo, y el webhook lo lee un sistema de terceros."""
    webhook_org["suscriptor"]["formato"] = formato
    texto = "@{Ana Ruiz} nota interna"
    evento = {**_EVENTO_MENCION, "payload": {**_EVENTO_MENCION["payload"], "detalle": texto}}

    assert despachador._canal_webhook(evento, _MENCION) == 1
    (registro,) = webhook_org["registros"]
    assert "LIC-9" in registro["payload_json"]
    assert "nota interna" not in registro["payload_json"]

    assert despachador._canal_in_app(evento, _MENCION) == 1
    assert webhook_org["notificaciones"][0]["body"] == texto


def test_webhook_de_evento_sin_clave_ajustes_no_cambia(webhook_org: dict[str, Any]) -> None:
    """`pursuit.assigned` tiene un solo destinatario: su preferencia no puede cortar
    la integración del equipo."""
    webhook_org["frecuencias"][(1, "pursuit.assigned", "webhook")] = "off"

    assert despachador._canal_webhook(_EVENTO_ASIGNADO, _ASIGNADO) == 1
    assert webhook_org["lecturas_explicitas"] == 0


def test_webhook_sin_suscriptores_no_consulta_ajustes(webhook_org: dict[str, Any]) -> None:
    """La lectura de preferencias solo se paga cuando hay a quién entregar."""
    webhook_org["suscriptor"]["event_types"] = ["licitacion.*"]

    assert despachador._canal_webhook(_EVENTO_VENCE, _VENCE) == 0
    assert webhook_org["lecturas_explicitas"] == 0


def test_un_fallo_del_productor_no_para_el_despacho(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tareas, "emitir_tareas_que_vencen", _lanza("BD caída"))
    despachado: list[bool] = []
    monkeypatch.setattr(
        despachador,
        "dispatch_pending",
        lambda: despachado.append(True) or despachador.ResultadoDespacho(),
    )

    despachador.run()

    assert despachado == [True]
