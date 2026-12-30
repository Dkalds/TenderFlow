"""Caché de respuestas de ``/meta``, ``POST /licitaciones/bulk-get`` y límite de ML."""

from __future__ import annotations

import asyncio
import csv
import io

import pytest

from api.concurrency import ml_limiter
from api.routes.meta import _FILTERS_CACHE_KEY
from db.repositories.licitaciones import LicitacionRepository
from shared.cache import API_NAMESPACE, cache_key, get_cache
from shared.concurrency import reset_limiters
from tests.escenarios import sembrar_licitacion


@pytest.fixture()
def cache_api():
    """El backend que usan las rutas (ver ``api/routes/meta.py``), vacío."""
    cache = get_cache(API_NAMESPACE)
    cache.clear()
    return cache


def test_cache_key_conserva_el_formato_de_lo_ya_escrito_en_redis():
    """Los digests y el namespace son el contrato: son las claves que
    ``api/routes/meta.py`` tiene escritas en producción, y cambiarlos equivale a
    vaciar el caché en el despliegue."""
    assert cache_key("meta", "filters") == "licsap:d59349030c97e81b"
    assert cache_key("meta", "last-extraction") == "licsap:f3870a67b6828544"
    assert API_NAMESPACE == "api"


def test_meta_filters_returns_xcache_header(client, auth, cache_api):
    r1 = client.get("/api/v1/meta/filters", headers=auth)
    assert r1.status_code == 200
    assert r1.headers.get("X-Cache") == "MISS"
    # Amarra ruta, namespace y clave, que viven en sitios distintos.
    assert cache_api.get(_FILTERS_CACHE_KEY) is not None

    r2 = client.get("/api/v1/meta/filters", headers=auth)
    assert r2.status_code == 200
    assert r2.headers.get("X-Cache") == "HIT"


@pytest.mark.parametrize("fecha", ["2026-09-01T10:00:00+00:00", None], ids=["fecha", "sin-corpus"])
def test_meta_last_extraction_sirve_del_cache(client, auth, cache_api, monkeypatch, fecha):
    """Sin cabecera ``X-Cache``, un HIT se distingue contando consultas. ``None``
    (corpus vacío) también se cachea: por eso se guarda un ``dict`` y no el valor."""
    consultas: list[None] = []
    monkeypatch.setattr(
        LicitacionRepository,
        "get_last_extraction_date",
        lambda _self: consultas.append(None) or fecha,
    )

    r1 = client.get("/api/v1/meta/last-extraction", headers=auth)
    r2 = client.get("/api/v1/meta/last-extraction", headers=auth)

    assert r1.status_code == r2.status_code == 200
    assert r1.json()["last_extraction"] == fecha
    assert r2.json() == r1.json()
    assert len(consultas) == 1, "la segunda llamada debía salir del caché"


def test_bulk_get_de_ids_inexistentes_no_devuelve_items_y_no_cuenta_repetidos(client, auth):
    r = client.post(
        "/api/v1/licitaciones/bulk-get",
        json={"ids": ["ID-001", "ID-001", "ID-002"]},
        headers=auth,
    )
    assert r.status_code == 200
    data = r.json()
    assert (data["requested"], data["count"], data["items"]) == (2, 0, [])


def test_bulk_get_requires_auth(client):
    r = client.post("/api/v1/licitaciones/bulk-get", json={"ids": ["ID-001"]})
    assert r.status_code in (401, 403)


def test_bulk_get_max_100_ids(client, auth):
    r = client.post(
        "/api/v1/licitaciones/bulk-get",
        json={"ids": [f"ID-{i:04d}" for i in range(101)]},
        headers=auth,
    )
    assert r.status_code == 422


def test_bulk_get_csv_neutraliza_las_formulas(client, auth):
    """El título lo escribe un tercero: en la hoja de cálculo no puede ser una fórmula."""
    sembrar_licitacion("CSV-1", "=HYPERLINK(1)")

    def pedir(id_externo: str) -> str:
        r = client.post(
            "/api/v1/licitaciones/bulk-get?format=csv", json={"ids": [id_externo]}, headers=auth
        )
        assert r.status_code == 200
        assert "text/csv" in r.headers["content-type"]
        assert "licitaciones_bulk.csv" in r.headers["content-disposition"]
        return r.text

    [fila] = csv.DictReader(io.StringIO(pedir("CSV-1")))
    assert (fila["id_externo"], fila["titulo"]) == ("CSV-1", "'=HYPERLINK(1)")

    # Sin filas, solo la cabecera.
    [cabecera] = pedir("NO-EXISTE").splitlines()
    assert cabecera.startswith("id_externo,titulo,")


def test_cursor_pagination_index_exists(db):
    """``(fecha_publicacion DESC, id_externo)`` sostiene la paginación por cursor."""
    with db.connect_read() as c:
        row = c.execute(
            "SELECT indexname FROM pg_indexes WHERE indexname = 'idx_lic_cursor'"
        ).fetchone()

    assert row is not None


def test_run_ml_capacity_limiter_is_2():
    async def _check():
        reset_limiters()
        return ml_limiter().total_tokens

    assert asyncio.run(_check()) == 2
