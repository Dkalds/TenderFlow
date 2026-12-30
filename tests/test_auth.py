"""Tests para api/auth.py — hashing, creación, revocación y scope checks."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from api import auth
from config import settings
from db.repositories.api_keys import ApiKeyRepository
from tests.claves import clave_de_prueba

_RAW = "test-key-12345"


@pytest.mark.parametrize(
    ("secreto", "esperado"),
    [
        ("", hashlib.sha256(_RAW.encode()).hexdigest()),
        ("supersecret", hmac.new(b"supersecret", _RAW.encode(), hashlib.sha256).hexdigest()),
    ],
    ids=["sha256 sin secreto", "hmac con secreto"],
)
def test_hash_api_key(monkeypatch, secreto, esperado):
    monkeypatch.setattr(settings, "API_HMAC_SECRET", SecretStr(secreto))
    assert auth.hash_api_key(_RAW) == esperado


@pytest.mark.parametrize(
    ("scopes", "pedido", "concede"),
    [
        ({"*"}, "admin", True),
        ({"*"}, "nonexistent", True),
        ({"read", "webhooks:read"}, "read", True),
        ({"read", "webhooks:read"}, "webhooks:read", True),
        ({"read"}, "admin", False),
        ({"read"}, "webhooks:write", False),
    ],
)
def test_auth_context_has_scope(scopes, pedido, concede):
    ctx = auth.AuthContext(key_hash="abc", key_id=1, scopes=frozenset(scopes))
    assert ctx.has_scope(pedido) is concede


def test_una_clave_creada_se_puede_revocar(api_db):
    clave = auth.hash_api_key(clave_de_prueba("revoke-test"))

    assert auth.revoke_api_key("0" * 64) is False
    assert ApiKeyRepository().get_by_hash(clave) is not None
    assert auth.revoke_api_key(clave) is True
    assert ApiKeyRepository().get_by_hash(clave) is None


# Ninguna clave nace sin dueño ni sin caducidad. Sin Postgres: la comprobación va
# antes de escribir, y el INSERT se sustituye para ver qué llegaría a la tabla.


@pytest.fixture()
def insertar(monkeypatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(auth.auth_service, "insert_api_key", doble)
    return doble


@pytest.mark.parametrize("env", ["dev", "staging", "prod"])
@pytest.mark.parametrize("dueno", [0, -1])
def test_create_api_key_sin_dueno_falla_en_cualquier_entorno(monkeypatch, insertar, env, dueno):
    monkeypatch.setattr(settings, "ENV", env)

    with pytest.raises(ValueError, match="dueño"):
        auth.create_api_key("sin-dueno", user_id=dueno)
    insertar.assert_not_called()


def test_create_api_key_sin_user_id_es_type_error():
    """`user_id` es obligatorio y solo por nombre: olvidarlo es un TypeError."""
    with pytest.raises(TypeError):
        auth.create_api_key("sin-dueno")  # type: ignore[call-arg]  # es justo lo que se prueba


@pytest.mark.parametrize(
    ("ttl", "dias"),
    [({}, settings.API_KEY_DEFAULT_TTL_DAYS), ({"expires_days": 30}, 30)],
    ids=["por-defecto", "la-pedida"],
)
def test_create_api_key_guarda_la_caducidad_pedida_o_la_de_por_defecto(insertar, ttl, dias):
    antes = datetime.now(UTC)
    auth.create_api_key("con-dueno", user_id=7, **ttl)

    insertar.assert_called_once()
    fila = insertar.call_args.kwargs
    assert fila["user_id"] == 7
    caduca = datetime.fromisoformat(str(fila["expires_at"]))
    esperado = antes + timedelta(days=dias)
    assert abs((caduca - esperado).total_seconds()) < 60


def test_create_api_key_rechaza_caducidad_por_encima_del_tope(insertar):
    with pytest.raises(ValueError):
        auth.create_api_key("perpetua", user_id=7, expires_days=settings.API_KEY_MAX_TTL_DAYS + 1)


@pytest.mark.parametrize(
    ("user_id", "expires_at", "falta"),
    [(0, "2099-01-01T00:00:00+00:00", "dueño"), (7, "", "caducidad")],
)
def test_repositorio_rechaza_insertar_sin_dueno_o_sin_caducidad(user_id, expires_at, falta):
    """El único INSERT de producción también lo comprueba, antes de conectar."""
    with pytest.raises(ValueError, match=falta):
        ApiKeyRepository().insert(
            key_hash="h" * 64,
            name="x",
            scopes="*",
            prefix="abcdefgh",
            user_id=user_id,
            expires_at=expires_at,
        )
