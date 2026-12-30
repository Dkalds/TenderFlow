"""La credencial de administración de la base no llega al proceso que sirve HTTP.

``DATABASE_ADMIN_URL`` es el DSN del rol dueño del schema: el único con DDL y el
único que bypassa la RLS. ``database_admin_url`` decide con una allowlist, así que
un perfil nuevo o mal escrito falla cerrado en vez de heredarla.
"""

from __future__ import annotations

import pytest

from config.settings import (
    _ADMIN_DB_URL_ENV,
    _PERFIL_POR_DEFECTO,
    _PERFILES_CON_CREDENCIAL_ADMIN,
    Settings,
    database_admin_url,
)

_DSN_FALSO = "postgresql://duenyo:secreta@localhost:5432/postgres"  # pragma: allowlist secret


def _entorno(monkeypatch: pytest.MonkeyPatch, perfil: str | None, dsn: str | None) -> None:
    for variable, valor in (("APP_PROFILE", perfil), (_ADMIN_DB_URL_ENV, dsn)):
        if valor is None:
            monkeypatch.delenv(variable, raising=False)
        else:
            monkeypatch.setenv(variable, valor)


@pytest.mark.parametrize("dsn", [_DSN_FALSO, None], ids=["con_secret", "sin_secret"])
@pytest.mark.parametrize(
    "perfil",
    ["api", "API", "  api  ", "Api", "worker", "apiv2", "cron", "scrapper", "", None],
)
def test_un_perfil_que_no_migra_levanta(
    monkeypatch: pytest.MonkeyPatch, perfil: str | None, dsn: str | None
) -> None:
    """Sin secret también: con ``None`` el llamante seguiría hasta el día en que se configure."""
    _entorno(monkeypatch, perfil, dsn)

    with pytest.raises(RuntimeError) as exc:
        database_admin_url()

    # El mensaje dice qué credencial usar en su lugar.
    assert _ADMIN_DB_URL_ENV in str(exc.value)
    assert "DATABASE_URL" in str(exc.value)


def test_el_default_de_la_funcion_es_el_mismo_que_el_de_settings() -> None:
    """Si se separaran, el error nombraría un perfil que el proceso no tiene."""
    assert Settings.model_fields["APP_PROFILE"].default == _PERFIL_POR_DEFECTO


@pytest.mark.parametrize(
    ("dsn", "esperado"),
    [(_DSN_FALSO, _DSN_FALSO), (None, None), ("   ", None)],
    ids=["configurada", "sin_secret", "en_blanco"],
)
def test_el_perfil_de_migracion_recibe_la_credencial(
    monkeypatch: pytest.MonkeyPatch, dsn: str | None, esperado: str | None
) -> None:
    """Sin secret es ``None``, no una cadena vacía que alguien pasaría a psycopg."""
    _entorno(monkeypatch, "scraper", dsn)

    assert database_admin_url() == esperado
    assert sorted(_PERFILES_CON_CREDENCIAL_ADMIN) == ["scraper"]


def test_database_admin_url_no_es_campo_de_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """La barrera estructural: no hay atributo que leer, ni como extra de la instancia."""
    assert _ADMIN_DB_URL_ENV not in Settings.model_fields
    assert not hasattr(Settings, _ADMIN_DB_URL_ENV)

    _entorno(monkeypatch, "scraper", _DSN_FALSO)
    monkeypatch.setenv("ENV", "dev")
    settings = Settings()

    assert not hasattr(settings, _ADMIN_DB_URL_ENV)
    assert _ADMIN_DB_URL_ENV not in settings.model_dump()
