"""Las claves de API de la instancia, contra Postgres (CU-20)."""

from __future__ import annotations

import pytest

from db.database import connect, connect_read, now_utc_iso
from tests.claves import clave_de_prueba, dueno_de_prueba

RUTA = "/api/v1/admin/api-keys"


@pytest.fixture()
def admin(api_db) -> tuple[int, dict[str, str]]:
    """``(user_id, cabeceras)`` de un administrador con clave propia."""
    admin_id = dueno_de_prueba("admin", admin=True)
    return admin_id, {"X-API-Key": clave_de_prueba("admin-ops", scopes="*", user_id=admin_id)}


def _insertar_clave_legada(nombre: str) -> int:
    """Una clave como las heredadas: activa, sin dueño y sin caducidad.

    v183 las prohíbe y v192 valida la restricción: hay que quitarla y volver a ponerla
    ``NOT VALID``. Cambia el DDL, y por eso quien lo llama va con ``schema_propio``.
    """
    restriccion = "ck_api_keys_activa_con_dueno"
    with connect() as c:
        c.execute(f"ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS {restriccion}")
        fila = c.execute(
            "INSERT INTO api_keys (key_hash, name, created_at, is_active) "
            "VALUES (%s, %s, %s, 1) RETURNING id",
            (f"legacy-{nombre}-" + "0" * 40, nombre, now_utc_iso()),
        ).fetchone()
        c.execute(
            f"ALTER TABLE api_keys ADD CONSTRAINT {restriccion} CHECK "
            "(is_active = 0 OR (user_id IS NOT NULL AND expires_at IS NOT NULL)) NOT VALID"
        )
    return int(fila[0])


@pytest.mark.schema_propio
def test_admin_lista_todas_las_claves_sin_secretos(client, admin):
    """CU-20 — el administrador ve las claves de otros y las que no tienen dueño."""
    _, cabeceras = admin
    ana = dueno_de_prueba("ana")
    clave_de_prueba("integración de Ana", user_id=ana)
    legada_id = _insertar_clave_legada("legada-sin-dueno")

    resp = client.get(RUTA, headers=cabeceras)

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    por_nombre = {item["name"]: item for item in cuerpo["items"]}
    assert por_nombre["integración de Ana"]["user_id"] == ana
    assert por_nombre["integración de Ana"]["owner_email"].startswith("ana-")
    assert por_nombre["integración de Ana"]["expires_at"]
    legada = por_nombre["legada-sin-dueno"]
    assert legada["id"] == legada_id
    assert legada["user_id"] is None
    assert legada["expires_at"] is None
    assert legada["estado"] == "activa"
    assert cuerpo["resumen"]["activas_sin_dueno"] == 1
    assert cuerpo["resumen"]["activas_sin_caducidad"] == 1
    assert cuerpo["resumen"]["total"] == 3
    assert "legacy-" not in resp.text
    assert cabeceras["X-API-Key"] not in resp.text


def test_quien_no_es_admin_no_ve_las_claves(client):
    resp = client.get(RUTA, headers={"X-API-Key": clave_de_prueba("curioso", scopes="*")})
    assert resp.status_code == 403


def test_admin_revoca_una_clave_ajena_y_queda_auditado(client, admin):
    """CU-20 — revocar una clave ajena la apaga y deja el actor en audit_log."""
    admin_id, cabeceras = admin
    ana = dueno_de_prueba("ana")
    de_ana = {"X-API-Key": clave_de_prueba("de Ana", scopes="data:read", user_id=ana)}
    assert client.get("/api/v1/licitaciones", headers=de_ana).status_code == 200

    def _fila_de_ana():
        items = client.get(RUTA, headers=cabeceras).json()["items"]
        [fila] = [item for item in items if item["name"] == "de Ana"]
        return fila

    clave_id = _fila_de_ana()["id"]
    resp = client.delete(f"{RUTA}/{clave_id}", headers=cabeceras)

    assert resp.status_code == 200, resp.text
    assert resp.json()["estado"] == "revocada"
    assert resp.json()["user_id"] == ana
    assert _fila_de_ana()["estado"] == "revocada"
    assert client.get("/api/v1/licitaciones", headers=de_ana).status_code == 401
    with connect_read() as c:
        auditoria = c.execute(
            "SELECT user_id FROM audit_log WHERE action = 'api_key.revoked' "
            "AND detail LIKE %s ORDER BY id DESC LIMIT 1",
            (f"%resource=api_key:{clave_id} |%",),
        ).fetchone()
    assert auditoria is not None
    assert auditoria[0] == admin_id


@pytest.mark.schema_propio
def test_revocar_una_clave_legada_sin_dueno(client, admin):
    _, cabeceras = admin
    legada_id = _insertar_clave_legada("legada")

    resp = client.delete(f"{RUTA}/{legada_id}", headers=cabeceras)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"id": legada_id, "name": "legada", "user_id": None, "estado": "revocada"}
    resumen = client.get(RUTA, headers=cabeceras).json()["resumen"]
    assert resumen["activas_sin_dueno"] == 0


def test_revocar_inexistente_es_404_y_no_toca_las_demas(client, admin):
    assert client.delete(f"{RUTA}/987654", headers=admin[1]).status_code == 404
    [propia] = client.get(RUTA, headers=admin[1]).json()["items"]
    assert (propia["name"], propia["estado"]) == ("admin-ops", "activa")
