"""Cotas de coste de la superficie anónima ``/publico``: cuándo se paga una consulta.

Sin base de datos: qué devuelve cada consulta lo cubren ``test_routes_publico.py`` y
``test_publico_repository.py``.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from typing import Any
from unittest.mock import Mock

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.concurrency as concurrencia
from api.routes import publico
from shared.concurrency import PUBLICO_TOKENS, publico_limiter, reset_limiters
from shared.public_ref import codificar_ref

_HUB_CCAA = {"slug": "comunidad-de-madrid", "nombre": "Comunidad de Madrid", "total": 3}
_HUB_ORGANO = {"slug": "ayuntamiento-de-segovia", "nombre": "Ayuntamiento de Segovia", "total": 5}
# Existe en el corpus con un solo anuncio: no llega al umbral del índice.
_ORGANO_SIN_HUB = {"slug": "ayuntamiento-de-sepulveda", "nombre": "Sepúlveda", "total": 1}
_HUBS = "/api/v1/publico/hubs"


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> Iterator[Mock]:
    falso = Mock()
    falso.hubs_ccaa.return_value = [_HUB_CCAA]
    # Uno sin comunidad y otro en una bajo el umbral: solo salen en el total.
    segovia, sepulveda = _HUB_ORGANO["slug"], _ORGANO_SIN_HUB["slug"]
    falso.en_plazo.return_value = [
        {"ccaa_slug": "comunidad-de-madrid", "cpv": "72000000", "organo_slug": segovia},
        {"ccaa_slug": "comunidad-de-madrid", "cpv": "72000000", "organo_slug": sepulveda},
        {"ccaa_slug": "", "cpv": None, "organo_slug": segovia},
        {"ccaa_slug": "ceuta", "cpv": "72000000", "organo_slug": segovia},
    ]
    falso.hubs_cpv.return_value = [
        {"codigo": "72000000", "total": 9},
        {"codigo": "79999999", "total": 4},
    ]
    falso.organos_publicos.return_value = [
        {**_HUB_ORGANO, "con_hub": True},
        {**_ORGANO_SIN_HUB, "con_hub": False},
    ]
    # `ceuta` existe en el corpus pero no llega al umbral de los hubs.
    falso.slugs_ccaa.return_value = ["comunidad-de-madrid", "ceuta"]
    falso.listar.return_value = falso.pagina_de_sitemap.return_value = []
    falso.contar.return_value = 0
    monkeypatch.setattr(publico, "_repo", falso)
    # La caché de hubs consulta la señal de ingesta, que mira la base: aquí no hay.
    monkeypatch.setattr("services._data_cache.get_signal_timestamp", lambda: 0.0)
    publico.limpiar_cache_hubs()
    yield falso
    publico.limpiar_cache_hubs()


@pytest.fixture()
def cliente(repo: Mock) -> TestClient:
    app = FastAPI()
    app.include_router(publico.router, prefix="/api/v1")
    return TestClient(app)


def _listar(cliente: TestClient, query: str = "") -> Any:
    respuesta = cliente.get(f"/api/v1/publico/licitaciones?{query}")
    assert respuesta.status_code == 200
    return respuesta


def test_los_hubs_se_leen_una_vez_para_varias_visitas(cliente: TestClient, repo: Mock) -> None:
    primera = cliente.get(_HUBS).json()
    assert cliente.get(_HUBS).json() == primera
    _listar(cliente, "organo=ayuntamiento-de-segovia")

    assert primera["ccaa"] == [{**_HUB_CCAA, "en_plazo": 2}]
    assert primera["en_plazo"] == 4, "cuenta también lo que no tiene página de comunidad"
    assert [h["nombre"] for h in primera["cpv"]] == [
        "Servicios TI: consultoría, desarrollo de software, Internet y apoyo",
        None,
    ]
    # Un cero es un dato medido: el segundo código no tiene ninguno en plazo.
    assert [h["en_plazo"] for h in primera["cpv"]] == [3, 0]
    # El índice pide umbral; `organo_slugs`, que va al sitemap, es toda página de órgano.
    assert primera["organo"] == [{**_HUB_ORGANO, "en_plazo": 3}]
    assert primera["organo_slugs"] == ["ayuntamiento-de-segovia", "ayuntamiento-de-sepulveda"]
    assert repo.organos_publicos.call_count == repo.hubs_ccaa.call_count == 1


@pytest.mark.parametrize("filtro", ["organo=no-existe-este-organo", "ccaa=no-existe"])
def test_un_slug_inventado_devuelve_pagina_vacia_sin_consultar(
    cliente: TestClient, repo: Mock, filtro: str
) -> None:
    respuesta = _listar(cliente, f"{filtro}&limit=7&offset=14")

    cuerpo = respuesta.json()
    assert (cuerpo["total"], cuerpo["limit"], cuerpo["offset"], cuerpo["items"]) == (0, 7, 14, [])
    assert respuesta.headers["Cache-Control"], "tiene que seguir declarando caché"
    repo.listar.assert_not_called()
    repo.contar.assert_not_called()


# La página de los que no llegan al umbral existe (la enlaza la ficha) sin estar en el índice.
@pytest.mark.parametrize(
    ("filtro", "slug"),
    [
        ("organo", "ayuntamiento-de-segovia"),
        ("organo", "ayuntamiento-de-sepulveda"),
        ("ccaa", "ceuta"),
    ],
)
def test_un_slug_del_corpus_si_se_consulta(
    cliente: TestClient, repo: Mock, filtro: str, slug: str
) -> None:
    _listar(cliente, f"{filtro}={slug}")

    assert repo.listar.call_args.kwargs[f"{filtro}_slug"] == slug
    assert repo.contar.call_args.kwargs[f"{filtro}_slug"] == slug


def test_sin_slug_no_se_leen_los_hubs(cliente: TestClient, repo: Mock) -> None:
    """El listado de portada y el filtro por CPV no pagan la lectura de los hubs."""
    _listar(cliente)
    _listar(cliente, "cpv=72")

    assert [nombre for nombre, *_ in repo.method_calls] == ["listar", "contar"] * 2


def test_si_los_hubs_no_se_pueden_leer_el_indice_es_503_y_el_listado_sigue(
    cliente: TestClient, repo: Mock
) -> None:
    """Unas listas vacías publicarían un corpus que se encogió; un 5xx, no."""
    repo.organos_publicos.side_effect = RuntimeError("base caída")

    assert [cliente.get(_HUBS).status_code for _ in range(2)] == [503, 503]
    assert repo.hubs_ccaa.call_count == 1, "el fallo se retiene unos segundos"
    _listar(cliente, "organo=ayuntamiento-de-segovia")
    repo.listar.assert_called_once()


def test_un_tramo_de_sitemap_conserva_su_tope_de_cincuenta_mil_entradas(
    cliente: TestClient, repo: Mock
) -> None:
    """Bajar el ``maximum`` de ``limit`` rompería el contrato público."""
    ruta = "/api/v1/publico/sitemap/entradas"
    assert cliente.get(f"{ruta}?limit=50001").status_code == 422
    assert cliente.get(f"{ruta}?limit=50000").status_code == 200
    assert repo.pagina_de_sitemap.call_args.kwargs["tamano"] == 50_000


def test_el_listado_no_salta_mas_de_diez_mil_anuncios(cliente: TestClient, repo: Mock) -> None:
    assert cliente.get("/api/v1/publico/licitaciones?offset=10001").status_code == 422
    repo.listar.assert_not_called()
    _listar(cliente, "offset=10000")


async def _pedir_en_este_hilo(ruta: str) -> httpx.Response:
    """Como ``cliente``, pero en el event loop de quien llama."""
    app = FastAPI()
    app.include_router(publico.router, prefix="/api/v1")
    transporte = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://api") as http:
        return await http.get(f"/api/v1/publico/{ruta}")


def test_el_sitemap_arma_su_respuesta_en_un_hilo(
    repo: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se arma y se serializa fuera del event loop."""
    repo.pagina_de_sitemap.return_value = [
        {"id_externo": "2026/1", "ccaa": None, "titulo": "Red", "fecha_extraccion": "2026-12-30"}
    ]
    hilos: list[int] = []
    serializar = publico._ENTRADAS_SITEMAP.dump_json

    def espia(entradas: list[publico.EntradaSitemap]) -> bytes:
        hilos.append(threading.get_ident())
        return serializar(entradas)

    monkeypatch.setattr(publico, "_ENTRADAS_SITEMAP", Mock(dump_json=espia))

    respuesta = asyncio.run(_pedir_en_este_hilo("sitemap/entradas"))

    assert respuesta.json() == [
        {
            "ref": codificar_ref("2026/1"),
            "ccaa": None,
            "titulo": "Red",
            "actualizado": "2026-12-30",
        }
    ]
    assert respuesta.headers["Content-Type"] == "application/json"
    assert respuesta.headers["Cache-Control"], "tiene que seguir declarando caché"
    assert hilos and threading.get_ident() not in hilos


@pytest.mark.parametrize(
    "ruta",
    [
        "licitaciones",
        f"licitaciones/{codificar_ref('2026/1')}",
        "hubs",
        "sitemap/resumen",
        "sitemap/entradas",
    ],
)
def test_lo_anonimo_no_se_queda_con_todas_las_lecturas(
    repo: Mock, monkeypatch: pytest.MonkeyPatch, ruta: str
) -> None:
    """Con su cupo lleno, lo público es un 503 sin consultar y el resto de la API lee."""
    monkeypatch.setattr(concurrencia, "_PUBLICO_ESPERA_S", 0.05)
    reset_limiters()

    async def main() -> tuple[httpx.Response, str]:
        for i in range(PUBLICO_TOKENS):
            await publico_limiter().acquire_on_behalf_of(f"ocupante-{i}")
        return await _pedir_en_este_hilo(ruta), await concurrencia.run_db(lambda: "leído")

    try:
        respuesta, lectura = asyncio.run(main())
    finally:
        reset_limiters()

    assert respuesta.status_code == 503
    assert respuesta.headers["Retry-After"] == "5"
    assert repo.method_calls == []
    assert lectura == "leído"
