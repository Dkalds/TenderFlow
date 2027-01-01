"""Rutas de ``api/routes/admin_users.py`` y la auditoría de ``feature_flags``, sin BD."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from tests.usuarios import autenticado_como, principal_de_sesion

RUTA = "/api/v1/admin/users"

#: Lo que cierra una baja y cuántas credenciales dice haber cerrado cada función.
_CREDENCIALES = {
    "revoke_all_sessions": 2,
    "revoke_all_api_keys_for_user": 1,
    "revocar_tokens_mcp": 3,
}


@pytest.fixture()
def client() -> Iterator[TestClient]:
    recien_entrada = datetime.now(UTC).isoformat()
    with autenticado_como(principal_de_sesion(1, is_admin=True, authenticated_at=recien_entrada)):
        yield TestClient(app)


@pytest.fixture()
def cuenta() -> Iterator[MagicMock]:
    """Los nombres de ``admin_users`` que escriben, como hijos de un solo doble."""
    dobles = MagicMock(**{f"{nombre}.return_value": n for nombre, n in _CREDENCIALES.items()})
    dobles.get_user_by_id.side_effect = lambda user_id, **_: {
        "id": user_id,
        "email": f"u{user_id}@x.com",
        "is_admin": 0,
    }
    dobles.organizaciones_con_unico_owner.return_value = []
    nombres = (
        "get_user_by_id",
        "organizaciones_con_unico_owner",
        "deactivate_user",
        "reactivate_user",
        "anonymize_account",
        "set_admin",
        "log_event",
        *_CREDENCIALES,
    )
    with patch.multiple("api.routes.admin_users", **{n: getattr(dobles, n) for n in nombres}):
        yield dobles


def test_listar_exige_admin(client):
    with autenticado_como(principal_de_sesion(2)):
        assert client.get(RUTA).status_code == 403


def test_listar_devuelve_los_usuarios(client):
    usuario = {
        "id": 1,
        "email": "a@b.com",
        "display_name": "A",
        "is_admin": 1,
        "created_at": "2026-01-01",
        "deactivated_at": None,
        "last_access": None,
        "ultimo_uso": "2026-02-01",
        "oauth_provider": "google",
        "correo_suspendido": "queja",
    }
    with patch("api.routes.admin_users.list_users", return_value=[usuario]):
        resp = client.get(RUTA)
    assert resp.status_code == 200
    assert resp.json()[0]["email"] == "a@b.com"
    assert resp.json()[0]["correo_suspendido"] == "queja"
    assert resp.json()[0]["ultimo_uso"] == "2026-02-01"


def test_dar_de_baja_revoca_las_credenciales_y_se_audita(client, cuenta):
    resp = client.post(f"{RUTA}/5/deactivate", json={"action": "deactivate"})

    assert resp.status_code == 200
    assert resp.json()["action"] == "deactivate"
    cuenta.deactivate_user.assert_called_once_with(5)
    for revocar in _CREDENCIALES:
        getattr(cuenta, revocar).assert_called_once_with(5)
    # `audit_log.user_id` es la identidad del actor (ADR-030 §D): no puede ir NULL.
    assert cuenta.log_event.call_args.kwargs["user_id"] == 1
    assert cuenta.log_event.call_args.kwargs["detail"] == {
        "action": "deactivate",
        "sessions_revoked": 2,
        "api_keys_revoked": 1,
        "mcp_tokens_revoked": 3,
    }


def test_anonimizar_cierra_la_cuenta_antes_de_purgar_los_documentos(client, cuenta):
    def purgar(user_id: int) -> int:
        # El almacén puede tardar: para entonces, cuenta y credenciales cerradas.
        for cierre in ("anonymize_account", *_CREDENCIALES):
            getattr(cuenta, cierre).assert_called_once()
        return 2

    with patch("services.biblioteca.purgar_personal", side_effect=purgar):
        resp = client.post(f"{RUTA}/7/deactivate", json={"action": "anonymize"})

    assert resp.status_code == 200
    # Lo que el almacén no dejó borrar queda en la auditoría.
    assert cuenta.log_event.call_args.kwargs["detail"]["documentos_sin_borrar"] == 2
    # Con el correo aún presente: hace falta para el derecho al olvido.
    cuenta.anonymize_account.assert_called_once_with(7, "u7@x.com")
    for revocar in _CREDENCIALES:
        getattr(cuenta, revocar).assert_called_once_with(7)


def test_no_se_anonimiza_a_quien_dejaria_equipos_sin_propietario(client, cuenta):
    cuenta.organizaciones_con_unico_owner.return_value = ["Norte", "Sur"]

    resp = client.post(f"{RUTA}/7/deactivate", json={"action": "anonymize"})

    assert resp.status_code == 409
    assert "«Norte», «Sur»" in resp.json()["detail"]
    for accion in ("anonymize_account", "log_event", *_CREDENCIALES):
        getattr(cuenta, accion).assert_not_called()


def test_reactivar_no_revoca_credenciales(client, cuenta):
    resp = client.post(f"{RUTA}/9/deactivate", json={"action": "reactivate"})

    assert resp.status_code == 200
    cuenta.reactivate_user.assert_called_once_with(9)
    for revocar in _CREDENCIALES:
        getattr(cuenta, revocar).assert_not_called()


@pytest.mark.parametrize(
    ("is_admin", "revocaciones_mcp"), [(True, []), (False, [3])], ids=["ascender", "degradar"]
)
def test_cambiar_admin_se_audita_y_solo_degradar_revoca_los_tokens_mcp(
    client, cuenta, is_admin, revocaciones_mcp
):
    resp = client.put(f"{RUTA}/3/admin", json={"is_admin": is_admin})

    assert resp.status_code == 200
    cuenta.set_admin.assert_called_once_with(3, is_admin, granted_by="panel")
    assert [c.args[0] for c in cuenta.revocar_tokens_mcp.call_args_list] == revocaciones_mcp
    assert cuenta.log_event.call_args.kwargs["user_id"] == 1


def test_un_admin_no_se_da_de_baja_ni_se_degrada_a_si_mismo(client, cuenta):
    baja = client.post(f"{RUTA}/1/deactivate", json={"action": "deactivate"})
    degradacion = client.put(f"{RUTA}/1/admin", json={"is_admin": False})

    assert (baja.status_code, degradacion.status_code) == (400, 400)


def test_cambiar_una_flag_se_audita_con_el_id_del_admin(client):
    with (
        patch("api.routes.feature_flags.list_flags", return_value=[]),
        patch("api.routes.feature_flags.set_flag"),
        patch("api.routes.feature_flags.log_event") as auditar,
    ):
        resp = client.put("/api/v1/feature-flags", json={"flags": [{"flag": "x", "enabled": True}]})
    assert resp.status_code == 200
    assert auditar.call_args.kwargs["user_id"] == 1
