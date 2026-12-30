"""Tests para api/routes/stream.py — GET /api/v1/licitaciones/stream (B12).

Cubre:
- Autenticación (401 sin key)
- Soporte Last-Event-ID (reconexión)
- Batch size respeta el parámetro query ?batch=
- El centinela se lee una vez por proceso

Lo que emite el generador real (content-type, heartbeat, close) está en
``tests/test_phase4.py::TestSSEStream``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.routes.stream import _DEFAULT_BATCH


@pytest.fixture()
def stream_client(api_db, api_key):
    """TestClient con API key válida."""
    from api.app import app

    c = TestClient(app, raise_server_exceptions=False)
    c.headers.update({"X-API-Key": api_key})
    return c


# ── Helpers ───────────────────────────────────────────────────────────────────


@contextmanager
def _captura_del_generador() -> Iterator[dict[str, float]]:
    """Sustituye el generador SSE por uno que cierra en el acto y anota sus argumentos."""
    visto: dict[str, float] = {}

    async def _gen(request, last_event_id, batch):
        visto.update(last_event_id=last_event_id, batch=batch)
        yield 'event: close\ndata: {"reason": "test"}\n\n'

    with patch("api.routes.stream._event_generator", _gen):
        yield visto


# ── Tests ─────────────────────────────────────────────────────────────────────


class TestFetchRecentLookback:
    """La ventana hacia atrás está acotada antes de llegar a la consulta.

    Una conexión sin ``Last-Event-ID`` arranca el cursor en 0.0 —1970— y el
    ``WHERE`` de ``fetch_recent`` pasaba a matchear la tabla entera: era la
    consulta con más tiempo acumulado de producción (13,4 s de media, 110,9 s
    de pico). Ningún índice arregla eso sin recortar la ventana.
    """

    def _capturar_since(self, since_ts: float) -> str:
        from api.routes import stream

        capturado: dict[str, str] = {}

        def _fake_fetch_recent(since_iso, limit):
            capturado["since"] = since_iso
            return []

        with patch("services.licitaciones.fetch_recent", _fake_fetch_recent):
            stream._fetch_recent(since_ts, 20)
        return capturado["since"]

    def test_cursor_en_cero_no_consulta_desde_1970(self):
        from api.routes.stream import _MAX_LOOKBACK_SECONDS

        since = self._capturar_since(0.0)

        minimo = time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - _MAX_LOOKBACK_SECONDS - 5)
        )
        assert not since.startswith("1970")
        assert since >= minimo

    def test_cursor_reciente_se_respeta(self):
        """El recorte es un suelo, no un valor fijo: una reconexión normal
        sigue pidiendo exactamente desde donde se quedó."""
        hace_una_hora = time.time() - 3600
        esperado = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(hace_una_hora))

        assert self._capturar_since(hace_una_hora) == esperado


class TestStreamAuth:
    def test_stream_requires_api_key(self, client):
        """Sin API key → 401."""
        resp = client.get("/api/v1/licitaciones/stream")
        assert resp.status_code == 401

    def test_stream_wrong_key_returns_401(self, client):
        resp = client.get("/api/v1/licitaciones/stream", headers={"X-API-Key": "bad-key"})
        assert resp.status_code == 401


class TestStreamSSE:
    @pytest.mark.parametrize(
        ("last_event_id", "esperado"),
        [
            ("1700000000.5", 1700000000.5),
            ("not-a-number", 0.0),
            ("NaN", 0.0),
            ("inf", 0.0),
            ("-inf", 0.0),
        ],
    )
    def test_stream_last_event_id_llega_al_generador_o_cae_a_cero(
        self, stream_client, last_event_id, esperado
    ):
        """Un valor no numérico o no finito nunca llega al generador SSE."""
        with _captura_del_generador() as visto:
            resp = stream_client.get(
                "/api/v1/licitaciones/stream",
                headers={"Last-Event-ID": last_event_id},
            )

        assert resp.status_code == 200
        assert visto["last_event_id"] == esperado

    @pytest.mark.parametrize(("batch", "esperado"), [("5", 5), ("9999", _DEFAULT_BATCH * 2)])
    def test_stream_batch_param_respected(self, stream_client, batch, esperado):
        """?batch= llega al generador, con un tope."""
        with _captura_del_generador() as visto:
            resp = stream_client.get(f"/api/v1/licitaciones/stream?batch={batch}")

        assert resp.status_code == 200
        assert visto["batch"] == esperado


class TestSharedSignalWatcher:
    """El poll del centinela es uno por proceso, no uno por cliente."""

    def test_n_subscribers_produce_one_read_per_interval(self):
        """Con 5 suscriptores el centinela se lee una vez, no cinco.

        Antes cada cliente conectado consultaba la BD cada 5 s por su cuenta:
        la carga crecía con el número de conexiones y competía por el
        threadpool con el resto de la API.
        """
        import asyncio
        from contextlib import AsyncExitStack

        from api.routes.stream import _SignalWatcher

        reads = {"n": 0}

        def _counting_signal() -> float:
            reads["n"] += 1
            return 123.0

        async def _exercise() -> float:
            watcher = _SignalWatcher()
            async with AsyncExitStack() as stack:
                for _ in range(5):
                    await stack.enter_async_context(watcher.subscribe())
                # El poller lee una vez al arrancar y después duerme
                # _POLL_INTERVAL, así que basta con esperar a esa primera
                # lectura: cualquier lectura de más sería una por cliente.
                for _ in range(200):
                    if watcher._signal_ts:
                        break
                    await asyncio.sleep(0.01)
                return watcher._signal_ts

        with patch("db.cache_signal.get_signal_timestamp", _counting_signal):
            signal_ts = asyncio.run(_exercise())

        assert signal_ts == 123.0, "el poller no llegó a publicar la marca del centinela"
        assert reads["n"] == 1, f"se leyó el centinela {reads['n']} veces para 5 clientes"

    def test_watcher_stops_when_last_subscriber_leaves(self):
        """Sin clientes conectados no queda ningún poller consultando."""
        import asyncio

        from api.routes.stream import _SignalWatcher

        async def _exercise() -> tuple[bool, bool]:
            watcher = _SignalWatcher()
            async with watcher.subscribe():
                running = watcher._task is not None
            return running, watcher._task is None

        with patch("db.cache_signal.get_signal_timestamp", lambda: 1.0):
            running_with_client, stopped_without = asyncio.run(_exercise())

        assert running_with_client
        assert stopped_without
