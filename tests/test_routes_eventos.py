"""Tests para GET /api/v1/licitaciones/{id}/eventos."""

from __future__ import annotations

from tests.escenarios import sembrar_licitacion


def test_eventos_timeline(client, auth):
    sembrar_licitacion("EV001", "Test licitacion", fecha_publicacion="2026-01-01")
    ruta = "/api/v1/licitaciones/EV001/eventos"

    assert client.get(ruta).status_code in (401, 403)
    r = client.get(ruta, headers=auth)
    assert r.status_code == 200
    assert r.json()["licitacion_id"] == "EV001"
    # Sin eventos materializados queda el hito implícito: la publicación.
    [hito] = r.json()["items"]
    assert (hito["fecha"], hito["tipo"], hito["detalle"]) == (
        "2026-01-01",
        "publicacion",
        "Test licitacion",
    )

    ausente = client.get("/api/v1/licitaciones/NOPE-999/eventos", headers=auth)
    assert ausente.status_code == 404
    assert "no encontrada" in ausente.json()["detail"].lower()
