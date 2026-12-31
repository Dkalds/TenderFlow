"""Membresías, cuotas y baja de miembros, sin BD.

Cómo quedan las filas tras una baja, contra Postgres: ``test_baja_miembro_integracion.py``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.routes.webhooks as rutas_webhooks
import api.tenancy as tenancy
import db.repositories.organizations as repos
import services.organizations as svc
from api.app import app
from api.routes.dual_auth import require_any_auth
from shared.dto import OrganizationMembershipUpsert
from tests.recorridos import Buzon

_AHORA = datetime(2026, 11, 1, tzinfo=UTC)
_CORREO = "otra@example.test"


class _Repo:
    """Doble del repositorio: lo que un test no cambia es una organización vacía."""

    def __init__(self) -> None:
        #: Rol de cada membresía activa, y de las que ya no lo están.
        self.roles: dict[int, str] = {}
        self.fuera: dict[int, str] = {}
        self.personal = False
        self.creadas = 0
        self.invitaciones = 0
        self.escrito: list[tuple[int, str, str]] = []
        self.invitados: list[str] = []

    def get_active_membership(self, _organization_id: int, user_id: int) -> dict[str, Any] | None:
        rol = self.roles.get(user_id)
        return {"role": rol, "user_id": user_id} if rol else None

    def get_membership_role(self, _organization_id: int, user_id: int) -> str | None:
        return self.roles.get(user_id) or self.fuera.get(user_id)

    def add_membership(
        self, organization_id: int, user_id: int, role: str, *, status: str = "active", **_: Any
    ) -> dict[str, Any]:
        self.escrito.append((user_id, role, status))
        return {
            "organization_id": organization_id,
            "user_id": user_id,
            "role": role,
            "status": status,
            "created_at": _AHORA,
            "updated_at": _AHORA,
            "display_name": None,
            "email": None,
        }

    def es_personal(self, _organization_id: int) -> bool:
        return self.personal

    def contar_organizaciones_creadas(self, _user_id: int) -> int:
        return self.creadas

    def contar_invitaciones_desde(self, _user_id: int, _desde: datetime) -> int:
        return self.invitaciones

    def get_for_user(self, organization_id: int, _user_id: int) -> dict[str, Any]:
        return {"id": organization_id, "name": "Equipo"}

    def get_invitation(self, *_: Any) -> dict[str, Any]:
        return {"email": _CORREO, "role": "member", "expires_at": datetime(2099, 1, 1, tzinfo=UTC)}

    def create_invitation(self, organization_id: int, email: str, role: str, **_: Any) -> Any:
        self.invitados.append(email)
        return {
            "id": 1,
            "organization_id": organization_id,
            "email": email,
            "role": role,
            "invited_by_user_id": 1,
            "created_at": _AHORA,
            "expires_at": datetime(2099, 1, 1, tzinfo=UTC),
        }

    def create_organization(self, name: str, _owner_user_id: int) -> dict[str, Any]:
        return {
            "id": 9,
            "name": name,
            "is_personal": False,
            "role": "owner",
            "created_at": _AHORA,
        }


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> _Repo:
    """Con una cuenta verificada, la 2, detrás de cualquier correo."""
    doble = _Repo()
    monkeypatch.setattr(svc, "_repo", doble)
    monkeypatch.setattr(svc, "_send_invitation_email", lambda *_a, **_k: True)
    monkeypatch.setattr(svc, "get_active_user_by_email_ci", lambda *_a, **_k: {"id": 2})
    return doble


def _put(user_id: int, role: str, status: str = "active") -> OrganizationMembershipUpsert:
    return OrganizationMembershipUpsert(user_id=user_id, role=role, status=status)


# ── Quién cambia a quién ─────────────────────────────────────────────────────


def test_el_put_de_quien_no_tiene_membresia_no_escribe_y_es_not_found(repo: _Repo) -> None:
    repo.roles = {1: "owner"}
    with pytest.raises(svc.OrganizationMemberNotFoundError):
        svc.upsert_membership(1, 5, _put(99, "member"))
    assert repo.escrito == []


def test_el_alta_por_correo_solo_mira_cuentas_verificadas(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin cuenta verificada cae a la invitación, que se canjea al demostrar el buzón."""
    repo.roles = {1: "owner"}
    pedidos: list[dict[str, Any]] = []
    monkeypatch.setattr(svc, "get_active_user_by_email_ci", lambda _email, **kw: pedidos.append(kw))

    resultado = svc.invite_member_by_email(1, 5, _CORREO, "member")

    assert pedidos == [{"solo_verificadas": True}]
    assert resultado.status == "invited"
    assert (repo.escrito, repo.invitados) == ([], [_CORREO])


def test_un_admin_no_asciende_a_nadie_a_admin(repo: _Repo) -> None:
    repo.roles = {1: "admin", 2: "member"}
    with pytest.raises(svc.OrganizationPermissionError, match="admin"):
        svc.upsert_membership(1, 5, _put(2, "admin"))
    with pytest.raises(svc.OrganizationPermissionError, match="admin"):
        svc.create_invitation(1, 5, _CORREO, "admin")
    assert (repo.escrito, repo.invitados) == ([], [])


