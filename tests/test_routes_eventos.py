"""Tests para GET /api/v1/licitaciones/{id}/eventos y GET /api/v1/eventos."""

from __future__ import annotations

import pytest

from tests.escenarios import sembrar_licitacion


def test_eventos_timeline(client, auth):
    sembrar_licitacion("EV001", "Test licitacion")
    ruta = "/api/v1/licitaciones/EV001/eventos"

    assert client.get(ruta).status_code in (401, 403)
    r = client.get(ruta, headers=auth)
    assert r.status_code == 200
    assert r.json()["licitacion_id"] == "EV001"
    # Puede traer el hito de publicación, derivado del propio expediente.
    assert isinstance(r.json()["items"], list)

    ausente = client.get("/api/v1/licitaciones/NOPE-999/eventos", headers=auth)
    assert ausente.status_code == 404
    assert "no encontrada" in ausente.json()["detail"].lower()


@pytest.mark.parametrize(
    "consulta", ["tipo=INVALIDO", "dias=0", "fecha_desde=ayer", "importe_min=-1"]
)
def test_eventos_feed_rechaza_parametros_invalidos(client, auth, consulta):
    assert client.get(f"/api/v1/eventos?{consulta}", headers=auth).status_code == 422


def test_eventos_feed_sin_filtros(client, auth):
    r = client.get("/api/v1/eventos", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert "dias" in data
    assert isinstance(data["items"], list)
    assert isinstance(data["por_tipo"], list)
    assert data["total"] == sum(t["n"] for t in data["por_tipo"])


@pytest.mark.parametrize(
    "tipo",
    [
        "adjudicacion",
        "formalizacion",
        "modificacion",
        "prorroga",
        "anulacion",
        "cambio_estado",
        "recurso",
    ],
)
def test_eventos_feed_tipos_validos(client, auth, tipo):
    r = client.get(f"/api/v1/eventos?tipo={tipo}&dias=30", headers=auth)
    assert r.status_code == 200
    assert r.json()["dias"] == 30


def test_eventos_feed_acepta_el_ambito_global(client, auth):
    """Los filtros generales del Resumen viajan al feed sin romperlo."""
    r = client.get(
        "/api/v1/eventos?ccaa=Madrid&tecnologia=SAP&estado=PUB&importe_min=1000"
        "&solo_abiertas=true&q=mantenimiento&fecha_desde=2026-01-01&fecha_hasta=2026-12-31",
        headers=auth,
    )
    assert r.status_code == 200
    assert isinstance(r.json()["items"], list)
