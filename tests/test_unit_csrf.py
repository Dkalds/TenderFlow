"""``shared.csrf``: tokens CSRF firmados con HMAC."""

from __future__ import annotations

import hashlib
import hmac
import time
from unittest.mock import patch

import pytest

from shared.auth_core import get_signing_key
from shared.csrf import csrf_token_valido, generate_csrf_token, validate_csrf_token
from shared.signing import reload_keys

_SESION = "sess"


@pytest.fixture(autouse=True)
def _set_signing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNING_KEY", "test-csrf-secret-key-1234")
    reload_keys()


def test_el_token_solo_vale_para_su_sesion() -> None:
    token = generate_csrf_token(_SESION)
    hash_sesion, ts, _firma = token.split(":", 2)

    assert ts.isdigit()
    assert generate_csrf_token(_SESION).split(":")[0] == hash_sesion
    assert generate_csrf_token("otra").split(":")[0] != hash_sesion
    assert validate_csrf_token(token, _SESION) is True
    assert validate_csrf_token(token, "otra") is False
    assert validate_csrf_token(token, "") is False


def test_sin_sesion_no_se_genera_token() -> None:
    with pytest.raises(ValueError, match="session_id must not be empty"):
        generate_csrf_token("")


@pytest.mark.parametrize(("max_age", "vale"), [(3600, False), (7300, True)])
def test_el_token_caduca(max_age: int, vale: bool) -> None:
    token = generate_csrf_token(_SESION)
    with patch("shared.csrf.time") as reloj:
        reloj.time.return_value = time.time() + 7200
        assert validate_csrf_token(token, _SESION, max_age=max_age) is vale


def test_un_token_manipulado_se_rechaza() -> None:
    hash_sesion, ts, firma = generate_csrf_token(_SESION).split(":", 2)
    # Un carácter del medio: el último puede diferir solo en bits de relleno.
    mitad = len(firma) // 2
    otra_firma = firma[:mitad] + chr(ord(firma[mitad]) ^ 0x01) + firma[mitad + 1 :]

    assert validate_csrf_token(f"{hash_sesion}:{ts}:{otra_firma}", _SESION) is False
    assert validate_csrf_token(f"{hash_sesion}:{int(ts) + 1}:{firma}", _SESION) is False
    assert validate_csrf_token(f"{hash_sesion}:not-a-number:{firma}", _SESION) is False
    # Un X-CSRF-Token no ASCII se rechaza; lanzar daría un 500 (#752).
    assert csrf_token_valido(f"{hash_sesion}:{ts}:ñ", _SESION) is False


@pytest.mark.parametrize(
    "token",
    ["", "no-colons-here", "only:one", "ñ", "kid:ñ:sig", "kid:١٢٣:sig", "ñ:123:sig"],
    ids=["vacio", "sin_partes", "dos_partes", "no_ascii", "ts", "ts_digitos_unicode", "kid"],
)
def test_un_token_malformado_se_rechaza_sin_lanzar(token: str) -> None:
    assert validate_csrf_token(token, _SESION) is False
    assert csrf_token_valido(token, _SESION) is False


def test_el_formato_anterior_ya_no_vale(monkeypatch: pytest.MonkeyPatch) -> None:
    """El periodo de gracia del HMAC plano, sin kid, se cerró."""
    legacy = hmac.new(get_signing_key(), _SESION.encode(), hashlib.sha256).hexdigest()
    # La variable que abría la gracia ya no tiene efecto.
    monkeypatch.setenv("CSRF_ACEPTAR_LEGACY", "1")

    assert csrf_token_valido(legacy, _SESION) is False
    assert csrf_token_valido(generate_csrf_token(_SESION), _SESION) is True
