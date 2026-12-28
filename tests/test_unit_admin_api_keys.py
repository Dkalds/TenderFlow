"""Contrato de ``/admin/api-keys`` sin base de datos.

El recorrido contra Postgres está en ``tests/test_admin_api_keys_route.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from tests.usuarios import autenticado_como, principal_de_sesion

_CON_DUENO = {
    "id": 10,
    "name": "integración CRM",
    "prefix": "abcdefgh",
    "tier": "free",
    "scopes": "data:read",
    "user_id": 5,
    "owner_email": "ana@example.test",
    "owner_name": "Ana",
    "owner_deactivated": False,
    "organization_id": None,
    "created_at": "2026-10-01T10:00:00+00:00",
    "expires_at": "2026-12-30T10:00:00+00:00",
    "last_used": "2026-10-20T08:00:00+00:00",
    "is_active": 1,
    "estado": "activa",
}
_SIN_DUENO = _CON_DUENO | dict.fromkeys(
    ("prefix", "user_id", "owner_email", "owner_name", "expires_at", "last_used")
)
_RESUMEN = {"total": 4, "activas": 2, "activas_sin_dueno": 1, "activas_sin_caducidad": 1}


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with autenticado_como(principal_de_sesion(1, is_admin=True)):
        yield TestClient(app)


def test_listar_devuelve_dueno_y_resumen_sin_secretos(client):
    with (
        patch(
            "api.routes.admin_api_keys._repo.list_all", return_value=[_CON_DUENO, _SIN_DUENO]
        ) as listar,
        patch("api.routes.admin_api_keys._repo.resumen_instancia", return_value=_RESUMEN),
    ):
        resp = client.get("/api/v1/admin/api-keys", params={"limit": 2})

    assert resp.status_code == 200
    listar.assert_called_once_with(limit=2)
    cuerpo = resp.json()
    assert cuerpo["resumen"] == _RESUMEN
    # 4 en la tabla, 2 en la página: la UI tiene que poder decirlo.
    assert cuerpo["truncado"] is True
    con_dueno, sin_dueno = cuerpo["items"]
    assert con_dueno["owner_email"] == "ana@example.test"
    assert con_dueno["estado"] == "activa"
    assert sin_dueno["user_id"] is None
    assert sin_dueno["expires_at"] is None
    for item in cuerpo["items"]:
        assert not {"key_hash", "api_key", "token", "is_active"} & item.keys()


def test_revocar_audita_con_el_id_del_admin(client):
    with (
        patch(
            "api.routes.admin_api_keys._repo.revoke_by_id",
            return_value={"id": 3, "name": "legacy", "user_id": None},
        ) as revocar,
        patch("api.routes.admin_api_keys.log_event") as auditar,
    ):
        resp = client.delete("/api/v1/admin/api-keys/3")

    assert resp.status_code == 200
    assert resp.json() == {"id": 3, "name": "legacy", "user_id": None, "estado": "revocada"}
    revocar.assert_called_once_with(3)
    kwargs = auditar.call_args.kwargs
    assert kwargs["event_type"] == "api_key.revoked"
    assert kwargs["user_id"] == 1
    assert kwargs["resource"] == "api_key:3"
    assert kwargs["detail"]["origen"] == "administracion"


def test_revocar_inexistente_es_404_y_no_audita(client):
    with (
        patch("api.routes.admin_api_keys._repo.revoke_by_id", return_value=None),
        patch("api.routes.admin_api_keys.log_event") as auditar,
    ):
        resp = client.delete("/api/v1/admin/api-keys/999")

    assert resp.status_code == 404
    auditar.assert_not_called()


def test_listar_y_revocar_exigen_admin(client):
    with (
        autenticado_como(principal_de_sesion(2)),
        patch("api.routes.admin_api_keys._repo.revoke_by_id") as revocar,
    ):
        assert client.get("/api/v1/admin/api-keys").status_code == 403
        assert client.delete("/api/v1/admin/api-keys/3").status_code == 403
    revocar.assert_not_called()
