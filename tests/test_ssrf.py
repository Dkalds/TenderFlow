"""Tests de shared/ssrf.py — validación SSRF/DNS-rebinding compartida.

Extraído de api/routes/webhooks.py (RFC llm-dependencia-gestionada §C3.0) para
que db/webhooks.py::entregar_firmado use la misma validación que el ping manual.
Los tests de comportamiento contra dominios reales/privados ya viven en
test_ola3_security.py (vía api.routes.webhooks) y test_webhooks.py (vía
db.webhooks.entregar_firmado); este archivo cubre el módulo compartido directo.
"""

from __future__ import annotations

import socket
import subprocess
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
        with pytest.raises(ValueError, match="sin hostname"):
            validate_outbound_url("https:///hook")

    @pytest.mark.parametrize(
        ("url", "allowed_hosts", "motivo"),
        [
            ("https://u:p@example.com/h", None, "credenciales"),  # pragma: allowlist secret
            ("https://example.com/h#f", None, "fragmento"),
            ("https://example.com:8443/h", None, "Puerto"),
            ("https://api.github.com.evil.example/x", ["api.github.com"], "allowlist"),
            ("https://evilexample.com/x", ["*.example.com"], "allowlist"),
        ],
        ids=[
            "credenciales",
            "fragmento",
            "puerto",
            "host_permitido_como_prefijo",
            "comodin_sin_el_punto",
        ],
    )
    def test_una_url_no_permitida_se_rechaza_por_su_motivo(
        self, dns_publico, url, allowed_hosts, motivo
    ):
        with pytest.raises(ValueError, match=motivo):
            validate_outbound_url(url, allowed_hosts=allowed_hosts)

    def test_el_comodin_admite_un_subdominio(self, dns_publico):
        url = "https://a.example.com/x"
        assert validate_outbound_url(url, allowed_hosts=["*.example.com"]) == url

    @pytest.mark.parametrize(
        "direccion",
        ["::ffff:10.0.0.7", "169.254.169.254", "::1", "100.64.0.1"],
        ids=["ipv4_en_ipv6", "metadatos_de_la_nube", "loopback_ipv6", "cgnat"],
    )
    def test_un_nombre_que_resuelve_a_una_direccion_interna_se_rechaza(
        self, monkeypatch, direccion
    ):
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_k: [(socket.AF_UNSPEC, socket.SOCK_STREAM, 6, "", (direccion, 0))],
        )
        with pytest.raises(ResolucionRechazada):
            validate_outbound_url("https://example.com/x")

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
            validar("https://example.com/x")

        registro.warning.assert_called_once_with(
            "ssrf.direccion_no_global", host="example.com", direcciones=["10.0.0.7"]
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
            resolve_pinned_https_target("https://example.com/x")

    def test_public_domain_keeps_hostname_for_tls_sni(self, dns_publico):
        url = "https://example.com/hook?x=1"
        assert validate_outbound_url(url) == url


class TestProxyDelRunnerDeActions:
    """Runners donde ``api.github.com`` resuelve a 127.0.0.2 (run 51463874180, 2026-12-23)."""

    @pytest.fixture()
    def resolvectl(self, monkeypatch):
        """El DNS del proceso da el proxy; ``resolvectl`` responde lo que diga el test."""
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", 0))],
        )
        run = MagicMock()
        monkeypatch.setattr(ssrf.subprocess, "run", run)
        return run

    def test_marca_la_direccion_publica_que_da_systemd_resolved(self, resolvectl):
        # Formato de `man resolvectl`: la segunda dirección va en su propia línea.
        resolvectl.return_value.stdout = (
            "api.github.com: 140.82.121.6                  -- link: eth0\n"
            "                140.82.121.5                  -- link: eth0\n"
        )

        destino = resolve_pinned_https_target("https://api.github.com/x")

        assert (destino.address, destino.hostname) == ("140.82.121.6", "api.github.com")
        assert resolvectl.call_args.args[0][-1] == "api.github.com"

    @pytest.mark.parametrize(
        "salida",
        [
            "",
            "api.github.com: 127.0.0.2 -- link: lo\n",
            "api.github.com: 140.82.121.6 -- link: eth0\n                10.0.0.7 -- link: eth0\n",
        ],
        ids=["sin_respuesta", "el_mismo_proxy", "una_interna_entre_publicas"],
    )
    def test_su_respuesta_pasa_el_mismo_filtro(self, resolvectl, salida):
        resolvectl.return_value.stdout = salida

        with pytest.raises(ResolucionRechazada):
            resolve_pinned_https_target("https://api.github.com/x")

    @pytest.mark.parametrize("fallo", [FileNotFoundError(), subprocess.TimeoutExpired("x", 5)])
    def test_sin_resolvectl_se_rechaza_como_siempre(self, resolvectl, fallo):
        resolvectl.side_effect = fallo

        with pytest.raises(ResolucionRechazada, match=r"^Host resuelve a una dirección no global$"):
            resolve_pinned_https_target("https://api.github.com/x")

    def test_la_url_de_un_usuario_no_tiene_segunda_consulta(self, resolvectl):
        with pytest.raises(ResolucionRechazada):
            validate_outbound_url("https://example.com/hook")

        resolvectl.assert_not_called()
