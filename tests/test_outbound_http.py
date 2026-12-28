"""Transporte HTTPS de salida con la IP fijada."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from shared.outbound_http import pinned_https_request
from shared.ssrf import PinnedHttpsTarget

_URL = "https://hooks.example.com/delivery?event=ping"


@pytest.fixture()
def pool_cls():
    destino = PinnedHttpsTarget(
        hostname="hooks.example.com",
        address="93.184.216.34",
        port=443,
        request_uri="/delivery?event=ping",
    )
    with (
        patch("shared.outbound_http.resolve_pinned_https_target", return_value=destino),
        patch("shared.outbound_http.urllib3.HTTPSConnectionPool") as doble,
    ):
        yield doble


def test_pinned_transport_dials_resolved_ip_but_keeps_tls_hostname(pool_cls: MagicMock) -> None:
    pool = pool_cls.return_value
    pool.urlopen.return_value = MagicMock(status=204, headers={})

    response = pinned_https_request(
        "POST",
        _URL,
        headers={"X-Test": "yes"},
        body=b"{}",
        timeout_seconds=5.0,
        allowed_hosts=frozenset({"hooks.example.com"}),
    )

    assert response.status_code == 204
    pool_cls.assert_called_once_with(
        "93.184.216.34",
        443,
        cert_reqs="CERT_REQUIRED",
        assert_hostname="hooks.example.com",
        server_hostname="hooks.example.com",
        retries=False,
        timeout=pool_cls.call_args.kwargs["timeout"],
    )
    call = pool.urlopen.call_args
    assert call.args == ("POST", "/delivery?event=ping")
    assert call.kwargs["headers"]["Host"] == "hooks.example.com"
    assert call.kwargs["redirect"] is False
    response.close()
    pool.urlopen.return_value.release_conn.assert_called_once()
    pool.close.assert_called_once()


@pytest.mark.parametrize(
    ("opciones", "conexion"), [({}, 30.0), ({"connect_timeout_seconds": 10.0}, 10.0)]
)
def test_connect_timeout_defaults_to_the_read_timeout_and_can_be_shorter(
    pool_cls: MagicMock, opciones: dict[str, float], conexion: float
) -> None:
    pinned_https_request("GET", _URL, timeout_seconds=30.0, **opciones)
    tiempo = pool_cls.call_args.kwargs["timeout"]
    assert (tiempo.connect_timeout, tiempo.read_timeout) == (conexion, 30.0)
