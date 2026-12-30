"""Tests para GET/POST/DELETE /api/v1/saved-filters."""

from __future__ import annotations

import pytest

from tests.claves import clave_de_prueba

RUTA = "/api/v1/saved-filters"


def _guardados(client, auth) -> dict[str, int]:
    """``{nombre: id}`` de los filtros guardados."""
    r = client.get(RUTA, headers=auth)
    assert r.status_code == 200
    return {f["name"]: f["id"] for f in r.json()["items"]}


def _crear(client, auth, nombre: str) -> None:
    r = client.post(RUTA, json={"name": nombre, "filters_json": '{"estado": "PUB"}'}, headers=auth)
    assert r.status_code == 201, r.text


def test_filtros_crear_listar_y_borrar(client, auth):
    assert client.get(RUTA, headers=auth).json() == {"items": []}

    _crear(client, auth, "Filtro A")
    _crear(client, auth, "Filtro B")
    guardados = _guardados(client, auth)
    assert set(guardados) == {"Filtro A", "Filtro B"}

    r = client.delete(f"{RUTA}/{guardados['Filtro A']}", headers=auth)
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert set(_guardados(client, auth)) == {"Filtro B"}


@pytest.mark.parametrize(
    ("nombre", "filters_json"),
    [("Roto", "no-es-json"), ("", "{}")],
    ids=["json_invalido", "nombre_vacio"],
)
def test_filtros_mal_formados_son_422(client, auth, nombre, filters_json):
    r = client.post(RUTA, json={"name": nombre, "filters_json": filters_json}, headers=auth)
    assert r.status_code == 422


def test_filtros_delete_ajeno_es_404_y_no_borra(client, auth):
    _crear(client, auth, "Filtro ajeno")
    ajeno = _guardados(client, auth)["Filtro ajeno"]
    otro = {"X-API-Key": clave_de_prueba("otro-usuario", scopes="saved_filters:write")}

    assert client.delete(f"{RUTA}/{ajeno}", headers=otro).status_code == 404
    assert "Filtro ajeno" in _guardados(client, auth)


def test_filtros_delete_no_existe(client, auth):
    assert client.delete(f"{RUTA}/99999", headers=auth).status_code == 404