@pytest.mark.parametrize("estado", ["revoked", "suspended", "active"])
def test_un_admin_no_degrada_ni_retira_ni_reactiva_a_otro_admin(repo: _Repo, estado: str) -> None:
    repo.roles = {1: "admin", 2: "admin"}
    with pytest.raises(svc.OrganizationPermissionError, match="otro admin"):
        svc.upsert_membership(1, 5, _put(2, "member", estado))
    assert repo.escrito == []


def test_un_admin_no_degrada_a_otro_admin_repitiendo_su_correo(repo: _Repo) -> None:
    """El alta por correo es un upsert: sin la guarda del PUT, degradaba o reactivaba admins."""
    repo.roles, repo.fuera = {1: "admin"}, {2: "admin"}
    with pytest.raises(svc.OrganizationPermissionError, match="otro admin"):
        svc.add_member_by_email(1, 5, _CORREO, "member")
    assert repo.escrito == []


def test_no_se_anade_a_nadie_a_una_organizacion_personal(repo: _Repo) -> None:
    repo.roles, repo.personal = {1: "owner"}, True
    for alta in (svc.add_member_by_email, svc.create_invitation):
        with pytest.raises(svc.OrganizationPermissionError, match="personal"):
            alta(1, 5, _CORREO, "member")
    assert (repo.escrito, repo.invitados) == ([], [])


@pytest.mark.parametrize(
    ("quien", "antes", "cambio"),
    [
        pytest.param("admin", "member", ("member", "revoked"), id="admin-retira-member"),
        pytest.param("owner", "admin", ("member", "revoked"), id="owner-retira-admin"),
        pytest.param("owner", "member", ("admin", "active"), id="owner-asciende"),
    ],
)
def test_los_cambios_permitidos_se_escriben(
    repo: _Repo, quien: str, antes: str, cambio: tuple[str, str]
) -> None:
    repo.roles = {1: quien, 2: antes}
    svc.upsert_membership(1, 5, _put(2, *cambio))
    assert repo.escrito == [(2, *cambio)]


def test_el_put_si_cambia_a_quien_ya_tiene_fila_aunque_este_retirado(repo: _Repo) -> None:
    repo.roles, repo.fuera = {1: "owner"}, {7: "viewer"}
    resultado = svc.upsert_membership(1, 5, _put(7, "member"))
    assert (resultado.user_id, resultado.role) == (7, "member")
    assert repo.escrito == [(7, "member", "active")]


# ── Cuotas ───────────────────────────────────────────────────────────────────


def test_no_se_crean_organizaciones_sin_fin(repo: _Repo) -> None:
    repo.creadas = svc.MAX_ORGANIZACIONES_CREADAS - 1
    assert svc.create_organization(1, "La última").name == "La última"
    repo.creadas += 1
    with pytest.raises(svc.OrganizationQuotaError):
        svc.create_organization(1, "Una más")


@pytest.mark.parametrize(
    "emitir",
    [
        pytest.param(lambda: svc.create_invitation(1, 5, _CORREO, "member"), id="invitacion"),
        pytest.param(lambda: svc.add_member_by_email(1, 5, _CORREO, "member"), id="alta-directa"),
        # Emite un token y un correo nuevos.
        pytest.param(lambda: svc.resend_invitation(1, 5, 3), id="reenvio"),
    ],
)
def test_toda_alta_o_invitacion_cuenta_para_la_cuota_diaria(repo: _Repo, emitir: Any) -> None:
    repo.roles, repo.invitaciones = {1: "owner"}, svc.MAX_INVITACIONES_POR_DIA
    with pytest.raises(svc.OrganizationQuotaError):
        emitir()
    assert (repo.escrito, repo.invitados) == ([], [])


def test_la_ruta_de_alta_responde_429_si_se_alcanza_la_cuota(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.dependency_overrides, require_any_auth, lambda: {"user_id": 1})
    repo.creadas = svc.MAX_ORGANIZACIONES_CREADAS
    respuesta = TestClient(app).post("/api/v1/organizations", json={"name": "Equipo"})
    assert respuesta.status_code == 429
    assert f"máximo de {svc.MAX_ORGANIZACIONES_CREADAS}" in respuesta.json()["detail"]


# ── El correo de la invitación ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("nombre", "asunto", "en_la_frase"),
    [
        pytest.param("Cliente S.L.", "Cliente S.L.", "«Cliente S.L.»", id="corriente"),
        pytest.param("Equipo\r\n\tNorte\x07", "Equipo Norte", "«Equipo Norte»", id="varias-lineas"),
        pytest.param(
            "Equipo ejemplo.test/a", "una organización", "una organización", id="direccion-web"
        ),
    ],
)
def test_la_invitacion_nombra_a_la_organizacion_en_una_linea_y_sin_direcciones_web(
    monkeypatch: pytest.MonkeyPatch, nombre: str, asunto: str, en_la_frase: str
) -> None:
    buzon = Buzon()
    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", buzon)
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", "https://app.example")

    assert svc._send_invitation_email(_CORREO, nombre, "tok")

    [correo] = buzon.enviados
    assert correo["subject"] == f"Te han invitado a {asunto} en Outvey"
    frase = f"Te han invitado a unirte a {en_la_frase} en Outvey."
    assert correo["texto"].splitlines()[0] == frase
    assert frase in correo["html"]


