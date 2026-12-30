"""Tests básicos de /api/v1/competitive con la BD vacía."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("ruta", "resto"),
    [
        ("renovaciones", {}),
        ("renovaciones/resumen", {}),
        ("bajas", {"group_by": "empresa"}),
        ("cuota", {}),
        ("hhi", {"segment_by": "cpv"}),
        ("watchlist", {}),
    ],
)
def test_listados_vacios(client, auth, ruta, resto):
    r = client.get(f"/api/v1/competitive/{ruta}", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["items"] == []
    assert resto.items() <= data.items()


def test_renovaciones_resumen_incluye_totales(client, auth):
    """Las cifras del dataset completo las da el servidor, no el cliente sumando la página."""
    r = client.get("/api/v1/competitive/renovaciones/resumen", headers=auth)
    assert r.json()["totales"]["contratos_venciendo"] == 0
    assert r.json()["totales"]["importe_en_juego"] == 0


def test_adjudicaciones_de_una_empresa_sin_ninguna(client, auth):
    r = client.get(
        "/api/v1/competitive/empresas/99999/adjudicaciones?sort=importe_desc", headers=auth
    )
    assert r.status_code == 200
    assert r.json() == {"items": [], "total": 0, "limit": 25, "offset": 0}


@pytest.mark.parametrize(
    ("ruta", "status"),
    [
        ("bajas/referencia?organo=OrganoX&cpv=72", 200),
        ("bajas?group_by=INVALIDO", 422),
        ("empresas/99999/perfil", 404),
    ],
)
def test_codigo_de_respuesta(client, auth, ruta, status):
    assert client.get(f"/api/v1/competitive/{ruta}", headers=auth).status_code == status


def test_vigilar_una_empresa_que_no_existe(client, auth):
    r = client.post(
        "/api/v1/competitive/watchlist",
        json={"empresa_id": 99999, "frequency": "daily"},
        headers=auth,
    )
    assert r.status_code == 404


def test_watchlist_sin_auth(client):
    r = client.get("/api/v1/competitive/watchlist")
    assert r.status_code in (401, 403)
