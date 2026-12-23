"""Tests de shared/ssrf.py — validación SSRF/DNS-rebinding compartida.

Extraído de api/routes/webhooks.py (RFC llm-dependencia-gestionada §C3.0) para
que db/webhooks.py::entregar_firmado use la misma validación que el ping manual.
Los tests de comportamiento contra dominios reales/privados ya viven en
test_ola3_security.py (vía api.routes.webhooks) y test_webhooks.py (vía
db.webhooks.entregar_firmado); este archivo cubre el módulo compartido directo.
"""

from __future__ import annotations

import socket
from unittest.mock import MagicMock

import pytest

from shared import ssrf
from shared.ssrf import (
    ResolucionRechazada,
    resolve_pinned_https_target,
    validate_outbound_url,
)


@pytest.fixture()
def dns_publico(monkeypatch):
    """Cualquier nombre resuelve a una dirección global, sin preguntar a un DNS.

    Lo que se prueba es qué hace la validación con una respuesta pública, no
    que ``example.com`` exista hoy: con el DNS real el test dependía de la red
    y fallaba sin ella (y el guard de ``tests/conftest.py`` lo corta).
    """

    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def is_ssrf_url(url: str) -> bool:
    """True si ``validate_outbound_url`` rechaza la URL (http/https)."""
    from shared.ssrf import validate_outbound_url

    try:
        validate_outbound_url(url, allowed_schemes=frozenset({"http", "https"}))
    except ValueError:
        return True
    return False


class TestIsSsrfUrl:
    def test_private_ip_literal_blocked(self):
        assert is_ssrf_url("http://127.0.0.1/hook") is True

    def test_no_hostname_blocked(self):
        assert is_ssrf_url("not-a-url") is True

    def test_rebinding_suffix_blocked_without_dns(self):
        # Bloqueado por sufijo antes de intentar resolver DNS.
        assert is_ssrf_url("http://10.0.0.1.nip.io/hook") is True

    def test_public_domain_allowed(self, dns_publico):
        assert is_ssrf_url("https://example.com/webhook") is False


class TestValidateOutboundUrl:
    def test_private_ip_raises(self):
        with pytest.raises(ValueError, match="no global"):
            validate_outbound_url("https://192.168.1.1/hook")

    def test_no_hostname_raises(self):
        with pytest.raises(ValueError):
            validate_outbound_url("not-a-url")

    def test_rebinding_domain_raises(self):
        with pytest.raises(ValueError, match="DNS rebinding"):
            validate_outbound_url("https://127.0.0.1.nip.io/hook")

    @pytest.mark.parametrize("validar", [validate_outbound_url, resolve_pinned_https_target])
    def test_la_ip_no_global_va_al_log_y_no_al_mensaje(self, monkeypatch, validar):
        """El mensaje puede llegar a quien configuró el webhook; el log, no."""
        registro = MagicMock()
        monkeypatch.setattr(ssrf, "log", registro)
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_k: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 0)),
            ],
        )

        with pytest.raises(ResolucionRechazada, match=r"^Host resuelve a una dirección no global$"):
            validar("https://api.github.com/x")

        registro.warning.assert_called_once_with(
            "ssrf.direccion_no_global", host="api.github.com", direcciones=["10.0.0.7"]
        )

    def test_la_segunda_resolucion_tambien_se_valida(self, monkeypatch):
        """DNS que cambia entre la validación y la resolución que se marca."""
        respuestas = iter(["93.184.216.34", "10.0.0.7"])
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_k: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(respuestas), 0)),
            ],
        )

        with pytest.raises(ValueError, match=r"^Host resuelve a una dirección no global$"):
            resolve_pinned_https_target("https://api.github.com/x")

    def test_public_domain_keeps_hostname_for_tls_sni(self, dns_publico):
        url = "https://example.com/hook?x=1"
        assert validate_outbound_url(url) == url
