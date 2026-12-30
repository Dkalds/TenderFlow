"""``shared/signing.py``: HMAC con rotación de claves, y falla cerrado fuera de dev."""

from __future__ import annotations

import base64
import json

import pytest
from pydantic import SecretStr

from config import settings
from shared import signing


@pytest.fixture(autouse=True)
def _sin_claves_en_el_entorno(monkeypatch: pytest.MonkeyPatch):
    """Dev sin ``SIGNING_KEY*`` en el entorno ni en ``settings``; la caché se limpia al salir."""
    for var in ("SIGNING_KEY", "SIGNING_KEYS_JSON", "SIGNING_KEY_ACTIVE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr(""))
    monkeypatch.setattr(settings, "ENV", "dev")
    signing.reload_keys()
    yield
    monkeypatch.undo()
    signing.reload_keys()


def test_en_dev_sin_clave_firma_con_la_efimera():
    token = signing.sign(b"data")
    assert token.startswith("dev.")
    assert signing.verify(b"data", token) is True
    assert signing.verify(b"tampered", token) is False


@pytest.mark.parametrize("token", ["", "nodothere", "unknownkid.AAAA"])
def test_verify_token_invalido(token: str):
    assert signing.verify(b"data", token) is False


def test_multi_key_rotation(monkeypatch: pytest.MonkeyPatch):
    """Lo firmado con k1 sigue valiendo después de rotar a k2."""
    claves = {
        kid: base64.urlsafe_b64encode(letra * 32).decode()
        for kid, letra in (("k1", b"k"), ("k2", b"m"))
    }
    monkeypatch.setenv("SIGNING_KEYS_JSON", json.dumps(claves))

    tokens = []
    for activa in ("k1", "k2"):
        monkeypatch.setenv("SIGNING_KEY_ACTIVE", activa)
        signing.reload_keys()
        tokens.append(signing.sign(b"payload"))
        assert tokens[-1].startswith(f"{activa}.")

    assert [signing.verify(b"payload", token) for token in tokens] == [True, True]


@pytest.mark.parametrize("origen", ["entorno", "settings"])
def test_legacy_signing_key(monkeypatch: pytest.MonkeyPatch, origen: str):
    """``SIGNING_KEY`` en ``.env`` llega a ``settings`` pero no a ``os.environ``: valen las dos."""
    clave = "legacy-secret-key-for-testing-purposes"
    monkeypatch.setattr(settings, "ENV", "prod")
    if origen == "entorno":
        monkeypatch.setenv("SIGNING_KEY", clave)
    else:
        monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr(clave))

    token = signing.sign(b"test")
    assert token.startswith("legacy.")
    assert signing.verify(b"test", token) is True


@pytest.mark.parametrize("entorno", ["prod", "staging"])
def test_fuera_de_dev_sin_clave_no_firma_con_la_efimera(
    monkeypatch: pytest.MonkeyPatch, entorno: str
) -> None:
    monkeypatch.setattr(settings, "ENV", entorno)
    with pytest.raises(RuntimeError, match="Sin claves de firma"):
        signing.sign(b"data")
    with pytest.raises(RuntimeError, match="Sin claves de firma"):
        signing.verify(b"data", "dev.AAAA")
