"""Validación estricta de URLs salientes para prevenir SSRF y DNS rebinding."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
from collections.abc import Iterable
from dataclasses import dataclass

from observability.logging import get_logger

log = get_logger(__name__)

DNS_REBINDING_SUFFIXES = (
    ".nip.io",
    ".xip.io",
    ".sslip.io",
    ".localtest.me",
    ".lvh.me",
    ".traefik.me",
)


@dataclass(frozen=True)
class PinnedHttpsTarget:
    """A validated HTTPS destination with one DNS answer selected for dialing."""

    hostname: str
    address: str
    port: int
    request_uri: str


def _is_public_address(raw: str) -> bool:
    """Acepta exclusivamente direcciones globales, normalizando IPv4-mapped IPv6."""
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global


class ResolucionRechazada(ValueError):
    """El DNS no dio una dirección pública: a diferencia de una URL no permitida, puede pasarse."""


def _direcciones_globales(host: str) -> tuple[str, ...]:
    """Resuelve ``host``; una sola respuesta no global invalida todas."""
    try:
        respuestas = socket.getaddrinfo(host, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ResolucionRechazada(f"DNS resolution failed for {host}") from exc
    direcciones = tuple(dict.fromkeys(str(respuesta[4][0]) for respuesta in respuestas))
    rechazadas = [d for d in direcciones if not _is_public_address(d)]
    if rechazadas or not direcciones:
        # La IP solo va al log: el mensaje puede llegar a quien escribió la URL.
        log.warning("ssrf.direccion_no_global", host=host, direcciones=rechazadas)
        raise ResolucionRechazada("Host resuelve a una dirección no global")
    return direcciones


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
    allowed_schemes: frozenset[str] = frozenset({"https"}),
) -> str:
    """Valida una URL sin reemplazar el host y por tanto sin romper TLS/SNI.

    El consumidor debe prohibir redirecciones o validar de nuevo cada salto.
    Una sola respuesta DNS no global invalida por completo el destino.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError("Esquema URL no permitido")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("URL con credenciales o fragmento no permitida")
    host = parsed.hostname
    if not host:
        raise ValueError("URL sin hostname")
    if parsed.port not in (None, 443):
        raise ValueError("Puerto URL no permitido")
    host_l = host.lower()
    if any(host_l.endswith(suffix) for suffix in DNS_REBINDING_SUFFIXES):
        raise ValueError("Dominio de DNS rebinding bloqueado")

    rules = tuple(rule.strip().lower() for rule in (allowed_hosts or ()) if rule.strip())
    if rules and not any(
        host_l == rule.lstrip("*.") or (rule.startswith("*.") and host_l.endswith(rule[1:]))
        for rule in rules
    ):
        raise ValueError("Host no incluido en la allowlist")

    _direcciones_globales(host)
    return url


def resolve_pinned_https_target(
    url: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
) -> PinnedHttpsTarget:
    """Resolve a public HTTPS destination once for a pinned TLS connection.

    The returned address is validated immediately before it is used. Callers
    must dial that address while retaining ``hostname`` for HTTP Host, TLS SNI
    and certificate verification; that prevents a later DNS lookup from
    redirecting the connection to an internal address.
    """
    validate_outbound_url(url, allowed_hosts=allowed_hosts)
    parsed = urllib.parse.urlparse(url)
    hostname = parsed.hostname
    if hostname is None:  # Defensive: validate_outbound_url already checks this.
        raise ValueError("URL sin hostname")
    addresses = _direcciones_globales(hostname)
    request_uri = parsed.path or "/"
    if parsed.params:
        request_uri += f";{parsed.params}"
    if parsed.query:
        request_uri += f"?{parsed.query}"
    return PinnedHttpsTarget(
        hostname=hostname,
        address=addresses[0],
        port=parsed.port or 443,
        request_uri=request_uri,
    )
