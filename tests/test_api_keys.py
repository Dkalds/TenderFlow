"""``ApiKeyRepository`` contra Postgres. Las claves se emiten por ``create_api_key``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from api.auth import hash_api_key
from config import settings
from db.database import connect
from db.repositories.api_keys import MAX_CLAVES_VIVAS, ApiKeyRepository
from scripts.rotate_api_keys import rotate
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


@pytest.mark.parametrize("dias_de_vida", [90, 3, -1])
def test_rotar_conserva_los_permisos_aunque_la_clave_este_por_caducar(tmp_db, capsys, dias_de_vida):
    dueno = dueno_de_prueba()
    vieja = clave_de_prueba("erp", user_id=dueno, scopes="ask:read")
    fila = _repo.get_by_hash(hash_api_key(vieja))
    assert fila is not None
    caduca = (datetime.now(UTC) + timedelta(days=dias_de_vida)).isoformat()
    with connect() as c:
        c.execute("UPDATE api_keys SET expires_at = %s WHERE id = %s", (caduca, fila["id"]))

    assert rotate("erp", dueno, grace_days=7) == 0

    nueva = _repo.get_by_hash(_token_emitido(capsys))
    assert nueva is not None and nueva["scopes"] == "ask:read"


def _caducidades(user_id: int) -> set[str]:
    return {str(fila["expires_at"]) for fila in _repo.get_all_for_user(user_id)}


def test_rotar_acorta_la_vieja_y_no_la_nueva(tmp_db, capsys):
    dueno = dueno_de_prueba()
    clave_de_prueba("erp", user_id=dueno)

    assert rotate("erp", dueno, grace_days=7) == 0

    dentro_de_30_dias = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    vieja, nueva = sorted(_caducidades(dueno))
    assert vieja < dentro_de_30_dias < nueva


def test_si_no_cabe_otra_clave_rotar_no_toca_la_que_habia(tmp_db, capsys):
    dueno = dueno_de_prueba()
    for n in range(MAX_CLAVES_VIVAS):
        clave_de_prueba(f"clave-{n}", user_id=dueno)
    antes = _caducidades(dueno)

    assert rotate("clave-0", dueno, grace_days=7) == 1

    assert _caducidades(dueno) == antes
    salida = capsys.readouterr()
    assert "NEW_API_KEY" not in salida.out
    assert "Revoca una" in salida.err


def test_una_primera_emision_no_abre_toda_la_cuenta(tmp_db, capsys):
    rotate("nueva", dueno_de_prueba(), grace_days=7)

    emitida = _repo.get_by_hash(_token_emitido(capsys))
    assert emitida is not None and emitida["scopes"] == settings.API_KEY_DEFAULT_SCOPES


def _token_emitido(capsys) -> str:
    salida = dict(li.split("=", 1) for li in capsys.readouterr().out.splitlines() if "=" in li)
    return hash_api_key(salida["NEW_API_KEY"])
