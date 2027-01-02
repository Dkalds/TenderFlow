"""Tests para config/settings.py — validadores Pydantic y derivación de rutas.

Los defaults los fija ``tests/test_config_settings_contrato.py``.
"""

from __future__ import annotations

import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from pydantic import ValidationError

from config import settings as singleton
from config.settings import LONGITUD_MINIMA_CLAVE, Settings, ensure_data_dirs
from shared.auth_core import oauth_email_allowed


@contextmanager
def _sin_avisos() -> Iterator[None]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


# ── Rangos, rutas y variables retiradas ──────────────────────────────────────


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("ML_CONFIDENCE_THRESHOLD", 0.0),
        ("ML_CONFIDENCE_THRESHOLD", 0.5),
        ("ML_CONFIDENCE_THRESHOLD", 1.0),
        ("REQUEST_TIMEOUT", 60),
        ("ALERT_SMTP_PORT", 587),
        ("DB_POOL_SIZE", 1),
        ("API_THREADPOOL_TOKENS", 16),
    ],
)
def test_un_valor_dentro_del_rango_se_acepta(campo: str, valor: float) -> None:
    assert getattr(Settings(**{campo: valor}), campo) == valor


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("ML_CONFIDENCE_THRESHOLD", 1.5, "ML_CONFIDENCE_THRESHOLD"),
        ("ML_CONFIDENCE_THRESHOLD", -0.1, "ML_CONFIDENCE_THRESHOLD"),
        ("REQUEST_TIMEOUT", 0, "REQUEST_TIMEOUT"),
        ("ALERT_SMTP_PORT", 99999, "ALERT_SMTP_PORT"),
        ("DB_POOL_SIZE", 0, "DB_POOL_SIZE"),
        ("API_THREADPOOL_TOKENS", 0, "API_THREADPOOL_TOKENS"),
        # Fue un perfil real (Streamlit, ADR-002) y ya no existe.
        ("APP_PROFILE", "dashboard", "APP_PROFILE"),
    ],
)
def test_un_valor_fuera_del_rango_falla(campo: str, valor: Any, mensaje: str) -> None:
    with pytest.raises(ValidationError, match=mensaje):
        Settings(**{campo: valor})


def test_una_clave_vapid_a_medio_copiar_no_arranca_ni_sale_en_el_error() -> None:
    with pytest.raises(ValidationError, match="VAPID_PRIVATE_KEY") as error:
        Settings(VAPID_PRIVATE_KEY="a-medio-copiar")  # pragma: allowlist secret
    assert "a-medio-copiar" not in str(error.value)


@pytest.mark.parametrize(
    "variable",
    ["OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_SAMPLE_RATIO", "SECRETS_CACHE_TTL_SECONDS"],
)
def test_una_variable_retirada_que_sigue_en_el_entorno_se_ignora(monkeypatch, variable):
    """Un despliegue puede seguir exportándola: no debe impedir el arranque."""
    monkeypatch.setenv(variable, "valor-viejo")

    assert not hasattr(Settings(), variable)


def test_downloads_dir_se_deriva_de_data_dir(tmp_path):
    assert tmp_path / "downloads" == Settings(DATA_DIR=tmp_path).DOWNLOADS_DIR


def test_ensure_data_dirs_creates_directories(tmp_path, monkeypatch):
    modulo = sys.modules["config.settings"]
    monkeypatch.setitem(modulo.__dict__, "_settings", Settings(DATA_DIR=tmp_path / "data_new"))

    ensure_data_dirs()

    assert (tmp_path / "data_new" / "downloads").exists()


def test_oauth_wildcard_domain_allows_any_email(monkeypatch):
    """OAUTH_ALLOWED_DOMAINS=* permite cualquier cuenta de forma deliberada."""
    monkeypatch.setattr(singleton, "OAUTH_ALLOWED_DOMAINS", "*", raising=False)
    monkeypatch.setattr(singleton, "OAUTH_ALLOWED_EMAILS", "", raising=False)
    assert oauth_email_allowed("cualquiera@dominio-ajeno.example") is True


