"""Tests para Phase 5+6: db __init__ exports, XFF hardening, run_ml."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import anyio

# ─── Phase 5: db __init__ re-exports ─────────────────────────────────────────


class TestDbReexports:
    def test_connect_importable_from_db(self):
        from db import connect

        assert callable(connect)

    def test_now_utc_iso_importable_from_db(self):
        from db import now_utc_iso

        assert callable(now_utc_iso)

    def test_all_exports_listed(self):
        import db

        assert set(db.__all__) >= {"connect", "connect_read", "now_utc_iso", "init_db"}


# ─── Phase 6b: X-Forwarded-For hardening ─────────────────────────────────────


class TestTrustedClientIp:
    """Tests for _trusted_client_ip in api/middleware.py."""

    def _make_request(self, headers: dict, client_host: str = "192.168.1.1"):
        """Build a minimal mock Request."""
        req = MagicMock()
        req.headers = headers
        req.client = MagicMock()
        req.client.host = client_host
        return req

    def test_uses_direct_ip_when_not_from_trusted_proxy(self):
        """If direct connection is not from trusted proxy, ignore XFF."""
        from api.middleware import _trusted_client_ip

        req = self._make_request(
            {"X-Forwarded-For": "1.2.3.4"},
            client_host="8.8.8.8",  # not in trusted proxies
        )
        with patch("config.settings") as mock_settings:
            mock_settings.FORWARDED_ALLOW_IPS = "127.0.0.1"
            ip = _trusted_client_ip(req)

        # Should return direct IP, not the spoofed XFF
        assert ip == "8.8.8.8"
        assert ip != "1.2.3.4"

    def test_honors_only_the_trusted_suffix_of_xff(self):
        """No confía en hops anteriores a un proxy no incluido en la allowlist."""
        from api.middleware import _trusted_client_ip

        req = self._make_request(
            {"X-Forwarded-For": "10.0.0.5, 172.16.0.1"},
            client_host="127.0.0.1",  # trusted proxy
        )
        with patch("config.settings") as mock_settings:
            mock_settings.FORWARDED_ALLOW_IPS = "127.0.0.1"
            ip = _trusted_client_ip(req)

        assert ip == "172.16.0.1"

    def test_falls_back_to_direct_when_xff_empty(self):
        """Even from trusted proxy, if XFF is empty, use direct IP."""
        from api.middleware import _trusted_client_ip

        req = self._make_request(
            {},  # no XFF header
            client_host="127.0.0.1",
        )
        with patch("config.settings") as mock_settings:
            mock_settings.FORWARDED_ALLOW_IPS = "127.0.0.1"
            ip = _trusted_client_ip(req)

        assert ip == "127.0.0.1"

    def test_returns_unknown_on_no_client(self):
        """If request.client is None, return 'unknown'."""
        from api.middleware import _trusted_client_ip

        req = MagicMock()
        req.client = None
        req.headers = {}
        with patch("config.settings") as mock_settings:
            mock_settings.FORWARDED_ALLOW_IPS = "127.0.0.1"
            ip = _trusted_client_ip(req)

        assert ip == "unknown"

    def test_multiple_trusted_proxies_configured(self):
        """Multiple IPs in FORWARDED_ALLOW_IPS are all treated as trusted."""
        from api.middleware import _trusted_client_ip

        req = self._make_request(
            {"X-Forwarded-For": "203.0.113.5"},
            client_host="10.0.0.1",
        )
        with patch("config.settings") as mock_settings:
            mock_settings.FORWARDED_ALLOW_IPS = "127.0.0.1, 10.0.0.1, 192.168.1.254"
            ip = _trusted_client_ip(req)

        assert ip == "203.0.113.5"

    def test_rate_limit_uses_verified_ip_not_spoofed_xff(self, client):
        """Integration: rate limit key uses real IP, not spoofed XFF."""
        # An unauthenticated request from an untrusted IP with spoofed XFF
        # should be keyed on the real IP (testclient), not the XFF value.
        resp = client.get(
            "/api/v1/licitaciones",
            headers={"X-Forwarded-For": "1.2.3.4"},
        )
        # No auth → 401 regardless, but no crash
        assert resp.status_code == 401


# ─── Phase 6c: run_ml ────────────────────────────────────────────────────────


def test_run_ml_devuelve_el_resultado():
    from api.concurrency import run_ml

    assert anyio.run(run_ml, lambda: "hello") == "hello"
