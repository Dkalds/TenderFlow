"""Contrato HTTP de ``POST /search/semantic`` y del SSE ``/licitaciones/stream``.

Que el motor encuentre lo que debe lo prueba ``tests/test_investigador_busqueda_bd.py``.
"""

from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import patch

import pytest


@pytest.mark.parametrize(
    "body",
    [{"q": ""}, {"q": "x" * 501}, {"q": "SAP", "top_k": 101}, {"q": "SAP", "top_k": 0}],
    ids=["q_vacia", "q_larga", "top_k_alto", "top_k_cero"],
)
def test_una_busqueda_fuera_de_limites_es_422(client, auth, body):
    resp = client.post("/api/v1/search/semantic", json=body, headers=auth)
    assert resp.status_code == 422


def test_una_bd_vacia_responde_200(client, auth):
    """El motor entero, sin nada sembrado: ninguna consulta revienta con el corpus vacío."""
    resp = client.post(
        "/api/v1/search/semantic",
        json={"q": "mantenimiento SAP abiertas en Madrid de más de 500K"},
        headers=auth,
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["hits"] == []
    assert data["interpretacion"]["ccaa"] == ["Madrid"]
    assert data["interpretacion"]["en_plazo"] is True


def _eventos(texto: str) -> list[tuple[str, dict[str, Any]]]:
    """Los eventos SSE del cuerpo; revienta si alguno no es ``event:\\ndata: <json>\\n\\n``."""
    eventos = []
    for bloque in texto.removesuffix("\n\n").split("\n\n"):
        evento, datos = bloque.split("\n")
        assert evento.startswith("event: ") and datos.startswith("data: ")
        eventos.append((evento.removeprefix("event: "), json.loads(datos.removeprefix("data: "))))
    return eventos


def test_el_stream_saluda_se_despide_y_no_se_cachea(client, auth):
    with (
        patch("db.cache_signal.get_signal_timestamp", return_value=0.0),
        patch("api.routes.stream._MAX_DURATION_SECONDS", 0),
    ):
        resp = client.get(
            "/api/v1/licitaciones/stream", headers={**auth, "Last-Event-ID": str(time.time())}
        )

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    # Va autenticado: no puede quedar en una caché compartida.
    assert resp.headers["cache-control"] == "private, no-store"
    (saludo, datos), cierre = _eventos(resp.text)
    assert saludo == "heartbeat" and isinstance(datos, dict)
    assert cierre == ("close", {"reason": "max_duration_reached"})


def test_una_ingesta_nueva_se_emite_una_vez(client, auth):
    vacios = ("organo_contratacion", "importe", "url", "fecha_publicacion", "ccaa", "estado")
    item = {"id_externo": "LIC-X", "titulo": "Test", **dict.fromkeys(vacios)}
    with (
        # Una marca del centinela posterior al punto de partida del cliente (0.0).
        patch("db.cache_signal.get_signal_timestamp", return_value=time.time()),
        patch("api.routes.stream._fetch_recent", return_value=[item]),
        # El stream no se corta al emitir: dura hasta este plazo, con margen de sobra
        # sobre los 10 ms de `_POLL_INTERVAL` para una CI cargada.
        patch("api.routes.stream._MAX_DURATION_SECONDS", 0.4),
        patch("api.routes.stream._POLL_INTERVAL", 0.01),
    ):
        resp = client.get("/api/v1/licitaciones/stream", headers=auth)

    (nuevas,) = [datos for nombre, datos in _eventos(resp.text) if nombre == "licitaciones_nuevas"]
    assert nuevas["items"] == [item]
    assert nuevas["total_nuevas"] == 1
