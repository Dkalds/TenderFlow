"""El origen del frontend se deduce de lo ya configurado, nunca se inventa."""

from __future__ import annotations

import pytest

from services import app_urls

_CALLBACK = "https://api.example/api/v1/auth/oauth/google/callback"
_CALLBACK_POR_DEFECTO = type(app_urls.settings).model_fields["OAUTH_REDIRECT_URI"].default


@pytest.mark.parametrize(
    ("entorno", "cors", "callback", "origen"),
    [
        ("dev", " https://app.example/ , https://otro.example", _CALLBACK, "https://app.example"),
        ("dev", "", _CALLBACK, "https://api.example"),
        ("dev", "", "", None),
        # Sin configurar nada, los correos de producción enlazaban a ``localhost``.
        ("prod", "", _CALLBACK_POR_DEFECTO, None),
        ("dev", "", _CALLBACK_POR_DEFECTO, "http://localhost:8000"),
    ],
    ids=["primer CORS", "callback", "nada", "por defecto en prod", "por defecto en dev"],
)
def test_origen_del_frontend(
    monkeypatch: pytest.MonkeyPatch, entorno: str, cors: str, callback: str, origen: str | None
) -> None:
    monkeypatch.setattr(app_urls.settings, "ENV", entorno)
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", cors)
    monkeypatch.setattr(app_urls.settings, "OAUTH_REDIRECT_URI", callback)

    assert app_urls.frontend_base_url() == origen
    assert app_urls.url_absoluta("mi-watchlist") == (origen and f"{origen}/mi-watchlist")
