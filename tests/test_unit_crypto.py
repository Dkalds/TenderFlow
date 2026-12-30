"""``shared/crypto.py``: derivación de secretos de webhook y cifrado TOTP."""

from __future__ import annotations

import re

import pytest
from cryptography.fernet import Fernet

from shared.crypto import (
    DERIVED_SECRET_SENTINEL,
    TOTPDecryptionError,
    decrypt_totp_secret,
    derive_webhook_secret,
    encrypt_totp_secret,
    is_derived_secret,
    is_encrypted,
    reload_encryption_key,
)

_CLAVE = "test-master-key-32chars-long!!!!!"  # pragma: allowlist secret


@pytest.mark.parametrize(
    ("material", "esperado"),
    [
        (None, "jtiwB7tU7b4qRu8NnAdPSr7KAE7hn7fVe1HjaBS7Is4"),  # pragma: allowlist secret
        ("mat", "TUF8OZyr_q-xSuu-u3VerDXolvBHv_KV7ypXp8RG_MA"),  # pragma: allowlist secret
    ],
    ids=["v1", "v2_rotado"],
)
def test_la_derivacion_no_cambia_entre_versiones(material: str | None, esperado: str):
    """El cliente ya tiene su secreto: otra derivación le rompe todas las firmas."""
    assert derive_webhook_secret(_CLAVE, 1, material) == esperado


def test_el_secreto_del_webhook_depende_de_la_clave_y_del_id():
    secreto = derive_webhook_secret(_CLAVE, 1)

    assert re.fullmatch(r"[A-Za-z0-9_-]+", secreto)
    assert derive_webhook_secret(_CLAVE, 2) != secreto
    assert derive_webhook_secret("otra" + _CLAVE, 1) != secreto


def test_sin_clave_no_se_deriva_ningun_secreto():
    with pytest.raises(ValueError, match="must not be empty"):
        derive_webhook_secret("", 1)


@pytest.mark.parametrize(
    ("valor", "derivado"),
    [
        (DERIVED_SECRET_SENTINEL, True),
        ("derived:v1", True),  # el valor ya guardado en las filas existentes
        ("derived:v2", True),
        ("abc123random", False),
    ],
)
def test_is_derived_secret(valor: str, derivado: bool):
    assert is_derived_secret(valor) is derivado


@pytest.fixture()
def usar_clave(monkeypatch):
    """Cambia ``TOTP_ENCRYPTION_KEY``; la caché queda limpia antes y después."""

    def _usar(clave: str, env: str = "dev") -> None:
        monkeypatch.setenv("TOTP_ENCRYPTION_KEY", clave)
        monkeypatch.setenv("ENV", env)
        reload_encryption_key()

    _usar(Fernet.generate_key().decode())
    yield _usar
    reload_encryption_key()


@pytest.mark.usefixtures("usar_clave")
def test_cifrar_y_descifrar():
    secreto = "JBSWY3DPEHPK3PXP"  # pragma: allowlist secret
    cifrado = encrypt_totp_secret(secreto)

    assert is_encrypted(cifrado)
    assert not is_encrypted(secreto)
    assert not is_encrypted("")
    assert decrypt_totp_secret(cifrado) == secreto
    # Fernet incluye timestamp e IV: cada cifrado es único.
    assert encrypt_totp_secret(secreto) != cifrado


def test_un_token_invalido_o_de_otra_clave_no_se_descifra(usar_clave):
    cifrado = encrypt_totp_secret("SECRET123")
    with pytest.raises(TOTPDecryptionError):
        decrypt_totp_secret("not-a-valid-fernet-token")

    usar_clave(Fernet.generate_key().decode())
    with pytest.raises(TOTPDecryptionError):
        decrypt_totp_secret(cifrado)


def test_en_dev_sin_clave_se_usa_una_efimera_y_se_avisa(usar_clave):
    usar_clave("", env="dev")
    with pytest.warns(UserWarning, match="clave efímera"):
        cifrado = encrypt_totp_secret("TESTSECRET")
    assert decrypt_totp_secret(cifrado) == "TESTSECRET"


def test_en_prod_sin_clave_no_se_cifra(usar_clave):
    usar_clave("", env="prod")
    with pytest.raises(RuntimeError, match="TOTP_ENCRYPTION_KEY no configurada"):
        encrypt_totp_secret("FAIL")
