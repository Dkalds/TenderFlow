"""``/api/v1/me`` (datos, borrado y claves) y ``/auth/logout-all``, con sesión y con clave de API."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from api.routes.me import _user_key
from api.routes.watchlist_rules import _user_id as _watchlist_rules_user_id
from db.access_grants import is_access_granted
from db.database import connect
from db.sessions import create_session, list_active_sessions
from services.watchlist_rules import WatchlistRule, create_rule, list_rules
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.concesiones import conceder
from tests.recorridos import exigir, maquina
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

EMAIL = "session-user@test.com"


def _con_sesion(user_id: int):
    """Una sesión recién abierta por ``EMAIL``."""
    ahora = datetime.now(UTC).isoformat()
    return autenticado_como(principal_de_sesion(user_id, email=EMAIL, authenticated_at=ahora))


@pytest.fixture()
def con_regla(api_db) -> int:
    """``user_id`` de una cuenta con una regla de watchlist."""
    user_id = crear_usuario(EMAIL)
    create_rule(user_id, WatchlistRule(keyword="SAP", frequency="daily"))
    return user_id


def test_me_y_watchlist_rules_identifican_al_mismo_usuario():
    """Las reglas van por ``user_id``; me.py deriva la clave heredada para lo que aún la usa."""
    ctx = principal_de_sesion(7, email=EMAIL)
    assert _watchlist_rules_user_id(ctx) == 7
    # sha256(EMAIL)[:16]: la clave con la que se guardaron las filas antiguas, fija
    # aunque cambie cómo se deriva.
    assert _user_key(ctx) == "a36aef12778d6211"  # pragma: allowlist secret


def test_export_con_sesion_es_un_zip_con_las_reglas_del_usuario(client, con_regla):
    with _con_sesion(con_regla):
        resp = client.get("/api/v1/me/data")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert [r["keyword"] for r in json.loads(zf.read("watchlist_rules.json"))] == ["SAP"]


def test_export_con_sesion_saca_las_claves_del_usuario(client):
    with (
        _con_sesion(99),
        patch("api.routes.me._key_repo.get_all_for_user", return_value=[{"name": "k"}]) as claves,
    ):
        resp = client.get("/api/v1/me/data")
    assert resp.status_code == 200, resp.text
    claves.assert_called_once_with(99)


def test_export_con_clave_de_api_lleva_los_datos_de_su_dueno(client, auth):
    resp = client.get("/api/v1/me/data", headers=auth)
    assert resp.status_code == 200, resp.text
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert json.loads(zf.read("metadata.json"))["auth_method"] == "api_key"
    assert [k["name"] for k in json.loads(zf.read("api_keys.json"))] == ["test-key"]


def test_borrar_la_cuenta_con_sesion_la_anonimiza_y_revoca_todo(client):
    with (
        _con_sesion(42),
        patch("db.users.anonymize_user") as anonimizar,
        patch("api.routes.me.revoke_all_sessions", return_value=2) as sesiones,
        patch("api.routes.me.revoke_all_api_keys_for_user", return_value=1) as claves,
        patch("api.routes.me.revocar_tokens_mcp", return_value=1) as tokens_mcp,
    ):
        exigir(client.request("DELETE", "/api/v1/me", json={"confirmation": "DELETE"}))
    anonimizar.assert_called_once_with(42)
    sesiones.assert_called_once_with(42)
    claves.assert_called_once_with(42)
    tokens_mcp.assert_called_once_with(42)


def test_borrar_la_cuenta_con_sesion_borra_sus_reglas(client, con_regla):
    assert len(list_rules(con_regla)) == 1
    with _con_sesion(con_regla):
        exigir(client.request("DELETE", "/api/v1/me", json={"confirmation": "DELETE"}))
    assert list_rules(con_regla) == []


def test_borrar_la_cuenta_no_depende_de_que_se_pueda_auditar(client, con_regla):
    conceder("email", EMAIL)
    create_session(con_regla)
    clave_de_prueba("suya", user_id=con_regla)
    with connect() as c:
        c.execute("DELETE FROM audit_chain_state")

    with _con_sesion(con_regla):
        exigir(client.request("DELETE", "/api/v1/me", json={"confirmation": "DELETE"}))

    assert not is_access_granted(EMAIL)
    assert list_active_sessions(con_regla) == []
    with connect() as c:
        assert c.execute(
            "SELECT email, deactivated_at IS NOT NULL FROM users WHERE id = %s", (con_regla,)
        ).fetchone()[:] == (None, True)
        assert not c.execute(
            "SELECT 1 FROM api_keys WHERE user_id = %s AND is_active = 1", (con_regla,)
        ).fetchone()


def test_una_clave_de_api_no_puede_borrar_la_cuenta_ni_confirmandolo(client, auth):
    """Una credencial de automatización no puede borrar una cuenta humana."""
    with (
        patch("db.users.anonymize_user") as anonimizar,
        patch("api.routes.me.revoke_all_sessions") as sesiones,
        patch("api.routes.me.revoke_all_api_keys_for_user") as claves,
        patch("api.routes.me.anonymize_user_data") as datos,
    ):
        resp = client.request("DELETE", "/api/v1/me", headers=auth, json={"confirmation": "DELETE"})
    assert resp.status_code == 403, resp.text
    anonimizar.assert_not_called()
    sesiones.assert_not_called()
    claves.assert_not_called()
    datos.assert_not_called()


def test_una_clave_de_api_no_puede_rotar_claves(client, auth):
    """Una clave filtrada no puede acuñar otra que sobreviva a su revocación."""
    with patch("api.routes.me.create_api_key") as crear:
        resp = client.post("/api/v1/me/keys/rotate?key_id=1", headers=auth)
    assert resp.status_code == 403, resp.text
    crear.assert_not_called()


def test_una_clave_de_api_lista_las_de_su_dueno(client, auth):
    listado = exigir(client.get("/api/v1/me/keys", headers=auth))
    assert [c["name"] for c in listado["items"]] == ["test-key"]


def test_logout_all_con_sesion_cierra_lo_suyo_y_los_tokens_mcp(client):
    with (
        _con_sesion(11),
        patch("api.routes.me.revoke_all_sessions", return_value=3) as sesiones,
        patch("api.routes.me.revocar_tokens_mcp", return_value=2) as tokens_mcp,
    ):
        cuerpo = exigir(client.post("/api/v1/auth/logout-all"))
    assert cuerpo["sessions_revoked"] == 3
    sesiones.assert_called_once_with(11)
    tokens_mcp.assert_called_once_with(11)


def test_logout_all_con_clave_de_api_cierra_las_sesiones_de_su_dueno(client):
    dueno, ajeno = dueno_de_prueba(), dueno_de_prueba()
    for user_id in (dueno, dueno, ajeno):
        create_session(user_id)
    integracion = maquina(clave_de_prueba("logout", scopes="*", user_id=dueno))

    assert exigir(integracion.post("/api/v1/auth/logout-all"))["sessions_revoked"] == 2
    assert list_active_sessions(dueno) == []
    assert len(list_active_sessions(ajeno)) == 1
