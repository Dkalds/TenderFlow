"""Tests para api/routes/security.py — CSP reports y leaked-key notifications.

La firma de GitHub se da por buena aquí; se verifica de verdad en
``tests/test_unit_security_leaked_key.py``.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest


class TestSecurityEndpoints:
    """Cover security.py uncovered lines."""

    @pytest.fixture(autouse=True)
    def _verified_github_request(self, monkeypatch):
        monkeypatch.setattr("api.routes.security._verify_github_signature", lambda *_args: None)

    @patch("services.security.store_csp_violation")
    @patch("api.routes.security.get_rate_limiter")
    def test_csp_report_success(self, mock_rl, mock_store, client):
        mock_rl.return_value.check.return_value = True
        body = {
            "csp-report": {
                "blocked-uri": "https://evil.com",
                "violated-directive": "script-src",
                "document-uri": "https://mysite.com",
                "source-file": "https://mysite.com/app.js",
            }
        }
        resp = client.post("/api/v1/security/csp-report", json=body)
        assert resp.status_code == 204
        mock_store.assert_called_once()

    @patch("services.security.store_csp_violation")
    @patch("api.routes.security.get_rate_limiter")
    def test_csp_report_rate_limited(self, mock_rl, mock_store, client):
        """Pasado el límite sigue respondiendo 204, pero no guarda nada."""
        mock_rl.return_value.check.return_value = False
        resp = client.post("/api/v1/security/csp-report", json={"csp-report": {}})
        assert resp.status_code == 204
        mock_store.assert_not_called()

    @patch("api.auth.revoke_api_key", return_value=True)
    @patch("api.auth.hash_api_key", return_value="hashed123")
    def test_leaked_key_notification(self, mock_hash, mock_revoke, client):
        tokens = [{"token": "lic_leaked123", "type": "lic_token", "url": "https://github.com/repo"}]
        resp = client.post("/api/v1/security/leaked-key", json=tokens)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["label"] == "true_positive"
        mock_hash.assert_called_once_with("lic_leaked123")
        mock_revoke.assert_called_once_with("hashed123")

    @patch("api.auth.revoke_api_key", return_value=False)
    @patch("api.auth.hash_api_key", return_value="hashed123")
    def test_leaked_key_false_positive(self, mock_hash, mock_revoke, client):
        tokens = [{"token": "lic_unknown", "type": "lic_token", "url": ""}]
        resp = client.post("/api/v1/security/leaked-key", json=tokens)
        assert resp.status_code == 200
        assert resp.json()[0]["label"] == "false_positive"

    def test_leaked_key_invalid_json(self, client):
        resp = client.post(
            "/api/v1/security/leaked-key",
            content=b"not json",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 400

    def test_leaked_key_empty_token_skipped(self, client):
        tokens = [{"token": "", "type": "x", "url": ""}]
        resp = client.post("/api/v1/security/leaked-key", json=tokens)
        assert resp.status_code == 200
        assert resp.json() == []
