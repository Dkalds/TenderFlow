"""La asignación de una oportunidad sale del outbox (ADR-027), contra Postgres.

El repositorio escribe ``pursuit.assigned`` en la misma transacción que la
asignación y el despachador lo reparte.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.events import get_events
from db.repositories.organizations import OrganizationRepository
from services.pursuits import create_pursuit, update_pursuit
from shared.dto import PursuitCreate, PursuitUpdate
from tests.usuarios import crear_usuario


@pytest.fixture
def equipo(tmp_db: Any) -> dict[str, int]:
    owner, member, otra = (
        crear_usuario(f"{nombre}@example.test") for nombre in ("owner", "member", "otra")
    )
    repo = OrganizationRepository()
    organization_id = int(repo.create_organization("Equipo", owner)["id"])
    repo.add_membership(organization_id, member, "member")
    repo.add_membership(organization_id, otra, "member")
    with tmp_db[0].connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_limite, fecha_extraccion) VALUES "
            "('LIC-1', 'Servicio SAP', '2026-12-01T12:00:00+00:00', '2026-07-30T10:00:00+00:00')"
        )
    return {"owner": owner, "member": member, "otra": otra, "org": organization_id}


def _asignaciones(pursuit_id: int) -> list[dict[str, Any]]:
    return get_events("pursuit", pursuit_id, event_type="pursuit.assigned")


def _notificaciones(db_mod: Any, user_id: int) -> list[tuple[Any, ...]]:
    with db_mod.connect_read() as conn:
        filas = conn.execute(
            "SELECT type, title, body, licitacion_id, organization_id "
            "FROM user_notifications WHERE user_id = %s ORDER BY id",
            (user_id,),
        ).fetchall()
    return [tuple(fila) for fila in filas]


def test_crear_para_otra_persona_escribe_un_evento_y_el_reintento_ninguno(
    equipo: dict[str, int],
) -> None:
    cuerpo = PursuitCreate(
        licitacion_id="LIC-1",
        organization_id=equipo["org"],
        responsible_user_id=equipo["member"],
    )
    creada, _ = create_pursuit(equipo["owner"], cuerpo, idempotency_key="k-1")
    create_pursuit(equipo["owner"], cuerpo, idempotency_key="k-1")

    (evento,) = _asignaciones(creada.id)
    assert evento["payload"]["responsible_user_id"] == equipo["member"]
    assert evento["payload"]["actor_user_id"] == equipo["owner"]
    assert "owner@example.test" not in str(evento["payload"])


def test_reasignar_escribe_un_evento_y_asignarse_a_uno_mismo_ninguno(
    equipo: dict[str, int],
) -> None:
    org = equipo["org"]
    creada, _ = create_pursuit(
        equipo["member"], PursuitCreate(licitacion_id="LIC-1", organization_id=org)
    )
    assert _asignaciones(creada.id) == [], "crearla para uno mismo no avisa"

    tras_otra = update_pursuit(
        equipo["member"],
        creada.id,
        PursuitUpdate(responsible_user_id=equipo["otra"]),
        organization_id=org,
    )
    (evento,) = _asignaciones(creada.id)
    assert evento["payload"]["responsible_user_id"] == equipo["otra"]

    update_pursuit(
        equipo["owner"],
        creada.id,
        PursuitUpdate(responsible_user_id=equipo["owner"], expected_version=tras_otra.version),
        organization_id=org,
    )
    assert len(_asignaciones(creada.id)) == 1, "el owner se asignó a sí mismo"


def test_la_campana_recibe_el_mismo_aviso_una_sola_vez(
    tmp_db: Any, equipo: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    from scheduler.jobs import event_dispatch

    db_mod, _ = tmp_db
    correos: list[str] = []
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _e, _s: 0)
    monkeypatch.setattr(
        "observability.alerts.enviar_email_transaccional",
        lambda **kw: correos.append(str(kw.get("to_addr"))) or True,
    )
    create_pursuit(
        equipo["owner"],
        PursuitCreate(
            licitacion_id="LIC-1",
            organization_id=equipo["org"],
            responsible_user_id=equipo["member"],
        ),
    )

    assert _notificaciones(db_mod, equipo["member"]) == [], "no se escribe en la request"
    event_dispatch.dispatch_pending()
    event_dispatch.dispatch_pending()

    assert _notificaciones(db_mod, equipo["member"]) == [
        (
            "pursuit_asignada",
            "Te han asignado: Servicio SAP",
            "owner te asignó esta oportunidad. Ábrela para ver la decisión pendiente "
            "y la próxima acción.",
            "LIC-1",
            equipo["org"],
        )
    ]
    # La asignación llega además por correo (`immediate` por defecto).
    assert correos == ["member@example.test"]
    assert _notificaciones(db_mod, equipo["owner"]) == []