# ── APP_PROFILE: qué exige cada proceso además de ENV ────────────────────────


@pytest.mark.parametrize("profile", ["scraper", "worker"])
@pytest.mark.parametrize("env", ["prod", "staging"])
def test_non_api_profiles_skip_http_secrets(env, profile):
    """El cron escribe en la BD de producción (ENV=prod) pero no expone la API ni audita."""
    with _sin_avisos():
        s = Settings(ENV=env, APP_PROFILE=profile, DATABASE_URL="", AUDIT_HMAC_KEY="")

    assert (env, profile) == (s.ENV, s.APP_PROFILE)
    assert s.AUDIT_HMAC_KEY.get_secret_value() == ""


_CLAVES_MCP = {
    "SIGNING_KEY": "z" * LONGITUD_MINIMA_CLAVE,
    "AUDIT_HMAC_KEY": "z" * LONGITUD_MINIMA_CLAVE,
}


def test_mcp_profile_en_prod_arranca_solo_con_las_claves_de_firma_y_auditoria():
    """Ni secretos de la API (CORS, HMAC de API keys, Redis) ni los de un worker."""
    with _sin_avisos():
        s = Settings(ENV="prod", APP_PROFILE="mcp", DATABASE_URL="", **_CLAVES_MCP)
    assert s.APP_PROFILE == "mcp"


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("SIGNING_KEY", "", "SIGNING_KEY es obligatorio"),
        ("SIGNING_KEY", "corta", "SIGNING_KEY"),
        ("AUDIT_HMAC_KEY", "", "AUDIT_HMAC_KEY"),
        ("AUDIT_HMAC_KEY", "corta", "AUDIT_HMAC_KEY"),
    ],
)
def test_mcp_profile_en_prod_exige_las_claves_que_usa(campo, valor, mensaje):
    with pytest.raises(ValidationError, match=mensaje):
        Settings(ENV="prod", APP_PROFILE="mcp", DATABASE_URL="", **{**_CLAVES_MCP, campo: valor})


@pytest.mark.parametrize(
    ("profile", "explicito", "techo"),
    [
        ("api", {}, 30_000),
        # Un job tiene consultas legítimas de más de 30 s; el MCP atiende peticiones.
        ("mcp", {}, 30_000),
        ("worker", {}, 300_000),
        ("scraper", {}, 300_000),
        ("scraper", {"DB_STATEMENT_TIMEOUT_MS": 15_000}, 15_000),
    ],
    ids=["api", "mcp", "worker", "scraper", "el-entorno-gana"],
)
def test_techo_de_tiempo_por_consulta_de_cada_perfil(profile, explicito, techo):
    s = Settings(APP_PROFILE=profile, ENV="dev", **explicito)
    assert techo == s.DB_STATEMENT_TIMEOUT_MS


# ── DATABASE_URL: esquema y sslmode ──────────────────────────────────────────


def test_database_url_invalid_scheme_raises():
    with pytest.raises(ValidationError, match="esquema no permitido"):
        Settings(DATABASE_URL="mysql://user:pass@host/db")  # pragma: allowlist secret


_SIN_TLS = ["", "?sslmode=disable", "?sslmode=allow", "?sslmode=prefer"]


@pytest.mark.parametrize("query", _SIN_TLS)
def test_sin_tls_en_dev_un_host_local_avisa(query):
    """Postgres en la propia máquina: sin red externa que interceptar."""
    url = f"postgresql://user:pass@localhost:5432/db{query}"  # pragma: allowlist secret
    with pytest.warns(UserWarning, match="sin TLS" if query else "sslmode"):
        s = Settings(ENV="dev", DATABASE_URL=url)
    assert s.DATABASE_URL.get_secret_value() == url


