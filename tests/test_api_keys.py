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


def test_update_last_used_solo_toca_esa_clave(tmp_db):
    dueno = dueno_de_prueba()
    for nombre in ("usada", "quieta"):
        clave_de_prueba(nombre, user_id=dueno)
    ids = {fila["name"]: fila["id"] for fila in _repo.get_all_for_user(dueno)}

    def _sin_usar() -> set[str]:
        return {f["name"] for f in _repo.get_all_for_user(dueno) if f["last_used"] is None}

    _repo.update_last_used(99999)  # un id que no existe ni lanza ni toca ninguna
    assert _sin_usar() == {"usada", "quieta"}
    _repo.update_last_used(ids["usada"])
    assert _sin_usar() == {"quieta"}


def test_cada_persona_solo_ve_sus_claves(tmp_db):
    ana, luis = dueno_de_prueba("ana"), dueno_de_prueba("luis")
    clave_de_prueba("de-ana", user_id=ana)
    clave_de_prueba("de-luis", user_id=luis)

    assert [f["name"] for f in _repo.get_all_for_user(ana)] == ["de-ana"]
    assert [f["name"] for f in _repo.get_all_for_user(luis)] == ["de-luis"]
    assert _repo.get_all_for_user(99999) == []
