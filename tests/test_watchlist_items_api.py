"""La API ``/api/v1/watchlist/items`` (favoritos de licitaciones)."""

from __future__ import annotations

from urllib.parse import quote

from tests.claves import clave_de_prueba
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir

_RUTA = "/api/v1/watchlist/items"


def test_requires_auth(client):
    exigir(client.get(_RUTA), 401)


def test_un_favorito_se_marca_una_vez_lo_ve_su_dueno_y_se_desmarca(client, auth):
    """Con barras en el id, como los expedientes de PLACSP: el DELETE lo recibe por la ruta."""
    id_externo = "PA-S 2026/000058"
    datos = {"importe": 100_000.0, "fecha_publicacion": "2026-01-01", "fecha_limite": "2026-02-15"}
    sembrar_licitacion(id_externo, "Implantación SAP", **datos)
    otra = {"X-API-Key": clave_de_prueba("otra", scopes="watchlist:read,watchlist:write")}

    for _ in range(2):  # idempotente
        creado = exigir(client.post(_RUTA, json={"id_externo": id_externo}, headers=auth), 201)
        assert creado["id_externo"] == id_externo

    (item,) = exigir(client.get(_RUTA, headers=auth))["items"]
    esperado = {"id_externo": id_externo, "titulo": "Implantación SAP", "estado": "ABIERTO"}
    assert (esperado | datos).items() <= item.items()
    assert exigir(client.get(_RUTA, headers=otra))["items"] == []

    url = f"{_RUTA}/{quote(id_externo, safe='')}"
    exigir(client.delete(url, headers=otra), 404)
    exigir(client.delete(url, headers=auth), 204)
    assert exigir(client.get(_RUTA, headers=auth))["items"] == []
    exigir(client.delete(url, headers=auth), 404)
