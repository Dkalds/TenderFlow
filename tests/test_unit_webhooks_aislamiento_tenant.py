"""Aislamiento entre organizaciones en los eventos y los webhooks (auditoría 2026-11).

`licitacion.cambiada` se escribía sin organización y con los seguidores de todas;
el despachador lo entregaba íntegro a los webhooks de **todas**, y un miembro con
un webhook recibía quién seguía qué en las demás. Sin BD: el SQL del repositorio
está en `tests/test_aislamiento_webhooks_integracion.py`.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

import db.repositories.webhooks as repos
import db.webhooks as salida
import services.contract_events as contract_events
from config.settings import settings
from scheduler.jobs import event_dispatch
from shared.events import especificacion, renderizar

# ── Productor: un evento por organización ────────────────────────────────────


def _emitir(
    monkeypatch: pytest.MonkeyPatch, *seguidores: tuple[int, int]
) -> tuple[bool, list[dict[str, Any]]]:
    """Un cambio seguido por ``(organization_id, user_id)``: si se emitió, y qué se escribió."""
    escritos: list[dict[str, Any]] = []

    def _append(event_type: str, _id: str, _tipo: str, payload: dict[str, Any], **kw: Any) -> int:
        escritos.append({"event_type": event_type, "payload": payload, **kw})
        return len(escritos)

    monkeypatch.setattr(contract_events, "append_domain_event", _append)
    emitido = contract_events._emitir_cambio_seguido(
        object(),
        id_externo="LIC-1",
        history_id=9,
        antes={"fecha_limite": "2026-11-01"},
        despues={"fecha_limite": "2026-12-01"},
        changed=["fecha_limite"],
        seguidores=[
            {"organization_id": org, "user_id": user_id, "privado": False}
            for org, user_id in seguidores
        ],
        admite_empresas=False,
    )
    return emitido, escritos


def test_un_cambio_seguido_por_dos_organizaciones_escribe_un_evento_por_cada_una(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitido, escritos = _emitir(monkeypatch, (7, 1), (8, 2), (7, 3))

    assert emitido is True
    assert all(e["event_type"] == "licitacion.cambiada" for e in escritos)
    assert all(e["payload"]["organization_id"] == e["organization_id"] for e in escritos)
    seguidores = [
        (e["organization_id"], [tuple(s.values()) for s in e["payload"]["seguidores"]])
        for e in sorted(escritos, key=lambda e: e["organization_id"])
    ]
    assert seguidores == [(7, [(7, 1), (7, 3)]), (8, [(8, 2)])]


def test_un_seguidor_sin_organizacion_no_genera_evento(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _emitir(monkeypatch, (0, 9)) == (False, [])


# ── Despachador: cada webhook recibe solo lo suyo ────────────────────────────

_WEBHOOKS = {"a": 7, "b": 8, "global": None}


@pytest.fixture
def entregas(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Webhooks de dos organizaciones y uno global; graba ``(webhook, cuerpo)`` de cada envío.

    El repositorio falso aplica la misma regla que `list_active_subscribers`: con
    organización, la suya más las globales; sin ella, solo las globales.
    """
    enviadas: list[tuple[str, dict[str, Any]]] = []

    class _Repo:
        def list_active_subscribers(
            self, *, organization_id: int | None = None
        ) -> list[dict[str, Any]]:
            return [
                {
                    "id": i,
                    "organization_id": org,
                    "url": f"https://hooks.example.test/{nombre}",
                    "secret": "s",  # pragma: allowlist secret
                    "event_types": ["*"],
                    "formato": "json",
                }
                for i, (nombre, org) in enumerate(_WEBHOOKS.items(), start=1)
                if org is None or org == organization_id
            ]

    def _intento(*, url: str, body: bytes, **_: object) -> tuple[int, None]:
        enviadas.append((url.rsplit("/", 1)[1], json.loads(body)))
        return 200, None

    monkeypatch.setattr(repos, "WebhookRepository", _Repo)
    monkeypatch.setattr(event_dispatch, "entregas_registradas", lambda *_: set())
    monkeypatch.setattr(event_dispatch, "registrar_entrega", lambda *_: None)
    monkeypatch.setattr(salida, "_resolve_secret", lambda webhook_id, stored: stored)
    monkeypatch.setattr(salida, "validate_outbound_url", lambda url, **_: url)
    monkeypatch.setattr(salida, "_intentar_entrega", _intento)
    monkeypatch.setattr(salida, "crear_entrega", lambda **_: 1)
    monkeypatch.setattr(salida, "_aplicar_decision", lambda **_: None)
    monkeypatch.setattr(settings, "WEBHOOK_ALLOWED_HOSTS", "hooks.example.test")
    return enviadas