@pytest.mark.parametrize("query", _SIN_TLS)
def test_sin_tls_en_dev_un_host_remoto_se_rechaza(query):
    """El riesgo de interceptación depende de la red, no del nombre del entorno."""
    url = f"postgresql://user:pass@db.supabase.co:5432/db{query}"  # pragma: allowlist secret
    with pytest.raises(ValidationError, match="host remoto"):
        Settings(ENV="dev", DATABASE_URL=url)


@pytest.mark.parametrize("query", _SIN_TLS)
@pytest.mark.parametrize("profile", ["api", "worker", "scraper"])
def test_sin_tls_en_prod_se_rechaza_en_todos_los_perfiles(profile, query):
    url = f"postgresql://user:pass@host:5432/db{query}"  # pragma: allowlist secret
    with pytest.raises(ValidationError, match="no garantiza TLS" if query else "sslmode"):
        _prod(APP_PROFILE=profile, DATABASE_URL=url)


# ── Producción ───────────────────────────────────────────────────────────────


def _prod(**cambios: Any) -> Settings:
    """Un ``Settings`` de producción que arranca, con ``cambios``."""
    base: dict[str, Any] = {
        "ENV": "prod",
        "APP_PROFILE": "api",
        "DATABASE_URL": "",
        "SIGNING_KEY": "x" * 32,
        "API_HMAC_SECRET": "y" * 32,
        "AUDIT_HMAC_KEY": "z" * 32,
        "REDIS_URL": "redis://localhost:6379/0",
        "REDIS_PASSWORD": "r" * 32,
    }
    return Settings(**{**base, **cambios})


@pytest.mark.parametrize("sslmode", ["require", "verify-full"])
def test_prod_arranca_con_todos_los_secretos_y_tls(sslmode):
    url = f"postgresql://user:pass@host:5432/db?sslmode={sslmode}"  # pragma: allowlist secret
    with _sin_avisos():
        s = _prod(DATABASE_URL=url)
    assert (s.ENV, s.APP_PROFILE) == ("prod", "api")
    assert s.DATABASE_URL.get_secret_value() == url


def test_database_url_require_warns_recommend_verify_full_in_prod():
    url = "postgresql://user:pass@host:5432/db?sslmode=require"  # pragma: allowlist secret
    with pytest.warns(UserWarning, match="verify-full"):
        _prod(DATABASE_URL=url)


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("SIGNING_KEY", "", "SIGNING_KEY es obligatorio"),
        ("API_HMAC_SECRET", "", "API_HMAC_SECRET es obligatorio"),
        ("API_HMAC_SECRET", "short", "32 caracteres"),
        ("REDIS_URL", "", "REDIS_URL es obligatorio"),
        ("AUDIT_HMAC_KEY", "", "AUDIT_HMAC_KEY"),
    ],
)
def test_api_profile_still_requires_http_secrets(campo, valor, mensaje):
    with pytest.raises(ValidationError, match=mensaje):
        _prod(**{campo: valor})


@pytest.mark.parametrize("profile", ["api", "worker", "scraper"])
def test_smtp_password_required_for_every_profile(profile):
    """Las alertas las envían todos los perfiles, no solo la API."""
    with pytest.raises(ValidationError, match="ALERT_SMTP_PASSWORD"):
        _prod(APP_PROFILE=profile, ALERT_EMAIL_TO="ops@example.com", ALERT_SMTP_PASSWORD="")


def test_prod_oauth_without_static_allowlists_uses_dynamic_fail_closed_path():
    """La tabla dinámica permite arrancar sin convertir vacío en acceso abierto."""
    configured = _prod(
        GOOGLE_CLIENT_ID="client-id.apps.googleusercontent.com",
        OAUTH_ALLOWED_DOMAINS="",
        OAUTH_ALLOWED_EMAILS="",
    )
    assert configured.GOOGLE_CLIENT_ID
