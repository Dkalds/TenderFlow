"""Contrato HTTP de organizaciones y oportunidades: camino feliz, permisos y errores.

Qué error de dominio se traduce a 403, a 404, a 409 y a 422 es contrato: el
frontend decide con él si reintenta, si refresca o si muestra un mensaje.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from db.repositories.organizations import OrganizationRepository
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_LIC = "LIC-CONTRACT"
_PURSUITS = "/api/v1/pursuits"


class Sesion:
    """Autentica cada petición como el ``user_id`` que indique el test."""

    user_id: int

    def __init__(self) -> None:
        self.entrar("ana")

    def entrar(self, nombre: str) -> int:
        """Da de alta a ``nombre`` y sigue la sesión como esa persona."""
        self.user_id = crear_usuario(f"{nombre}@example.test")
        return self.user_id

    def __call__(self) -> dict[str, Any]:
        # Sesión recién iniciada y sin MFA pendiente: asignar un owner pide
        # sesión reciente (`require_recent_session`).
        ahora = datetime.now(UTC).isoformat()
        return principal_de_sesion(self.user_id, authenticated_at=ahora, mfa_required=False)


@pytest.fixture()
def sesion(client) -> Iterator[Sesion]:
    principal = Sesion()
    with autenticado_como(principal):
        yield principal


def _organizacion(owner: int, **miembros: int) -> int:
    """Una organización compartida, con cada persona en su rol: ``viewer=lectora``."""
    repo = OrganizationRepository()
    organization_id = int(repo.create_organization("Equipo", owner)["id"])
    for rol, user_id in miembros.items():
        repo.add_membership(organization_id, user_id, rol)
    return organization_id


def _abrir(client: Any, licitacion_id: str = _LIC, **campos: Any) -> str:
    """Siembra el expediente, abre su oportunidad y devuelve su ruta."""
    sembrar_licitacion(licitacion_id, "Migración SAP")
    cuerpo = {"licitacion_id": licitacion_id, **campos}
    return f"{_PURSUITS}/{exigir(client.post(_PURSUITS, json=cuerpo), 201)['id']}"


# ── /organizations ───────────────────────────────────────────────────────


def test_listing_organizations_materialises_the_personal_scope(client, sesion):
    [personal] = exigir(client.get("/api/v1/organizations"))

    assert personal["is_personal"] is True
    assert personal["role"] == "owner"


def test_creating_a_shared_organization_makes_the_creator_owner(client, sesion):
    created = exigir(client.post("/api/v1/organizations", json={"name": "Equipo Bid"}), 201)

    assert created["name"] == "Equipo Bid"
    assert created["is_personal"] is False
    assert created["role"] == "owner"


def test_the_active_organization_and_its_members_are_forbidden_to_an_outsider(client, sesion):
    owner = sesion.user_id
    member = sesion.entrar("member")
    organization_id = _organizacion(owner, member=member)
    activa = f"/api/v1/organizations/active?organization_id={organization_id}"
    miembros = f"/api/v1/organizations/{organization_id}/members"

    exigir(client.get(activa))
    assert {row["user_id"] for row in exigir(client.get(miembros))} == {owner, member}

    sesion.entrar("outsider")
    exigir(client.get(activa), 403)
    exigir(client.get(miembros), 403)


def test_only_owner_or_admin_can_manage_members(client, sesion):
    owner = sesion.user_id
    newcomer = crear_usuario("newcomer@example.test")
    organization_id = _organizacion(owner, member=sesion.entrar("member"))
    ruta = f"/api/v1/organizations/{organization_id}/members/{newcomer}"
    alta = {"user_id": newcomer, "role": "member", "status": "active"}

    exigir(client.put(ruta, json=alta), 403)

    sesion.user_id = owner
    # Quien no tiene fila en la organización no se da de alta por id (se
    # enumeraban cuentas con ids secuenciales): se añade por correo.
    exigir(client.put(ruta, json=alta), 404)

    # A quien ya tiene fila (aquí, retirado) sí se le cambia el estado y el rol.
    OrganizationRepository().add_membership(organization_id, newcomer, "viewer", status="revoked")
    assert exigir(client.put(ruta, json=alta))["role"] == "member"

    # Y el cuerpo no puede hablar de otra persona que la de la ruta.
    exigir(client.put(ruta, json={**alta, "user_id": newcomer + 1}), 422)


def test_only_an_owner_can_appoint_another_owner(client, sesion):
    owner = sesion.user_id
    newcomer = crear_usuario("heir@example.test")
    organization_id = _organizacion(owner, admin=sesion.entrar("admin"))

    denied = client.put(
        f"/api/v1/organizations/{organization_id}/members/{newcomer}",
        json={"user_id": newcomer, "role": "owner", "status": "active"},
    )

    assert "owner" in exigir(denied, 403)["detail"]


# ── /pursuits ────────────────────────────────────────────────────────────


def test_pursuits_create_list_detail_and_metrics(client, sesion):
    sembrar_licitacion(_LIC, "Migración SAP")
    en = {"organization_id": _organizacion(sesion.user_id)}
    creada, repetida = (
        exigir(
            client.post(
                _PURSUITS,
                json={"licitacion_id": _LIC, **en},
                headers={"X-Idempotency-Key": "create-1"},
            ),
            201,
        )
        for _ in range(2)
    )

    assert repetida["id"] == creada["id"]
    assert exigir(client.get(_PURSUITS, params=en))["total"] == 1
    detail = exigir(client.get(f"{_PURSUITS}/{creada['id']}", params=en))
    assert len(detail["events"]) == 1
    assert exigir(client.get(f"{_PURSUITS}/metrics", params=en))["pursuits_identified"] == 1


def test_opening_a_pursuit_on_an_unknown_tender_is_422(client, sesion):
    created = client.post(_PURSUITS, json={"licitacion_id": "NO-EXISTE"})

    assert "licitación" in exigir(created, 422)["detail"]


def test_a_viewer_cannot_open_a_pursuit(client, sesion):
    owner = sesion.user_id
    organization_id = _organizacion(owner, viewer=sesion.entrar("viewer"))
    sembrar_licitacion(_LIC, "Migración SAP")

    denied = client.post(
        _PURSUITS, json={"licitacion_id": _LIC, "organization_id": organization_id}
    )

    assert "viewer" in exigir(denied, 403)["detail"]


def test_reading_a_pursuit_of_another_organization_is_403(client, sesion):
    en = {"organization_id": _organizacion(sesion.user_id)}
    detalle = _abrir(client, **en)

    sesion.entrar("outsider")
    for ruta in (detalle, _PURSUITS, f"{_PURSUITS}/metrics"):
        assert client.get(ruta, params=en).status_code == 403, ruta


def test_an_unknown_pursuit_is_404(client, sesion):
    exigir(client.get(f"{_PURSUITS}/424242"), 404)
    exigir(client.patch(f"{_PURSUITS}/424242", json={"status": "qualifying"}), 404)


def test_an_illegal_transition_is_409_and_a_broken_rule_is_422(client, sesion):
    ruta = _abrir(client)

    # Saltarse el workflow es un conflicto de estado, no un payload inválido.
    exigir(client.patch(ruta, json={"status": "submitted"}), 409)

    exigir(client.patch(ruta, json={"status": "qualifying"}))
    # La transición es legal, la regla de negocio no se cumple.
    decision = {"status": "go_no_go", "decision": "go"}
    assert "motivo" in exigir(client.patch(ruta, json=decision), 422)["detail"]

    # Con motivo sería válida, pero parte de una versión que ya no es la actual.
    rancia = {**decision, "decision_reason": "x", "expected_version": 1}
    assert "modificada" in exigir(client.patch(ruta, json=rancia), 409)["detail"]


def test_an_inverted_metrics_period_is_422(client, sesion):
    inverted = client.get(
        f"{_PURSUITS}/metrics",
        params={"period_from": "2026-07-01T00:00:00Z", "period_to": "2026-06-01T00:00:00Z"},
    )

    assert "period_to" in exigir(inverted, 422)["detail"]


def test_a_retried_patch_with_the_same_idempotency_key_does_not_advance_the_version(client, sesion):
    ruta = _abrir(client)
    headers = {"X-Idempotency-Key": "patch-qualifying-1"}

    first, retry = (
        exigir(client.patch(ruta, json={"status": "qualifying"}, headers=headers)) for _ in range(2)
    )

    assert first["version"] == retry["version"]
    assert len(retry["events"]) == 2


def test_listing_pursuits_paginates_and_filters_by_status(client, sesion):
    primera = _abrir(client, "LIC-CONTRACT-A")
    _abrir(client, "LIC-CONTRACT-B")
    exigir(client.patch(primera, json={"status": "qualifying"}))

    qualifying = exigir(client.get(_PURSUITS, params={"status": "qualifying"}))
    page = exigir(client.get(_PURSUITS, params={"limit": 1, "offset": 1}))

    assert qualifying["total"] == 1
    assert primera == f"{_PURSUITS}/{qualifying['items'][0]['id']}"
    assert page["total"] == 2
    assert len(page["items"]) == 1
