"""``GET /api/v1/licitaciones/stream`` (B12): autenticación y parámetros de la petición.

Los eventos, el centinela y las consultas, en ``tests/test_stream_una_consulta_por_senal.py``.
"""

from __future__ import annotations

import pytest

from api.routes.stream import _DEFAULT_BATCH

RUTA = "/api/v1/licitaciones/stream"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "bad-key"}], ids=["sin-key", "key-mala"])
def test_stream_requires_api_key(client, headers):
    assert client.get(RUTA, headers=headers).status_code == 401


@pytest.mark.parametrize(
    ("last_event_id", "cursor", "pedido", "batch"),
    [
        (None, 0.0, 5, 5),
        (None, 0.0, 9999, _DEFAULT_BATCH * 2),
        ("1767052800.5", 1767052800.5, 5, 5),
        # Ni lo ilegible ni lo no finito llegan al generador.
        ("not-a-number", 0.0, 5, 5),
        ("NaN", 0.0, 5, 5),
        ("inf", 0.0, 5, 5),
        ("-inf", 0.0, 5, 5),
    ],
)
def test_stream_sse_con_su_cursor_y_su_batch(
    client, api_key, monkeypatch, last_event_id, cursor, pedido, batch
):
    recibido: list[tuple[float, int]] = []

    async def _generador(request, event_id, batch):
        recibido.append((event_id, batch))
        yield "event: heartbeat\n\n"

    monkeypatch.setattr("api.routes.stream._event_generator", _generador)
    headers = {"X-API-Key": api_key} | ({"Last-Event-ID": last_event_id} if last_event_id else {})

    resp = client.get(RUTA, params={"batch": pedido}, headers=headers)

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    assert resp.text == "event: heartbeat\n\n"
    assert recibido == [(cursor, batch)]
