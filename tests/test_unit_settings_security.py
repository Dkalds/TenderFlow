"""Validadores de seguridad de ``config.settings``: secretos, CORS y Redis en prod/staging."""

from __future__ import annotations

import warnings

import pytest
from pydantic import SecretStr, ValidationError

from config.settings import Settings, _origen_cors_seguro, _redis_publico_sin_tls

_CLAVE = "x" * 32

#: Un entorno de producción que arranca.
_PROD = {
    "ENV": "prod",
    "SIGNING_KEY": _CLAVE,
    "API_HMAC_SECRET": _CLAVE,
    "AUDIT_HMAC_KEY": _CLAVE,
    "GOOGLE_CLIENT_ID": "",
    "GF_SECURITY_ADMIN_PASSWORD": "",
    "ALERT_EMAIL_TO": "",
    "ALERT_SMTP_PASSWORD": "",
    "REDIS_URL": "redis://localhost:6379/0",
    "REDIS_PASSWORD": _CLAVE,
}


@pytest.mark.parametrize(
    ("campos", "culpable"),
    [
        (
            {"GF_SECURITY_ADMIN_PASSWORD": "Deloitte123456."},  # pragma: allowlist secret
            "GF_SECURITY_ADMIN_PASSWORD",
        ),
        ({"SIGNING_KEY": "short"}, "SIGNING_KEY demasiado corto"),
        ({"ALERT_EMAIL_TO": "admin@example.com"}, "ALERT_SMTP_PASSWORD"),
    ],
    ids=["grafana_debil", "clave_de_firma_corta", "correo_sin_smtp"],
)
def test_prod_no_arranca_con_un_secreto_flojo(campos: dict[str, str], culpable: str) -> None:
    with pytest.raises(ValidationError, match=culpable):
        Settings(**{**_PROD, **campos})


def test_weak_password_allowed_in_dev() -> None:
    ajustes = Settings(ENV="dev", GF_SECURITY_ADMIN_PASSWORD="weak")  # pragma: allowlist secret
    assert ajustes.ENV == "dev"


# Desde aquí, ``model_construct`` se salta la validación completa y se llama solo al
# validador que se prueba.


def _api(**campos: object) -> Settings:
    return Settings.model_construct(**{"ENV": "prod", "APP_PROFILE": "api", **campos})


@pytest.mark.parametrize(
    ("origen", "admitido"),
    [
        ("https://app.example.com", True),
        ("https://app.example.com:8443", True),
        ("http://localhost:3000", True),
        ("*", False),
        ("http://app.example.com", False),
        ("app.example.com", False),
        ("ftp://app.example.com", False),
        ("https://", False),
    ],
)
def test_origen_cors(origen: str, admitido: bool) -> None:
    assert bool(_origen_cors_seguro(origen)) is admitido


@pytest.mark.parametrize("entorno", ["prod", "staging"])
@pytest.mark.parametrize(
    "valor", ["*", "https://app.example.com, *", "http://app.example.com", "https://a.example,x"]
)
def test_cors_con_comodin_o_sin_https_aborta_en_prod_y_staging(entorno: str, valor: str) -> None:
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        _api(ENV=entorno, CORS_ALLOWED_ORIGINS=valor)._validate_prod_cors_origins()


def test_cors_vacio_en_prod_solo_avisa() -> None:
    with pytest.warns(UserWarning, match="CORS_ALLOWED_ORIGINS está vacío"):
        _api(CORS_ALLOWED_ORIGINS="")._validate_prod_cors_origins()


@pytest.mark.parametrize(
    "campos",
    [
        {"CORS_ALLOWED_ORIGINS": "https://app.example.com, http://localhost:3000,"},
        {"APP_PROFILE": "worker"},
        {"APP_PROFILE": "scraper"},
        {"ENV": "dev"},
    ],
    ids=["https_y_loopback", "worker", "scraper", "dev"],
)
def test_cors_solo_se_valida_si_el_proceso_sirve_http_con_datos_de_prod(
    campos: dict[str, str],
) -> None:
    ajustes = _api(**{"CORS_ALLOWED_ORIGINS": "*", **campos})
    assert ajustes._validate_prod_cors_origins() is ajustes


@pytest.mark.parametrize(
    ("url", "esperado"),
    [
        ("redis://cache.example.com:6379/0", True),
        ("redis://:pw@8.8.8.8:6379", True),
        ("rediss://cache.example.com:6380", False),
        ("redis://localhost:6379", False),
        ("redis://127.0.0.1:6379", False),
        ("redis://10.0.0.5:6379", False),
        ("redis://red-abc123:6379", False),  # red privada de la plataforma
        ("", False),
    ],
)
def test_redis_publico_sin_tls(url: str, esperado: bool) -> None:
    assert _redis_publico_sin_tls(url) is esperado


def test_redis_sin_tls_a_host_publico_avisa_en_prod() -> None:
    clave = SecretStr(_CLAVE)
    with pytest.warns(UserWarning, match="rediss://"):
        _api(
            REDIS_URL="redis://cache.example.com:6379", REDIS_PASSWORD=clave
        )._validate_prod_redis()

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _api(
            REDIS_URL="rediss://cache.example.com:6380", REDIS_PASSWORD=clave
        )._validate_prod_redis()
