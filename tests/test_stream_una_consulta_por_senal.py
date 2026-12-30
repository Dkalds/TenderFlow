"""SSE: con cada señal de ingesta, un sondeo y una consulta por proceso, no por cliente.

Sin BD: el centinela y ``_fetch_recent`` se sustituyen por dobles que cuentan
llamadas. La petición HTTP se prueba en ``tests/test_stream_route.py``.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from types import SimpleNamespace
from typing import Any

import pytest

from api.routes import stream
from api.routes.stream import _SignalWatcher

Consultas = list[tuple[float, int]]


@pytest.fixture(autouse=True)
def reloj_fijo(monkeypatch: pytest.MonkeyPatch) -> float:
    """Reloj de pared fijo **solo** para ``api.routes.stream``.

    El ``desde`` de la consulta va al segundo: con el reloj real, dos clientes a ambos
    lados de un cambio de segundo piden dos consultas y el recuento fallaría a veces.
    """
    ahora = time.time()
    monkeypatch.setattr(
        stream,
        "time",
        SimpleNamespace(
            time=lambda: ahora,
            monotonic=time.monotonic,
            strftime=time.strftime,
            gmtime=time.gmtime,
        ),
    )
    return ahora


@pytest.fixture()
def consultas(monkeypatch: pytest.MonkeyPatch) -> Consultas:
    """``_fetch_recent`` de mentira: registra cada consulta y tarda un poco."""
    registro: Consultas = []

    def _fetch(since_ts: float, limit: int, *, ahora: float | None = None) -> list[dict[str, Any]]:
        registro.append((since_ts, limit))
        time.sleep(0.05)  # deja que el resto de clientes llegue con la consulta en vuelo
        return [{"id_externo": f"L-{i}"} for i in range(limit)]

    monkeypatch.setattr(stream, "_fetch_recent", _fetch)
    return registro


def _con_watcher(prueba: Callable[[_SignalWatcher], Awaitable[Any]]) -> Any:
    """Ejecuta ``prueba`` con un watcher que ya vio una señal."""

    async def _ejecutar() -> Any:
        watcher = _SignalWatcher()
        watcher._generacion = 1
        return await prueba(watcher)

    return asyncio.run(_ejecutar())


@pytest.mark.parametrize(
    ("cursor_hace", "desde_hace"),
    [(None, stream._MAX_LOOKBACK_SECONDS), (3600, 3600)],
    ids=["sin-cursor-no-consulta-desde-1970", "cursor-reciente-se-respeta"],
)
def test_la_ventana_hacia_atras_esta_acotada(
    monkeypatch: pytest.MonkeyPatch, reloj_fijo: float, cursor_hace: int | None, desde_hace: int
) -> None:
    """Sin ``Last-Event-ID`` el cursor es 0.0, y el ``WHERE`` casaría con la tabla entera."""
    pedidos: list[str] = []
    monkeypatch.setattr(
        "services.licitaciones.fetch_recent", lambda desde, limit: pedidos.append(desde) or []
    )

    stream._fetch_recent(0.0 if cursor_hace is None else reloj_fijo - cursor_hace, 20)

    assert pedidos == [time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(reloj_fijo - desde_hace))]


def test_n_suscriptores_un_sondeo_y_ninguno_sin_clientes(monkeypatch: pytest.MonkeyPatch) -> None:
    lecturas: list[float] = []
    monkeypatch.setattr(
        "db.cache_signal.get_signal_timestamp", lambda: lecturas.append(123.0) or 123.0
    )

    async def _prueba(watcher: _SignalWatcher) -> float:
        async with AsyncExitStack() as stack:
            for _ in range(5):
                await stack.enter_async_context(watcher.subscribe())
            # El poller lee al arrancar y duerme ``_POLL_INTERVAL``: cualquier
            # lectura de más sería una por cliente.
            for _ in range(200):
                if watcher._signal_ts:
                    break
                await asyncio.sleep(0.01)
            marca = watcher._signal_ts
            assert watcher._task is not None
        assert watcher._task is None, "sin clientes no queda ningún poller"
        return marca

    assert _con_watcher(_prueba) == 123.0
    assert len(lecturas) == 1


def test_n_clientes_de_la_misma_senal_comparten_una_consulta(consultas: Consultas) -> None:
    resultados = _con_watcher(lambda w: asyncio.gather(*(w.recientes(0.0, 20) for _ in range(6))))

    assert len(consultas) == 1
    assert all(r == resultados[0] for r in resultados)
    assert len(resultados[0]) == 20


def test_quien_pide_otra_consulta_tiene_la_suya(consultas: Consultas, reloj_fijo: float) -> None:
    _con_watcher(
        lambda w: asyncio.gather(
            w.recientes(0.0, 20),
            w.recientes(0.0, 20),
            w.recientes(0.0, 5),  # otro batch
            w.recientes(reloj_fijo - 60, 20),  # otro checkpoint
        )
    )

    assert sorted(limit for _, limit in consultas) == [5, 20, 20]


@pytest.mark.parametrize("motivo", ["senal-nueva", "plazo-vencido"])
def test_cuando_no_se_reutiliza_la_consulta_anterior(
    consultas: Consultas, monkeypatch: pytest.MonkeyPatch, motivo: str
) -> None:
    if motivo == "plazo-vencido":
        monkeypatch.setattr(stream, "_LOTE_TTL_SECONDS", 0.0)

    async def _prueba(watcher: _SignalWatcher) -> None:
        await watcher.recientes(0.0, 20)
        if motivo == "senal-nueva":
            watcher._generacion = 2  # lo que hace `_run` al ver una marca nueva
        await asyncio.sleep(0.01)
        await watcher.recientes(0.0, 20)

    _con_watcher(_prueba)

    assert len(consultas) == 2


def test_que_un_cliente_se_vaya_no_cancela_la_consulta_de_los_demas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    liberar = threading.Event()
    llamadas: list[int] = []

    def _fetch(since_ts: float, limit: int, *, ahora: float | None = None) -> list[dict[str, Any]]:
        llamadas.append(limit)
        liberar.wait(timeout=10)
        return [{"id_externo": "L-1"}]

    monkeypatch.setattr(stream, "_fetch_recent", _fetch)

    async def _prueba(watcher: _SignalWatcher) -> list[dict[str, Any]]:
        primero = asyncio.create_task(watcher.recientes(0.0, 20))
        segundo = asyncio.create_task(watcher.recientes(0.0, 20))
        await asyncio.sleep(0.05)
        primero.cancel()  # el cliente que lanzó la consulta se desconecta
        await asyncio.sleep(0)
        liberar.set()
        return await asyncio.wait_for(segundo, timeout=10)

    assert _con_watcher(_prueba) == [{"id_externo": "L-1"}]
    assert len(llamadas) == 1


def test_una_senal_ya_atendida_no_vuelve_a_despertar_al_cliente(reloj_fijo: float) -> None:
    """Con la marca adelantada al reloj de la API, relanzaba la consulta sin esperar."""

    async def _prueba(watcher: _SignalWatcher) -> list[float | None]:
        watcher._signal_ts = reloj_fijo + 3600  # marca «del futuro»
        watcher._generacion = 4
        return [
            await watcher.wait_for_signal(reloj_fijo, 0.05, generacion_servida=servida)
            for servida in (4, 3)
        ]

    ya_atendida, nueva = _con_watcher(_prueba)

    assert ya_atendida is None
    assert nueva is not None


class _Peticion:
    def __init__(self) -> None:
        self.desconectada = False

    async def is_disconnected(self) -> bool:
        return self.desconectada


def test_de_extremo_a_extremo_n_conexiones_una_consulta(
    consultas: Consultas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stream, "_POLL_INTERVAL", 0.02)
    monkeypatch.setattr(stream, "_HEARTBEAT_INTERVAL", 3600.0)
    monkeypatch.setattr(stream, "_MAX_DURATION_SECONDS", 20)
    monkeypatch.setattr("db.cache_signal.get_signal_timestamp", lambda: 100.0)

    async def _cliente() -> list[str]:
        peticion = _Peticion()
        eventos: list[str] = []
        async for evento in stream._event_generator(peticion, 0.0, 20):  # type: ignore[arg-type]  # doble de Request
            eventos.append(evento)
            if evento.startswith("event: licitaciones_nuevas"):
                peticion.desconectada = True
        return eventos

    async def _prueba() -> list[list[str]]:
        return await asyncio.wait_for(asyncio.gather(*(_cliente() for _ in range(4))), timeout=30)

    por_cliente = asyncio.run(_prueba())

    assert len(consultas) == 1, f"{len(consultas)} consultas para 4 clientes"
    for eventos in por_cliente:
        assert eventos[0].startswith("event: heartbeat")
        assert any(e.startswith("event: licitaciones_nuevas") for e in eventos)
        assert eventos[-1].startswith("event: close")
