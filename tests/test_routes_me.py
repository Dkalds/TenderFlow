"""Tests para api/routes/me.py — export de datos GDPR, keys y logout-all."""

from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import patch

from db.sessions import create_session, list_active_sessions
from tests.claves import clave_de_prueba, dueno_de_prueba


class TestMeEndpoints:
    """Lo que hace una clave de API; con sesión, en ``test_routes_me_dual_auth.py``."""

    def test_export_con_clave_de_api_lleva_los_datos_de_su_dueno(self, client, auth):
        resp = client.get("/api/v1/me/data", headers=auth)
        assert resp.status_code == 200, resp.text
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            assert json.loads(zf.read("metadata.json"))["auth_method"] == "api_key"
            assert [k["name"] for k in json.loads(zf.read("api_keys.json"))] == ["test-key"]

    def test_logout_all_con_clave_de_api_cierra_las_sesiones_de_su_dueno(self, client, api_db):
        dueno, ajeno = dueno_de_prueba(), dueno_de_prueba()
        for user_id in (dueno, dueno, ajeno):
            create_session(user_id)
        clave = clave_de_prueba("logout", scopes="*", user_id=dueno)

        resp = client.post("/api/v1/auth/logout-all", headers={"X-API-Key": clave})

        assert resp.status_code == 200, resp.text
        assert resp.json()["sessions_revoked"] == 2
        assert list_active_sessions(dueno) == []
        assert len(list_active_sessions(ajeno)) == 1

    @patch("api.routes.me._key_repo")
    def test_list_my_keys(self, mock_repo, client, auth):
        mock_repo.get_all_for_user.return_value = [{"id": 1, "prefix": "abc"}]
        resp = client.get("/api/v1/me/keys", headers=auth)
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    @patch("api.routes.me.create_api_key")
    def test_rotate_my_key_rejects_api_key(self, mock_create, client, auth):
        """Rotar exige step-up de sesión: una API key ya no puede acuñar otra.

        Antes bastaba con el scope ``api_keys:rotate``, así que una key filtrada
        se rotaba sola y revocar la original no mataba a la rotada. El camino
        feliz (sesión reciente + ``key_id`` propio) vive en
        ``tests/test_unit_security_review_identity.py``.
        """
        resp = client.post("/api/v1/me/keys/rotate?key_id=1", headers=auth)
        assert resp.status_code == 403
        mock_create.assert_not_called()
