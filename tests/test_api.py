"""Tests para la API REST FastAPI."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

# Fixtures api_db, api_key, client, auth se heredan de conftest.py


# ---------------------------------------------------------------------------
# Tests /api/v1/health
# ---------------------------------------------------------------------------


class TestHealthEndpoint:
    def test_health_sin_api_key_responde_su_forma_y_la_bd_ok(self, client):
        """Health no debe pedir API Key."""
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert {"status", "db", "timestamp"} <= data.keys()
        assert data["db"] == "ok"


# ---------------------------------------------------------------------------
# Tests autenticación
# ---------------------------------------------------------------------------


class TestApiKeyAuth:
    def test_wrong_key_returns_401(self, client):
        resp = client.get("/api/v1/licitaciones", headers={"X-API-Key": "wrong-key"})
        assert resp.status_code == 401

    def test_valid_key_returns_200(self, client, api_key):
        resp = client.get("/api/v1/licitaciones", headers={"X-API-Key": api_key})
        assert resp.status_code == 200

    def test_revoked_key_returns_401(self, client, api_key):
        from api.auth import hash_api_key, revoke_api_key

        key_hash = hash_api_key(api_key)
        revoke_api_key(key_hash)

        resp = client.get("/api/v1/licitaciones", headers={"X-API-Key": api_key})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Tests /api/v1/licitaciones
# ---------------------------------------------------------------------------


@pytest.fixture()
def seeded_client(api_db, api_key, monkeypatch):
    """Client con datos de prueba en la DB."""
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, descripcion, organo_contratacion, importe, estado, "
            " fecha_publicacion, ccaa, cpv, url, tecnologia, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [
                "LIC-001",
                "Sistema SAP ERP para AEAT",
                "Implantación SAP S/4HANA",
                "AEAT",
                500000.0,
                "PUB",
                "2025-01-15",
                "Madrid",
                "72000000",
                "https://example.com/lic/001",
                "SAP",
                "2025-01-01",
            ],
        )
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, organo_contratacion, importe, estado, "
            " fecha_publicacion, ccaa, tecnologia, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [
                "LIC-002",
                "Mantenimiento SAP Barcelona",
                "Diputació Barcelona",
                120000.0,
                "EV",
                "2025-02-10",
                "Cataluña",
                "SAP",
                "2025-02-01",
            ],
        )
        c.commit()

    from api.app import app

    client = TestClient(app, raise_server_exceptions=True)
    client._api_key = api_key  # type: ignore[attr-defined]
    return client


class TestLicitacionesEndpoint:
    def _auth(self, client):
        return {"X-API-Key": client._api_key}

    def test_list_returns_items(self, seeded_client):
        resp = seeded_client.get("/api/v1/licitaciones", headers=self._auth(seeded_client))
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 2
        assert len(data["items"]) >= 2

    def test_list_pagination_fields(self, seeded_client):
        data = seeded_client.get(
            "/api/v1/licitaciones?limit=1&offset=0", headers=self._auth(seeded_client)
        ).json()
        assert data["limit"] == 1
        assert data["offset"] == 0
        assert len(data["items"]) == 1

    def test_filter_by_ccaa(self, seeded_client):
        data = seeded_client.get(
            "/api/v1/licitaciones?ccaa=Cataluña", headers=self._auth(seeded_client)
        ).json()
        assert data["total"] == 1
        assert data["items"][0]["id_externo"] == "LIC-002"

    def test_filter_by_q(self, seeded_client):
        data = seeded_client.get(
            "/api/v1/licitaciones?q=AEAT", headers=self._auth(seeded_client)
        ).json()
        assert data["total"] == 1
        assert [i["id_externo"] for i in data["items"]] == ["LIC-001"]

    def test_filter_by_estado(self, seeded_client):
        data = seeded_client.get(
            "/api/v1/licitaciones?estado=PUB", headers=self._auth(seeded_client)
        ).json()
        assert data["total"] == 1
        assert [(i["id_externo"], i["estado"]) for i in data["items"]] == [("LIC-001", "PUB")]

    def test_get_detail_ok(self, seeded_client):
        resp = seeded_client.get("/api/v1/licitaciones/LIC-001", headers=self._auth(seeded_client))
        assert resp.status_code == 200
        assert resp.json()["id_externo"] == "LIC-001"


# ---------------------------------------------------------------------------
# Tests paginación por cursor (T2)
# ---------------------------------------------------------------------------


class TestCursorPagination:
    def _auth(self, client):
        return {"X-API-Key": client._api_key}

    def test_cursor_round_trip(self, seeded_client):
        """Dos páginas con cursor cubren todos los ítems sin duplicados."""
        first = seeded_client.get(
            "/api/v1/licitaciones/cursor?limit=1",
            headers=self._auth(seeded_client),
        ).json()
        assert first["limit"] == 1
        assert first["has_more"] is True
        assert first["next_cursor"] is not None

        second = seeded_client.get(
            f"/api/v1/licitaciones/cursor?limit=1&cursor={first['next_cursor']}",
            headers=self._auth(seeded_client),
        ).json()
        assert sorted(i["id_externo"] for i in first["items"] + second["items"]) == [
            "LIC-001",
            "LIC-002",
        ]
        # La última página no deja un cursor colgando.
        assert second["has_more"] is False
        assert second["next_cursor"] is None

    def test_malformed_cursor_returns_400(self, seeded_client):
        """Cursor inválido devuelve 400."""
        resp = seeded_client.get(
            "/api/v1/licitaciones/cursor?cursor=!!!not-valid-base64!!!",
            headers=self._auth(seeded_client),
        )
        assert resp.status_code == 400

    def test_empty_result_no_next_cursor(self, seeded_client):
        """Un filtro que no devuelve resultados debe tener next_cursor=null."""
        resp = seeded_client.get(
            "/api/v1/licitaciones/cursor?tecnologia=NONEXISTENT",
            headers=self._auth(seeded_client),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["next_cursor"] is None
        assert data["has_more"] is False


# ---------------------------------------------------------------------------
# Tests expiración de API key (T3)
# ---------------------------------------------------------------------------


class TestApiKeyExpiration:
    def test_expired_key_returns_401(self, client, api_db):
        """Una API key con expires_at en el pasado devuelve 401."""
        from api.auth import hash_api_key
        from db.connection import close_pool
        from db.database import connect
        from tests.claves import clave_de_prueba

        raw = clave_de_prueba("expiring-key")
        key_hash = hash_api_key(raw)

        # Forzar expires_at al pasado
        past = "2020-01-01T00:00:00+00:00"
        with connect() as c:
            c.execute(
                "UPDATE api_keys SET expires_at = %s WHERE key_hash = %s",
                (past, key_hash),
            )
        # Force a fresh connection so the ASGI thread reads the committed UPDATE
        # instead of a stale thread-local snapshot (SQLite _local.conn isolation).
        close_pool()

        resp = client.get("/api/v1/licitaciones", headers={"X-API-Key": raw})
        assert resp.status_code == 401

    def test_future_expiry_is_valid(self, client, api_db):
        """Una API key con expires_at en el futuro es válida."""
        from api.auth import hash_api_key
        from db.database import connect
        from tests.claves import clave_de_prueba

        raw = clave_de_prueba("future-key")
        key_hash = hash_api_key(raw)

        future = "2099-12-31T23:59:59+00:00"
        with connect() as c:
            c.execute(
                "UPDATE api_keys SET expires_at = %s WHERE key_hash = %s",
                (future, key_hash),
            )

        resp = client.get("/api/v1/licitaciones", headers={"X-API-Key": raw})
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Tests /api/v1/adjudicaciones
# ---------------------------------------------------------------------------


class TestAdjudicacionesEndpoint:
    def _auth(self, api_key):
        return {"X-API-Key": api_key}

    def test_list_empty_ok(self, client, api_key):
        resp = client.get("/api/v1/adjudicaciones", headers=self._auth(api_key))
        assert resp.status_code == 200
        data = resp.json()
        assert "total" in data
        assert "items" in data

    def test_list_no_auth(self, client):
        resp = client.get("/api/v1/adjudicaciones")
        assert resp.status_code == 401
