"""``ApiKeyRepository`` contra Postgres. Las claves se emiten por ``create_api_key``."""

from __future__ import annotations

from api.auth import hash_api_key
from db.repositories.api_keys import ApiKeyRepository
from tests.claves import clave_de_prueba, dueno_de_prueba

_repo = ApiKeyRepository()


def test_cada_clave_es_distinta_y_se_encuentra_por_su_hash(tmp_db):
    dueno = dueno_de_prueba()
    claves = {
        scopes: clave_de_prueba("clave", scopes=scopes, user_id=dueno)
        for scopes in ("read:licitaciones", "ask:read")
    }
    assert len(set(claves.values())) == 2
    for scopes, clave in claves.items():
        fila = _repo.get_by_hash(hash_api_key(clave))
        assert fila is not None
        assert (fila["user_id"], fila["scopes"]) == (dueno, scopes)
    assert _repo.get_by_hash("nonexistent_hash_abc123") is None


def test_revocar_es_idempotente(tmp_db):
    clave = hash_api_key(clave_de_prueba("revocada"))
    fila = _repo.get_by_hash(clave)
    assert fila is not None
    for _ in range(2):
        assert _repo.revoke_by_id(fila["id"]) is not None
        assert _repo.get_by_hash(clave) is None
    assert _repo.revoke_by_id(99999) is None


def test_update_last_used(tmp_db):
    dueno = dueno_de_prueba()
    clave_de_prueba("usada", user_id=dueno)
    (fila,) = _repo.get_all_for_user(dueno)
    assert fila["last_used"] is None

    _repo.update_last_used(fila["id"])
    _repo.update_last_used(99999)  # un id que no existe no lanza

    assert _repo.get_all_for_user(dueno)[0]["last_used"] is not None
    assert _repo.get_all_for_user(999) == []
