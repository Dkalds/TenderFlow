"""Tests para services/_data_cache.SignalAwareCache."""

from __future__ import annotations

import gc
import threading
import time
import weakref
from itertools import count

from services._data_cache import SignalAwareCache


def test_la_carga_se_repite_solo_tras_una_senal_mas_reciente_o_un_clear(monkeypatch):
    senal = {"ts": 100.0}
    monkeypatch.setattr("services._data_cache.get_signal_timestamp", lambda: senal["ts"])
    cargas = count(1)
    cache: SignalAwareCache[int] = SignalAwareCache(ttl=600.0)

    def get() -> int:
        return cache.get(lambda: next(cargas))

    assert get() == 1
    assert get() == 1  # sin cambios → cacheado
    senal["ts"] = 200.0
    assert get() == 2
    cache.clear()
    assert get() == 3


def test_previous_value_is_collectable_while_the_loader_runs():
    """Ninguna referencia al valor viejo sobrevive a la llamada al loader.

    No basta con vaciar el atributo: el local del propio ``get()`` también
    mantiene vivo el objeto, y el refresco pica al doble del tamaño de la caché.
    """

    class Payload:
        """Sustituto de la carga full-table (weakref-able)."""

    cache: SignalAwareCache[Payload] = SignalAwareCache(ttl=0.0)
    cache.get(Payload)
    ref = weakref.ref(cache._value)
    still_alive: list[bool] = []

    def rebuild() -> Payload:
        gc.collect()
        still_alive.append(ref() is not None)
        return Payload()

    cache.get(rebuild)
    assert still_alive == [False]


def test_stale_reader_racing_a_refresh_never_gets_none():
    """El camino rápido no puede devolver el ``None`` transitorio del refresco."""
    cache: SignalAwareCache[str] = SignalAwareCache(ttl=600.0)
    assert cache.get(lambda: "v1") == "v1"

    # El hueco en que un refresco ya soltó el valor pero aún no lo reemplazó,
    # con _valid todavía en True: lo que ve un lector sin lock.
    cache._value = None
    assert cache.get(lambda: "v2") == "v2"


def test_concurrent_miss_calls_loader_once(monkeypatch):
    """N threads con caché fría no deben construir el valor en paralelo.

    La señal se fija: la real la comparten los workers de xdist, y una
    invalidación de otro test durante la carga hace recargar a los hilos en espera.
    """
    monkeypatch.setattr("services._data_cache.get_signal_timestamp", lambda: 0.0)
    cargas: list[int] = []

    def loader() -> int:
        cargas.append(1)
        time.sleep(0.05)
        return 42

    cache: SignalAwareCache[int] = SignalAwareCache(ttl=60.0)
    threads = [threading.Thread(target=cache.get, args=(loader,)) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(cargas) == 1
