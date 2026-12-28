"""Configuración, capa y arranque del servidor MCP interno (``mcp_server/``)."""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest

from config.settings import (
    mcp_database_url,
    mcp_google_redirect_uri,
    mcp_public_url,
    mcp_redirect_uris_extra,
)


@pytest.mark.parametrize(
    ("variable", "leer", "valor", "esperado"),
    [
        (
            "MCP_DATABASE_URL",
            mcp_database_url,
            "  postgresql://u:p@h/db  ",
            "postgresql://u:p@h/db",
        ),
        ("MCP_PUBLIC_URL", mcp_public_url, "https://mcp.example/ ", "https://mcp.example"),
        (
            "MCP_GOOGLE_REDIRECT_URI",
            mcp_google_redirect_uri,
            " https://mcp.example/google/callback ",
            "https://mcp.example/google/callback",
        ),
    ],
)
def test_ajustes_de_texto_del_mcp(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    leer: Callable[[], str],
    valor: str,
    esperado: str,
) -> None:
    monkeypatch.delenv(variable, raising=False)
    assert leer() == ""
    monkeypatch.setenv(variable, valor)
    assert leer() == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (None, ()),
        (" , ", ()),
        (
            " https://chatgpt.com/connector/oauth/abc ,https://otro.example/cb,",
            ("https://chatgpt.com/connector/oauth/abc", "https://otro.example/cb"),
        ),
    ],
)
def test_mcp_redirect_uris_extra(
    monkeypatch: pytest.MonkeyPatch, valor: str | None, esperado: tuple[str, ...]
) -> None:
    monkeypatch.delenv("MCP_REDIRECT_URIS_EXTRA", raising=False)
    if valor is not None:
        monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", valor)
    assert mcp_redirect_uris_extra() == esperado


def test_mcp_server_capa_por_encima_de_api() -> None:
    from scripts import check_layers as capas

    assert capas.CAPAS[-2:] == ("api", "mcp_server")
    assert {("mcp_server", "api"), ("mcp_server", "scraper")} <= set(capas.PROHIBIDAS)


def test_mcp_redirect_uris_extra_se_normalizan_como_pydantic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El DCR compara contra ``str(AnyUrl(...))``: sin normalizar, ``https://Chatgpt.COM`` no casaría."""
    from pydantic import AnyUrl

    from mcp_server.auth.proveedor import redirect_uri_admitido

    monkeypatch.setenv(
        "MCP_REDIRECT_URIS_EXTRA",
        "https://Chatgpt.COM, no es una url ,https://otro.example/cb",
    )
    with pytest.warns(UserWarning, match="MCP_REDIRECT_URIS_EXTRA"):
        extra = mcp_redirect_uris_extra()
    assert extra == ("https://chatgpt.com/", "https://otro.example/cb")
    monkeypatch.setenv("MCP_REDIRECT_URIS_EXTRA", "https://Chatgpt.COM")
    assert redirect_uri_admitido(str(AnyUrl("https://chatgpt.com")))


def test_main_silencia_el_eco_de_errores_del_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """El SDK repite a INFO el texto de cada error de tool; el arranque lo sube a WARNING."""
    from mcp_server import __main__ as arranque

    sdk = logging.getLogger(arranque.LOGGER_ERRORES_SDK)
    sentry_servicios: list[str] = []
    monkeypatch.setattr(arranque, "configure_logging", lambda: None)
    monkeypatch.setattr(
        arranque, "configure_sentry", lambda *, service="": sentry_servicios.append(service)
    )
    monkeypatch.setattr(arranque, "validar_configuracion", list)
    monkeypatch.setattr(arranque, "crear_app", object)
    monkeypatch.setattr(arranque.uvicorn, "run", lambda *a, **k: None)
    previo = sdk.level
    try:
        sdk.setLevel(logging.NOTSET)
        arranque.main()
        assert not sdk.isEnabledFor(logging.INFO)
        assert sdk.isEnabledFor(logging.ERROR)
        assert sentry_servicios == ["tenderflow-mcp"]
    finally:
        sdk.setLevel(previo)
