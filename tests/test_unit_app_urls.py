"""El origen del frontend se deduce de lo ya configurado, nunca se inventa."""

from __future__ import annotations

import pytest

from services import app_urls


@pytest.fixture()
def sin_origenes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "", raising=False)
    monkeypatch.setattr(app_urls.settings, "OAUTH_REDIRECT_URI", "", raising=False)


def test_prefiere_el_primer_origen_cors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        app_urls.settings,
        "CORS_ALLOWED_ORIGINS",
        " https://app.example/ , https://otro.example",
        raising=False,
    )
    assert app_urls.frontend_base_url() == "https://app.example"
    assert app_urls.url_absoluta("mi-watchlist") == "https://app.example/mi-watchlist"


def test_cae_al_origen_del_callback_oauth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "", raising=False)
    monkeypatch.setattr(
        app_urls.settings,
        "OAUTH_REDIRECT_URI",
        "https://api.example/api/v1/auth/oauth/google/callback",
        raising=False,
    )
    assert app_urls.frontend_base_url() == "https://api.example"


@pytest.mark.parametrize(("entorno", "origen"), [("prod", None), ("dev", "http://localhost:8000")])
def test_el_callback_por_defecto_solo_vale_en_desarrollo(
    monkeypatch: pytest.MonkeyPatch, entorno: str, origen: str | None
) -> None:
    """Sin configurar nada, los correos de producción enlazaban a ``localhost``."""
    monkeypatch.setattr(app_urls.settings, "ENV", entorno)
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "")
    por_defecto = type(app_urls.settings).model_fields["OAUTH_REDIRECT_URI"].default
    monkeypatch.setattr(app_urls.settings, "OAUTH_REDIRECT_URI", por_defecto)
    assert app_urls.frontend_base_url() == origen


def test_sin_configuracion_no_hay_enlace(sin_origenes: None) -> None:
    assert app_urls.frontend_base_url() is None
    assert app_urls.url_absoluta("/login") is None
