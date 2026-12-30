"""IP del cliente tras una lista de proxies de confianza y resultado de ``run_ml``."""

from __future__ import annotations

from types import SimpleNamespace

import anyio
import pytest

from api.concurrency import run_ml
from api.middleware import _trusted_client_ip


@pytest.mark.parametrize(
    ("proxies", "directa", "reenviada", "esperada"),
    [
        ("127.0.0.1", "8.8.8.8", "1.2.3.4", "8.8.8.8"),
        # No confía en los saltos anteriores a un proxy que no está en la lista.
        ("127.0.0.1", "127.0.0.1", "10.0.0.5, 172.16.0.1", "172.16.0.1"),
        ("127.0.0.1", "127.0.0.1", None, "127.0.0.1"),
        ("127.0.0.1, 10.0.0.1, 192.168.1.254", "10.0.0.1", "203.0.113.5", "203.0.113.5"),
        ("127.0.0.1", None, None, "unknown"),
    ],
    ids=["proxy_ajeno", "ultimo_salto_ajeno", "sin_cabecera", "varios_proxies", "sin_cliente"],
)
def test_la_ip_del_cliente(
    monkeypatch: pytest.MonkeyPatch,
    proxies: str,
    directa: str | None,
    reenviada: str | None,
    esperada: str,
) -> None:
    monkeypatch.setattr("config.settings.FORWARDED_ALLOW_IPS", proxies)
    peticion = SimpleNamespace(
        headers={"X-Forwarded-For": reenviada} if reenviada else {},
        client=SimpleNamespace(host=directa) if directa else None,
    )
    assert _trusted_client_ip(peticion) == esperada


def test_run_ml_devuelve_el_resultado() -> None:
    assert anyio.run(run_ml, lambda: "hello") == "hello"
