"""``shared/ssrf.py``: validación SSRF y DNS rebinding de las URLs salientes.

Lo que hace con ella la entrega de webhooks se prueba en ``tests/test_webhooks.py``.
"""

from __future__ import annotations

import socket
import subprocess
from unittest.mock import MagicMock

import pytest

from shared import ssrf
from shared.ssrf import ResolucionRechazada, resolve_pinned_https_target, validate_outbound_url

_NO_GLOBAL = r"^Host resuelve a una dirección no global$"


def _respuesta(*direcciones: str) -> list[tuple[object, ...]]:
    """Lo que devuelve ``socket.getaddrinfo`` para esas direcciones IPv4."""
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in direcciones]


@pytest.fixture()
def dns_publico(monkeypatch):
    """Cualquier nombre resuelve a una dirección global, sin preguntar a un DNS."""
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: _respuesta("93.184.216.34"))


class TestValidateOutboundUrl:
    @pytest.mark.parametrize("esquema", ["http", "https"])
    @pytest.mark.parametrize(
        ("destino", "motivo"),
        [
            ("127.0.0.1", "no global"),
            ("192.168.1.1", "no global"),
            # Bloqueado por sufijo antes de intentar resolver DNS.
            ("10.0.0.1.nip.io", "DNS rebinding"),
        ],
    )
    def test_rebinding_domain_raises(self, esquema, destino, motivo):
        with pytest.raises(ValueError, match=motivo):
            validate_outbound_url(
                f"{esquema}://{destino}/hook", allowed_schemes=frozenset({"http", "https"})
            )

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
        [
            "::ffff:10.0.0.7",
            "64:ff9b::a9fe:a9fe",
            "fec0::1",
            "169.254.169.254",
            "::1",
            "100.64.0.1",
            "::127.0.0.1",
            "::ffff:0:127.0.0.1",
            "ff0e::1",
            "224.0.0.1",
            "64:ff9b::e000:1",
            "4000::1",
        ],
        ids=[
            "ipv4_en_ipv6",
            "ipv4_tras_nat64",
            "ipv6_de_sitio",
            "metadatos_de_la_nube",
            "loopback_ipv6",
            "cgnat",
            "ipv4_compatible",
            "ipv4_traducida",
            "multicast_ipv6",
            "multicast_ipv4",
            "multicast_tras_nat64",
            "ipv6_sin_asignar",
        ],
    )
    def test_un_nombre_que_resuelve_a_una_direccion_interna_se_rechaza(
        self, monkeypatch, direccion
    ):
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: _respuesta(direccion))
        with pytest.raises(ResolucionRechazada):
            validate_outbound_url("https://example.com/x")

    @pytest.mark.parametrize(
        "direccion",
        ["140.82.121.6", "2606:4700::6810:84e5", "2a00:1450:4003:80a::200e", "64:ff9b::8c52:7906"],
        ids=["ipv4", "ipv6_de_arin", "ipv6_de_ripe", "ipv4_publica_tras_nat64"],
    )
    def test_un_nombre_que_resuelve_a_una_direccion_publica_se_admite(self, monkeypatch, direccion):
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: _respuesta(direccion))
        destino = resolve_pinned_https_target("https://example.com/x")
        assert destino.address == direccion

    @pytest.mark.parametrize("validar", [validate_outbound_url, resolve_pinned_https_target])
    def test_la_ip_no_global_va_al_log_y_no_al_mensaje(self, monkeypatch, validar):
        """El mensaje puede llegar a quien configuró el webhook; el log, no."""
        registro = MagicMock()
        monkeypatch.setattr(ssrf, "log", registro)
        monkeypatch.setattr(
            socket, "getaddrinfo", lambda *_a, **_k: _respuesta("93.184.216.34", "10.0.0.7")
        )

        with pytest.raises(ResolucionRechazada, match=_NO_GLOBAL):
            validar("https://example.com/x")

        registro.warning.assert_called_once_with(
            "ssrf.direccion_no_global", host="example.com", direcciones=["10.0.0.7"]
        )

    def test_la_segunda_resolucion_tambien_se_valida(self, monkeypatch):
        """DNS que cambia entre la validación y la resolución que se marca."""
        respuestas = iter(["93.184.216.34", "10.0.0.7"])
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: _respuesta(next(respuestas)))

        with pytest.raises(ValueError, match=_NO_GLOBAL):
            resolve_pinned_https_target("https://example.com/x")

    def test_public_domain_keeps_hostname_for_tls_sni(self, dns_publico):
        url = "https://example.com/hook?x=1"
        assert validate_outbound_url(url) == url


class TestProxyDelRunnerDeActions:
    """Runners donde ``api.github.com`` resuelve a 127.0.0.2 (run 51463874180, 2026-12-23)."""

    @pytest.fixture()
    def resolvectl(self, monkeypatch):
        """El DNS del proceso da el proxy; ``resolvectl`` responde lo que diga el test."""
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: _respuesta("127.0.0.2"))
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

        with pytest.raises(ResolucionRechazada, match=_NO_GLOBAL):
            resolve_pinned_https_target("https://api.github.com/x")

    def test_la_url_de_un_usuario_no_tiene_segunda_consulta(self, resolvectl):
        with pytest.raises(ResolucionRechazada):
            validate_outbound_url("https://example.com/hook")

        resolvectl.assert_not_called()
