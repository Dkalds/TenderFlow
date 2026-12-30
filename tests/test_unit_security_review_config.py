"""Hardening que solo se sostiene desde ``config/settings.py``.

Se construye ``Settings`` de verdad: con ``extra="ignore"`` un campo que falta se
descarta en silencio, y a un ``Mock`` cualquier atributo le existe.
"""

from __future__ import annotations

import warnings
from typing import Any

import pytest

from config.settings import Settings

# Lo que exigen los validators de prod anteriores al de FORWARDED_ALLOW_IPS.
_PROD_SECRETS = {
    "SIGNING_KEY": "k" * 32,
    "API_HMAC_SECRET": "h" * 32,
    "AUDIT_HMAC_KEY": "z" * 32,
    "REDIS_URL": "redis://localhost:6379/0",
    "REDIS_PASSWORD": "p" * 32,
}


def _prod_settings(**overrides: Any) -> Settings:
    """Settings de prod con perfil api y los secretos HTTP puestos.

    Los campos vacíos van explícitos para no heredar los de un ``.env`` local.
    """
    kwargs = {
        "ENV": "prod",
        "APP_PROFILE": "api",
        "DATABASE_URL": "",
        "GOOGLE_CLIENT_ID": "",
        "GF_SECURITY_ADMIN_PASSWORD": "",
        **_PROD_SECRETS,
        **overrides,
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Settings(**kwargs)


def test_forwarded_allow_ips_llega_desde_el_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.0.0.0/8,192.168.1.7")
    s = Settings(ENV="dev", DATABASE_URL="")
    assert s.FORWARDED_ALLOW_IPS == "10.0.0.0/8,192.168.1.7"


@pytest.mark.parametrize("env", ["prod", "staging"])
@pytest.mark.parametrize(
    "valor",
    [
        # Con el comodín el cliente elige su propia IP vía X-Forwarded-For…
        "*",
        " * ",
        "10.0.0.1,*",
        # …y un rango que lo abarca todo es el mismo agujero escrito distinto.
        "0.0.0.0/0",
        "::/0",
        "10.0.0.1, 0.0.0.0/0",
        # Vacío: sin configurar en un despliegue que sí está detrás de un proxy.
        "",
        "   ",
        ",",
    ],
)
def test_forwarded_allow_ips_rechazado_sirviendo_http(env: str, valor: str) -> None:
    with pytest.raises(Exception, match="FORWARDED_ALLOW_IPS"):
        _prod_settings(ENV=env, FORWARDED_ALLOW_IPS=valor)


@pytest.mark.parametrize(
    "campos",
    [
        {"FORWARDED_ALLOW_IPS": "10.0.0.0/8"},
        # Los perfiles sin HTTP no tienen cabecera en la que confiar.
        {"APP_PROFILE": "worker", "FORWARDED_ALLOW_IPS": "*"},
        {"APP_PROFILE": "scraper", "FORWARDED_ALLOW_IPS": "*"},
        # En dev el proxy suele ser el propio docker-compose.
        {"ENV": "dev", "FORWARDED_ALLOW_IPS": "*"},
    ],
    ids=["rango concreto", "worker", "scraper", "dev"],
)
def test_forwarded_allow_ips_aceptado(campos: dict[str, str]) -> None:
    aceptado = _prod_settings(**campos).FORWARDED_ALLOW_IPS
    assert aceptado == campos["FORWARDED_ALLOW_IPS"]


@pytest.mark.parametrize(
    ("campo", "default"),
    [
        ("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        # En monitor los topes no cortan nada: son un indicador, no un límite.
        ("LLM_BUDGET_MODE", "enforce"),
        ("LLM_BUDGET_USD_DAILY_PER_USER", 1.0),
    ],
)
def test_defaults_seguros(campo: str, default: object) -> None:
    """El declarado en el modelo: el de una instancia lo pisaría un ``.env`` local."""
    assert Settings.model_fields[campo].default == default
