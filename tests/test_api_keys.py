"""Tests for db/repositories/api_keys.py.

Las claves se emiten por `create_api_key` (vía `tests.claves`): el repositorio
ya no tiene un `create()` propio, que las dejaba sin dueño ni caducidad.
"""

from __future__ import annotations

import pytest

from api.auth import hash_api_key
from tests.claves import clave_de_prueba, dueno_de_prueba


@pytest.fixture()
def db(tmp_db):
    yield tmp_db[0]


@pytest.fixture()
def repo(db):
    from db.repositories.api_keys import ApiKeyRepository

    return ApiKeyRepository()


# ── emisión ────────────────────────────────────────────────────────────────────


def test_create_different_keys_each_time(db, repo):
    raw1 = clave_de_prueba("key-1")
    raw2 = clave_de_prueba("key-2")
    assert raw1 != raw2


def test_create_with_custom_scopes(db, repo):
    user_id = dueno_de_prueba()
    raw = clave_de_prueba("scoped-key", scopes="read:licitaciones", user_id=user_id)
    result = repo.get_by_hash(hash_api_key(raw))
    assert result is not None
    assert (result["scopes"], result["user_id"]) == ("read:licitaciones", user_id)


# ── get_by_hash ───────────────────────────────────────────────────────────────


def test_get_by_hash_returns_active_key(db, repo):
    raw = clave_de_prueba("active-key")
    key_hash = hash_api_key(raw)
    result = repo.get_by_hash(key_hash)
    assert result is not None
    assert "id" in result


def test_get_by_hash_returns_none_for_unknown_hash(db, repo):
    result = repo.get_by_hash("nonexistent_hash_abc123")
    assert result is None


def test_get_by_hash_returns_none_after_revoke(db, repo):
    raw = clave_de_prueba("revoked-key")
    key_hash = hash_api_key(raw)
    repo.revoke(key_hash)
    result = repo.get_by_hash(key_hash)
    assert result is None


# ── revoke ────────────────────────────────────────────────────────────────────


def test_revoke_returns_true_for_existing_key(db, repo):
    raw = clave_de_prueba("to-revoke")
    key_hash = hash_api_key(raw)
    assert repo.revoke(key_hash) is True


def test_revoke_returns_false_for_nonexistent_key(db, repo):
    assert repo.revoke("no_such_hash_xyz") is False


def test_revoke_is_idempotent(db, repo):
    raw = clave_de_prueba("revoke-twice")
    key_hash = hash_api_key(raw)
    repo.revoke(key_hash)
    # Second revoke: key still inactive; get_by_hash must return None both times
    repo.revoke(key_hash)  # should not raise
    assert repo.get_by_hash(key_hash) is None


# ── update_last_used ──────────────────────────────────────────────────────────


def test_update_last_used_solo_toca_esa_clave(db, repo):
    user_id = dueno_de_prueba()
    usada = clave_de_prueba("usada", user_id=user_id)
    clave_de_prueba("quieta", user_id=user_id)

    def ultimo_uso():
        return {k["name"]: k["last_used"] for k in repo.get_all_for_user(user_id)}

    repo.update_last_used(99999)  # un id que no existe no falla ni toca ninguna
    assert ultimo_uso() == {"usada": None, "quieta": None}

    repo.update_last_used(repo.get_by_hash(hash_api_key(usada))["id"])
    assert ultimo_uso()["usada"] is not None
    assert ultimo_uso()["quieta"] is None


# ── get_all_for_user ──────────────────────────────────────────────────────────


def test_get_all_for_user_solo_lleva_las_suyas(db, repo):
    ana, luis = dueno_de_prueba("ana"), dueno_de_prueba("luis")
    clave_de_prueba("de-ana", user_id=ana)
    clave_de_prueba("de-luis", user_id=luis)

    assert [k["name"] for k in repo.get_all_for_user(ana)] == ["de-ana"]
    assert [k["name"] for k in repo.get_all_for_user(luis)] == ["de-luis"]
    assert repo.get_all_for_user(99999) == []