def _canal(event_type: str, organization_id: int | None, payload: dict[str, Any]) -> int:
    evento = {
        "id": 501,
        "event_type": event_type,
        "organization_id": organization_id,
        "created_at": "2026-11-01T10:00:00+00:00",
        "payload": payload,
    }
    return event_dispatch._canal_webhook(evento, especificacion(event_type))


@pytest.mark.parametrize(
    ("organization_id", "seguidores", "llega_a"),
    [
        pytest.param(7, [7], ["a", "global"], id="de-una-organizacion"),
        # Los que ya estaban en cola: sin organización y con los seguidores de
        # todas. Salen por las que siguen el expediente, y una vez por cada una.
        pytest.param(None, [7], ["a", "global"], id="anterior-a-la-correccion"),
        pytest.param(None, [7, 8], ["a", "b", "global"], id="anterior-con-dos-organizaciones"),
    ],
)
def test_un_cambio_solo_llega_a_sus_organizaciones_y_no_dice_quien_lo_sigue(
    entregas: list[tuple[str, dict[str, Any]]],
    organization_id: int | None,
    seguidores: list[int],
    llega_a: list[str],
) -> None:
    payload = {
        "id_externo": "LIC-1",
        "changed_fields": ["fecha_limite"],
        "seguidores": [
            {"user_key": f"uk-{org}", "organization_id": org, "user_id": 3} for org in seguidores
        ],
    }
    assert _canal("licitacion.cambiada", organization_id, payload) == len(llega_a)

    assert sorted(webhook for webhook, _ in entregas) == llega_a
    for _, cuerpo in entregas:
        assert "seguidores" not in cuerpo["data"]
        assert "uk-" not in json.dumps(cuerpo)
        assert cuerpo["data"]["id_externo"] == "LIC-1"


def test_un_evento_de_instancia_sin_organizacion_solo_llega_a_los_globales(
    entregas: list[tuple[str, dict[str, Any]]],
) -> None:
    payload = {"id": 5, "empresa": "ACME", "pendientes": 2}
    assert _canal("solicitud_acceso.creada", None, payload) == 1
    assert [webhook for webhook, _ in entregas] == ["global"]


# ── Plantillas: lo que escribe un visitante no es marcado ────────────────────

_HOSTIL = "<https://phish.example/login|Caducó tu sesión> <!channel> & [x](https://evil.example)"


def _solicitud_hostil(formato: str) -> dict[str, Any]:
    return renderizar(
        "solicitud_acceso.creada",
        {"id": 5, "empresa": _HOSTIL, "titulo": _HOSTIL},
        formato=formato,
        timestamp="2026-11-01T10:00:00+00:00",
    )


def test_slack_escapa_los_valores_de_usuario_en_los_campos_y_en_el_texto() -> None:
    cuerpo = _solicitud_hostil("slack_blocks")
    campos = [campo["text"] for bloque in cuerpo["blocks"] for campo in bloque.get("fields", [])]
    texto = "\n".join([cuerpo["text"], *campos])
    assert "<https://" not in texto
    assert "<!channel>" not in texto
    assert "&lt;https://phish.example/login|Caducó tu sesión&gt;" in texto
    assert "&lt;!channel&gt;" in texto
    assert "&amp;" in texto


def test_teams_escapa_los_corchetes_del_markdown() -> None:
    tarjeta = _solicitud_hostil("teams_adaptive_card")["attachments"][0]["content"]
    textos = [tarjeta["body"][0]["text"], *(h["value"] for h in tarjeta["body"][1]["facts"])]
    hostiles = [t for t in textos if "phish" in t]
    assert len(hostiles) == 3, "resumen, empresa y titulo"
    assert all("[x]" not in t and "\\[x\\]" in t for t in hostiles)


def test_el_formato_json_no_cambia() -> None:
    assert _solicitud_hostil("json")["data"]["empresa"] == _HOSTIL
