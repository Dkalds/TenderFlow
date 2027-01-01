"""``/admin/solicitudes-acceso`` sin BD: la cola guarda datos de contacto de terceros."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from db.access_grants import normalize_grant
from shared.concesiones_acceso import validar_concesion
from tests.usuarios import administrador_recien_entrado, autenticado_como, principal_de_sesion

RUTA = "/api/v1/admin/solicitudes-acceso"
_CONCEDER = {"estado": "atendida", "conceder": "email", "notificar": True}

_SOLICITUD = {
    "id": 7,
    "email": "ana@empresa.example",
    "empresa": "Empresa SL",
    "mensaje": None,
    "origen": "landing",
    "estado": "pendiente",
    "created_at": None,
}
_GRANT = {
    "id": 11,
    "kind": "email",
    "value": "ana@empresa.example",
    "active": True,
    "granted_by": 1,
    "created_at": "2026-09-01T00:00:00+00:00",
    "updated_at": "2026-09-01T00:00:00+00:00",
    "revoked_at": None,
}

_DOBLADAS = (
    "listar_solicitudes",
    "actualizar_estado",
    "grant_access",
    "get_access_grant",
    "invitados_sin_entrar",
    "grant_access_request",
    "list_access_grants",
    "revoke_access",
    "notificar_acceso_concedido",
    "log_event",
)


@pytest.fixture(autouse=True)
def rutas() -> Iterator[MagicMock]:
    """Lo que la ruta lee y escribe, como hijos de un solo doble."""
    dobles = MagicMock()
    with patch.multiple(
        "api.routes.admin_solicitudes", **{nombre: getattr(dobles, nombre) for nombre in _DOBLADAS}
    ):
        yield dobles


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with autenticado_como(administrador_recien_entrado(1)):
        yield TestClient(app)


# ── Quién llega ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("sesion", [None, principal_de_sesion(2)], ids=["anonimo", "no_admin"])
@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("GET", RUTA, None),
        ("PATCH", f"{RUTA}/7", _CONCEDER),
        ("GET", f"{RUTA}/grants", None),
        ("DELETE", f"{RUTA}/grants/11", None),
        ("POST", f"{RUTA}/grants", {"kind": "email", "value": "ana@empresa.example"}),
        ("POST", f"{RUTA}/grants/11/aviso", None),
        ("GET", f"{RUTA}/invitados", None),
    ],
)
def test_solo_un_administrador_llega_a_la_cola_y_a_las_concesiones(
    rutas, sesion, metodo, ruta, cuerpo
):
    cliente = TestClient(app)
    if sesion is None:
        resp = cliente.request(metodo, ruta, json=cuerpo)
    else:
        with autenticado_como(sesion):
            resp = cliente.request(metodo, ruta, json=cuerpo)

    assert resp.status_code == (401 if sesion is None else 403), resp.text
    assert rutas.mock_calls == []


@pytest.mark.parametrize(
    "credencial",
    [{"auth_method": "api_key"}, {"authenticated_at": "2026-09-01T00:00:00+00:00"}],
    ids=["clave", "sesion_antigua"],
)
@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("PATCH", f"{RUTA}/7", _CONCEDER),
        ("POST", f"{RUTA}/grants", {"kind": "domain", "value": "empresa.example"}),
    ],
)
def test_dar_acceso_pide_un_administrador_que_acaba_de_entrar(
    rutas, credencial, metodo, ruta, cuerpo
):
    with autenticado_como({**administrador_recien_entrado(1), **credencial}):
        resp = TestClient(app).request(metodo, ruta, json=cuerpo)

    assert resp.status_code == 403, resp.text
    assert rutas.mock_calls == []


def test_con_una_clave_se_lee_la_cola_y_se_retira_un_acceso(rutas):
    rutas.listar_solicitudes.return_value = [_SOLICITUD]
    rutas.revoke_access.return_value = {**_GRANT, "active": False}
    with autenticado_como({**administrador_recien_entrado(1), "auth_method": "api_key"}):
        cliente = TestClient(app)
        assert cliente.get(RUTA).status_code == 200
        assert cliente.delete(f"{RUTA}/grants/11").status_code == 200


# ── La cola ─────────────────────────────────────────────────────────────────


def test_listar_devuelve_la_cola_y_pasa_los_filtros(client, rutas):
    rutas.listar_solicitudes.return_value = [_SOLICITUD]

    resp = client.get(RUTA, params={"estado": "pendiente", "limit": 5})

    assert resp.status_code == 200
    [fila] = resp.json()
    assert fila["email"] == "ana@empresa.example"
    assert fila["estado"] == "pendiente"
    assert rutas.listar_solicitudes.call_args.kwargs == {"estado": "pendiente", "limit": 5}


def test_un_estado_inventado_no_llega_a_la_consulta(client, rutas):
    assert client.get(RUTA, params={"estado": "borrada"}).status_code == 422
    assert client.patch(f"{RUTA}/7", json={"estado": "aprobada"}).status_code == 422
    assert rutas.mock_calls == []


@pytest.mark.parametrize("estado", ["atendida", "descartada"])
def test_cambiar_el_estado_se_audita_con_el_id_del_admin(client, rutas, estado):
    """``audit_log.user_id`` es la identidad del actor (ADR-030 §D): no puede ir NULL."""
    resp = client.patch(f"{RUTA}/7", json={"estado": estado})

    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    rutas.actualizar_estado.assert_called_once_with(7, estado)
    rutas.log_event.assert_called_once_with(
        event_type="solicitud_acceso.estado",
        actor="1",
        user_id=1,
        resource="solicitud_acceso:7",
        detail=estado,
    )


def test_una_solicitud_inexistente_da_404_y_no_se_audita(client, rutas):
    rutas.actualizar_estado.return_value = False

    assert client.patch(f"{RUTA}/999", json={"estado": "atendida"}).status_code == 404
    rutas.log_event.assert_not_called()


# ── Conceder desde la cola ──────────────────────────────────────────────────


def test_conceder_pasa_el_actor_y_no_audita_por_su_cuenta(client, rutas):
    """La auditoría va en la transacción de la concesión (ADR-039): la fija
    ``tests/test_access_grants_integration.py``."""
    rutas.grant_access_request.return_value = {
        "grant": _GRANT,
        "email": "ana@empresa.example",
        "previous_state": "pendiente",
    }
    rutas.notificar_acceso_concedido.return_value = True

    resp = client.patch(f"{RUTA}/7", json=_CONCEDER)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "ok", "notificado": True, "grant_id": 11}
    rutas.grant_access_request.assert_called_once_with(7, "email", granted_by=1)
    rutas.log_event.assert_not_called()


@pytest.mark.parametrize(
    ("rechaza", "motivo"),
    [
        pytest.param(
            lambda kind: validar_concesion(kind, "gmail.com"),
            ("gmail.com", "email"),
            id="correo_publico",
        ),
        pytest.param(
            lambda kind: normalize_grant(kind, "localhost"), ("dominio",), id="sin_dominio"
        ),
    ],
)
def test_una_concesion_invalida_es_422_con_su_motivo_y_no_avisa(
    client, rutas, rechaza: Callable[[str], Any], motivo: tuple[str, ...]
):
    """La regla de verdad, lanzada donde la lanza la BD: antes de escribir."""
    rutas.grant_access_request.side_effect = lambda _id, kind, *, granted_by: rechaza(kind)

    resp = client.patch(f"{RUTA}/7", json={**_CONCEDER, "conceder": "domain"})

    assert resp.status_code == 422, resp.text
    detalle = resp.json()["detail"].lower()
    assert [palabra for palabra in motivo if palabra not in detalle] == []
    rutas.log_event.assert_not_called()
    rutas.notificar_acceso_concedido.assert_not_called()


def test_el_aviso_comprueba_el_acceso_con_la_funcion_del_callback():
    """Con una copia propia, «ya tienes acceso» podría salir para quien el login rechaza."""
    from api.routes import admin_solicitudes
    from api.routes.auth import oauth

    assert admin_solicitudes._oauth_access_allowed is oauth._oauth_access_allowed


# ── Las concesiones ─────────────────────────────────────────────────────────


def test_el_listado_pasa_include_inactive_y_devuelve_quien_concedio(client, rutas):
    rutas.list_access_grants.return_value = [
        {**_GRANT, "granted_by_name": "Admin 242"},
        {
            **_GRANT,
            "id": 12,
            "active": False,
            "granted_by": None,
            "granted_by_name": None,
            "revoked_at": "2026-09-02T00:00:00+00:00",
        },
    ]

    resp = client.get(f"{RUTA}/grants?include_inactive=true")

    assert resp.status_code == 200, resp.text
    rutas.list_access_grants.assert_called_once_with(include_inactive=True)
    viva, revocada = resp.json()
    assert viva["granted_by_name"] == "Admin 242"
    assert revocada["granted_by_name"] is None
    assert revocada["revoked_at"] is not None


def test_revoca_y_pasa_quien_revoca(client, rutas):
    """Revocar y auditar van en una transacción dentro de ``revoke_access``."""
    rutas.revoke_access.return_value = {
        **_GRANT,
        "active": False,
        "revoked_at": "2026-09-01T00:01:00+00:00",
    }

    resp = client.delete(f"{RUTA}/grants/11")

    assert resp.status_code == 200, resp.text
    assert resp.json()["active"] is False
    rutas.revoke_access.assert_called_once_with(11, revoked_by=1)
    rutas.log_event.assert_not_called()


def test_revocar_lo_que_no_existe_o_ya_estaba_revocado_no_se_audita(client, rutas):
    rutas.revoke_access.return_value = None

    assert client.delete(f"{RUTA}/grants/999").status_code == 404
    rutas.log_event.assert_not_called()
