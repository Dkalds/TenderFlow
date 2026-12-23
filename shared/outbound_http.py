"""Pinned HTTPS transport for security-sensitive outbound requests.

Requests normally resolve a hostname at connect time, after an application has
already validated it. This transport resolves and validates a public address,
then dials that exact address while retaining the original hostname for HTTP
Host, TLS SNI and certificate verification.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

import requests
import urllib3
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from observability.mailer import register_https_transport
from shared.ssrf import ResolucionRechazada, resolve_pinned_https_target

#: Reintento para hablar con un host fijo (GitHub): hasta 20 s de espera, así
#: que no vale para URLs que escribe un usuario. Solo el DNS rechazado, que ocurre antes de enviar nada: repetir no duplica un POST.
#: En los runners de Actions api.github.com resuelve a ratos a una IP no global
#: (2026-12-22 y 12-23) y una segunda consulta inmediata da lo mismo.
reintentar_dns = retry(
    retry=retry_if_exception_type(ResolucionRechazada),
    stop=stop_after_attempt(3),
    wait=wait_fixed(10),
    reraise=True,
)


class PinnedHttpsResponse:
    """Small requests-compatible wrapper around a non-preloaded urllib3 response."""

    def __init__(
        self, pool: urllib3.HTTPSConnectionPool, response: urllib3.BaseHTTPResponse
    ) -> None:
        self._pool = pool
        self._response = response
        self.status_code = int(response.status)
        self.headers: Mapping[str, str] = response.headers

    def raise_for_status(self) -> None:
        # Redirects are deliberately rejected. A redirect would need a fresh
        # allowlist + DNS-pinning decision for its new destination.
        if self.status_code >= 300:
            raise requests.HTTPError(f"Pinned HTTPS response status {self.status_code}")

    def iter_content(self, chunk_size: int = 8192) -> Iterator[bytes]:
        yield from self._response.stream(chunk_size, decode_content=True)

    def close(self) -> None:
        self._response.release_conn()
        self._pool.close()

    def __enter__(self) -> PinnedHttpsResponse:
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        self.close()


def pinned_https_request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    timeout_seconds: float,
    connect_timeout_seconds: float | None = None,
    allowed_hosts: frozenset[str] | None = None,
) -> PinnedHttpsResponse:
    """Perform one HTTPS request without allowing DNS re-resolution or redirects.

    ``connect_timeout_seconds`` shortens only the wait for the TCP/TLS
    handshake; it defaults to ``timeout_seconds``, which always bounds each read.
    """
    target = resolve_pinned_https_target(url, allowed_hosts=allowed_hosts)
    request_headers = dict(headers or {})
    host_header = target.hostname if target.port == 443 else f"{target.hostname}:{target.port}"
    request_headers["Host"] = host_header
    pool: urllib3.HTTPSConnectionPool | None = None
    try:
        pool = urllib3.HTTPSConnectionPool(
            target.address,
            target.port,
            cert_reqs="CERT_REQUIRED",
            assert_hostname=target.hostname,
            server_hostname=target.hostname,
            retries=False,
            timeout=urllib3.Timeout(
                connect=connect_timeout_seconds or timeout_seconds, read=timeout_seconds
            ),
        )
        response = pool.urlopen(
            method.upper(),
            target.request_uri,
            body=body,
            headers=request_headers,
            redirect=False,
            retries=False,
            preload_content=False,
        )
    except urllib3.exceptions.HTTPError as exc:
        if pool is not None:
            pool.close()
        raise requests.RequestException("Pinned HTTPS request failed") from exc
    return PinnedHttpsResponse(pool, response)


def _pinned_https_request_dinamico(
    method: str,
    url: str,
    /,
    *,
    headers: Mapping[str, str],
    body: bytes,
    timeout_seconds: float,
    allowed_hosts: frozenset[str],
) -> PinnedHttpsResponse:
    return pinned_https_request(
        method,
        url,
        headers=headers,
        body=body,
        timeout_seconds=timeout_seconds,
        allowed_hosts=allowed_hosts,
    )


register_https_transport(_pinned_https_request_dinamico)
