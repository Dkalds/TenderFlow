"""Revocar y rotar una clave propia, y lo que el listado necesita para decidirlo."""

from __future__ import annotations

import pytest

from tests.escenarios import Sesion, abrir_sesion
from tests.recorridos import exigir, maquina

LICITACIONES = "/api/v1/licitaciones"


@pytest.fixture()
def sesion(client) -> Sesion:
    return abrir_sesion("claves@example.com", client)


def _crear(sesion: Sesion, nombre: str = "Integración") -> tuple[int, str]:
    creada = exigir(sesion.post("/me/keys", json={"name": nombre}), 201)
    return int(creada["id"]), str(creada["api_key"])


def _claves(sesion: Sesion) -> list[dict]:
    return exigir(sesion.get("/me/keys"))["items"]


def test_revocar_una_clave_la_apaga_y_el_listado_lo_dice(sesion):
    key_id, token = _crear(sesion)
    exigir(maquina(token).get(LICITACIONES))

    exigir(sesion.delete(f"/me/keys/{key_id}"), 204)

    exigir(maquina(token).get(LICITACIONES), 401)
    (fila,) = _claves(sesion)
    assert fila["id"] == key_id
    assert fila["is_active"] is False
    # Pulsar dos veces o desde dos pestañas no es un error: ya está revocada.
    exigir(sesion.delete(f"/me/keys/{key_id}"), 204)


def test_la_clave_de_otro_no_se_puede_revocar(sesion):
    """404 y no 403: distinguirlos diría si el id existe."""
    key_id, token = _crear(sesion)
    otra = abrir_sesion("otra-persona@example.com")

    exigir(otra.delete(f"/me/keys/{key_id}"), 404)
    exigir(otra.delete("/me/keys/999999"), 404)
    exigir(maquina(token).get(LICITACIONES))


def test_una_clave_no_revoca_claves(sesion):
    """Con una clave filtrada no se puede tumbar la integración buena."""
    buena, _ = _crear(sesion, "Buena")
    _, filtrada = _crear(sesion, "Filtrada")

    resp = maquina(filtrada).delete(f"/api/v1/me/keys/{buena}")

    assert resp.status_code in (401, 403), resp.text
    assert all(c["is_active"] for c in _claves(sesion))


def test_el_listado_dice_cuando_se_uso_cada_clave(sesion):
    usada, token = _crear(sesion, "Usada")
    quieta, _ = _crear(sesion, "Quieta")
    exigir(maquina(token).get(LICITACIONES))

    ultimo_uso = {c["id"]: c["last_used"] for c in _claves(sesion)}

    assert ultimo_uso[usada]
    assert ultimo_uso[quieta] is None


def test_rotar_nombra_la_nueva_en_castellano_y_sin_acumular(sesion):
    key_id, _ = _crear(sesion, "CRM")

    exigir(sesion.post("/me/keys/rotate", params={"key_id": key_id}), 201)
    nueva = next(c for c in _claves(sesion) if c["id"] != key_id)
    assert nueva["name"] == "CRM (rotada)"

    exigir(sesion.post("/me/keys/rotate", params={"key_id": nueva["id"]}), 201)
    assert sorted(c["name"] for c in _claves(sesion)) == ["CRM", "CRM (rotada)", "CRM (rotada)"]
