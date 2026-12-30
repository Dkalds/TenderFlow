"""Contrato de autenticación por API key de la superficie Analytics."""

from __future__ import annotations

from typing import Any

import pytest

from tests.claves import clave_de_prueba


def _get(client, ruta: str, *, scopes: str, **params: Any):
    return client.get(
        f"/api/v1/analytics/{ruta}",
        params=params,
        headers={"X-API-Key": clave_de_prueba("analytics", scopes=scopes)},
    )


def _json_con_clave_de_analytics(client, ruta: str, **params: Any) -> dict[str, Any]:
    response = _get(client, ruta, scopes="analytics:read", **params)
    assert response.status_code == 200, response.text
    return response.json()


def test_quality_acepta_una_clave_de_analytics(client):
    _json_con_clave_de_analytics(client, "quality")


def test_source_freshness_responde_con_clave_de_analytics(client):
    cuerpo = _json_con_clave_de_analytics(client, "source-freshness")

    assert cuerpo["total_sources"] == len(cuerpo["sources"])
    assert 0 <= cuerpo["healthy_sources"] <= cuerpo["total_sources"]
    assert cuerpo["generated_at"]


def test_trends_cpv_responde_con_clave_de_analytics(client):
    """Sin corpus no hay series, pero la forma del contrato se mantiene."""
    cuerpo = _json_con_clave_de_analytics(client, "trends-cpv", top_n=5)

    assert set(cuerpo) >= {"series_by_cpv", "top_cpv_by_importe", "summary"}
    assert len(cuerpo["series_by_cpv"]) <= 5


@pytest.mark.parametrize("ruta", ["quality", "source-freshness", "trends-cpv"])
def test_rechaza_una_clave_sin_scope_de_analytics(client, ruta):
    assert _get(client, ruta, scopes="data:read").status_code == 403
