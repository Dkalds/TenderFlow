"""Contrato de autenticación por API key de la superficie Analytics."""

from __future__ import annotations

import pytest

from tests.claves import clave_de_prueba


@pytest.mark.parametrize("ruta", ["quality", "source-freshness", "trends-cpv"])
def test_analytics_rechaza_una_clave_sin_scope_de_analytics(client, api_db, ruta):
    token = clave_de_prueba("sin-analytics", scopes="data:read")

    response = client.get(f"/api/v1/analytics/{ruta}", headers={"X-API-Key": token})

    assert response.status_code == 403, response.text


def test_analytics_accepts_owned_api_key_with_analytics_scope(client, api_db):
    token = clave_de_prueba("analytics", scopes="analytics:read")

    response = client.get(
        "/api/v1/analytics/quality",
        headers={"X-API-Key": token},
    )

    assert response.status_code == 200, response.text


def test_source_freshness_responde_con_clave_de_analytics(client, api_db):
    """El panel de Ops la sondea cada 5 min: forma del informe por fuente."""
    token = clave_de_prueba("analytics", scopes="analytics:read")

    response = client.get("/api/v1/analytics/source-freshness", headers={"X-API-Key": token})

    assert response.status_code == 200, response.text
    cuerpo = response.json()
    assert cuerpo["total_sources"] == len(cuerpo["sources"])
    assert 0 <= cuerpo["healthy_sources"] <= cuerpo["total_sources"]
    assert cuerpo["generated_at"]


def test_trends_cpv_responde_con_clave_de_analytics(client, api_db):
    """Sin corpus no hay series, pero la forma del contrato se mantiene."""
    token = clave_de_prueba("analytics", scopes="analytics:read")

    response = client.get(
        "/api/v1/analytics/trends-cpv",
        params={"top_n": 5},
        headers={"X-API-Key": token},
    )

    assert response.status_code == 200, response.text
    cuerpo = response.json()
    assert set(cuerpo) >= {"series_by_cpv", "top_cpv_by_importe", "summary"}
    assert len(cuerpo["series_by_cpv"]) <= 5
