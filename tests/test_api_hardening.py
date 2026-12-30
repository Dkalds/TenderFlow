"""Tests para las mejoras de hardening: request size limits, cursor validation,
input validation."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

# Fixtures api_db, api_key, auth se heredan de conftest.py


# ---------------------------------------------------------------------------
# Override: este módulo necesita raise_server_exceptions=False
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(api_db):
    from api.app import app

    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Request size limit
# ---------------------------------------------------------------------------


class TestRequestSizeLimit:
    """La API debe rechazar requests con Content-Length > 1 MB."""

    def test_oversized_content_length_rejected(self, client, auth):
        headers = {**auth, "Content-Length": str(2 * 1024 * 1024)}
        resp = client.post(
            "/api/v1/licitaciones/search",
            content=b'{"q": "x"}',
            headers=headers,
        )
        assert resp.status_code == 413
        assert "grande" in resp.json()["detail"].lower() or "1 MB" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Cursor validation
# ---------------------------------------------------------------------------


class TestCursorValidation:
    """El cursor de paginación valida su longitud (el formato, en ``test_api.py``)."""

    def test_oversized_cursor_rejected(self, client, auth):
        cursor = base64.urlsafe_b64encode(b"x" * 1024).decode()
        resp = client.get(
            "/api/v1/licitaciones/cursor",
            params={"cursor": cursor},
            headers=auth,
        )
        assert resp.status_code == 400
        assert "largo" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Query parameter validation (max_length)
# ---------------------------------------------------------------------------


class TestQueryValidation:
    """El parámetro q debe respetar max_length=200."""

    def test_oversized_query_rejected_get(self, client, auth):
        long_q = "x" * 201
        resp = client.get(
            "/api/v1/licitaciones",
            params={"q": long_q},
            headers=auth,
        )
        assert resp.status_code == 422

    def test_oversized_query_rejected_post(self, client, auth):
        long_q = "x" * 201
        resp = client.post(
            "/api/v1/licitaciones/search",
            json={"q": long_q},
            headers=auth,
        )
        assert resp.status_code == 422

    def test_max_length_query_accepted(self, client, auth):
        q_200 = "x" * 200
        resp = client.get(
            "/api/v1/licitaciones",
            params={"q": q_200},
            headers=auth,
        )
        assert resp.status_code == 200