# ── Lo que deja quien se va ──────────────────────────────────────────────────


class _Conexion:
    """Registra ``tabla → (sql, params)`` de cada UPDATE."""

    def __init__(self, rowcount: int) -> None:
        self.rowcount = rowcount
        self.escrito: dict[str, tuple[str, tuple[Any, ...]]] = {}

    def __enter__(self) -> _Conexion:
        return self

    def __exit__(self, *_a: object) -> bool:
        return False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Conexion:
        if sql.startswith("UPDATE"):
            self.escrito[sql.split()[1]] = (sql, params)
        return self

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return []


def test_salir_desactiva_webhooks_revoca_invitaciones_y_retira_el_perfil_compartido(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conexion = _Conexion(rowcount=1)
    monkeypatch.setattr(repos, "connect", lambda: conexion)

    assert repos.OrganizationRepository().salir(5, 42) is True

    assert list(conexion.escrito) == [
        "organization_memberships",
        "mcp_oauth_tokens",
        "api_keys",
        "webhooks",
        "organization_invitations",
        "user_profiles",
    ]
    webhooks, invitaciones, perfil = list(conexion.escrito.values())[3:]
    assert "created_by = %s" in webhooks[0]
    assert webhooks[1] == (42, 5, 5)
    assert "invited_by_user_id = %s" in invitaciones[0]
    assert "accepted_at IS NULL" in invitaciones[0]
    assert "visibility = 'private'" in perfil[0]
    assert perfil[1] == (5, 42)


def test_salir_sin_membresia_activa_no_toca_nada_mas(monkeypatch: pytest.MonkeyPatch) -> None:
    conexion = _Conexion(rowcount=0)
    monkeypatch.setattr(repos, "connect", lambda: conexion)
    assert repos.OrganizationRepository().salir(5, 42) is False
    assert list(conexion.escrito) == ["organization_memberships"]


# ── Los webhooks solo los gestionan owner y admin ────────────────────────────


@pytest.mark.parametrize("rol", ["member", "viewer", "owner", "admin"])
def test_el_escalon_de_rol_solo_deja_pasar_a_los_gestores(
    monkeypatch: pytest.MonkeyPatch, rol: str
) -> None:
    monkeypatch.setattr(tenancy, "resolve_organization", lambda *_a, **_k: (5, rol))
    monkeypatch.setattr(tenancy, "set_organization", lambda _id: None)

    def resolver(**kwargs: Any) -> Any:
        return asyncio.run(tenancy.resolve_organization_ctx({"user_id": 1}, 5, **kwargs))

    assert resolver()["organization_id"] == 5
    if rol in ("owner", "admin"):
        assert resolver(roles=rutas_webhooks._GESTORES)["organization_role"] == rol
        return
    with pytest.raises(HTTPException) as exc:
        resolver(roles=rutas_webhooks._GESTORES)
    assert exc.value.status_code == 403
    assert "admin" in exc.value.detail and "owner" in exc.value.detail


@pytest.mark.parametrize("rol", ["member", "viewer"])
def test_todas_las_rutas_de_webhooks_de_organizacion_exigen_gestor(
    monkeypatch: pytest.MonkeyPatch, rol: str
) -> None:
    """Recorre el router, así que una ruta nueva sin el escalón de rol también cae aquí."""
    # Las dos que no son de una organización: el catálogo y la vista de la instancia.
    ajenas = {"/webhooks/event-types", "/webhooks/global"}
    alta = {"name": "Slack", "url": "https://hooks.example.com/x", "event_types": ["*"]}
    monkeypatch.setattr(tenancy, "resolve_organization", lambda *_a, **_k: (5, rol))
    sesion = {"user_id": 1, "scopes": ["*"], "auth_method": "session"}
    monkeypatch.setitem(app.dependency_overrides, require_any_auth, lambda: sesion)
    cliente = TestClient(app)

    codigos: dict[str, int] = {}
    for ruta in rutas_webhooks.router.routes:
        if ruta.path in ajenas:
            continue
        (metodo,) = ruta.methods
        url = "/api/v1" + ruta.path.format(webhook_id=1, delivery_id=1)
        cuerpo = {"POST": alta, "PATCH": {"active": False}}.get(metodo)
        codigos[f"{metodo} {ruta.path}"] = cliente.request(metodo, url, json=cuerpo).status_code

    assert "POST /webhooks/{webhook_id}/rotate-secret" in codigos
    assert codigos == dict.fromkeys(codigos, 403)
