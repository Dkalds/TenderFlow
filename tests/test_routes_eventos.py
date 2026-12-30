"""Tests para GET /api/v1/licitaciones/{id}/eventos."""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Helpers de seed
# ---------------------------------------------------------------------------


def _seed_licitacion(id_externo: str) -> None:
    import db.database as db_mod

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, estado, fecha_publicacion, fecha_extraccion) "
            "VALUES (%s,%s,%s,%s,%s)",
            (id_externo, "Test licitacion", "PUB", "2026-01-01", "2026-01-01"),
        )


# ---------------------------------------------------------------------------
# GET /licitaciones/{id}/eventos — timeline
# ---------------------------------------------------------------------------


def test_eventos_timeline_no_existe(client, auth):
    """Licitacion inexistente → 404."""
    r = client.get("/api/v1/licitaciones/NOPE-999/eventos", headers=auth)
    assert r.status_code == 404
    assert "no encontrada" in r.json()["detail"].lower()


def test_eventos_timeline_sin_eventos_trae_la_publicacion(client, auth):
    """Sin eventos materializados queda el hito implícito: la publicación."""
    _seed_licitacion("EV001")
    r = client.get("/api/v1/licitaciones/EV001/eventos", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["licitacion_id"] == "EV001"
    [hito] = data["items"]
    assert (hito["fecha"], hito["tipo"], hito["detalle"]) == (
        "2026-01-01",
        "publicacion",
        "Test licitacion",
    )


def test_eventos_timeline_sin_auth(client):
    """Sin cabecera de autenticacion → 401 o 403."""
    _seed_licitacion("EV002")
    r = client.get("/api/v1/licitaciones/EV002/eventos")
    assert r.status_code in (401, 403)
