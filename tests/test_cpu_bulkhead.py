"""El carril CPU-bound de la analítica.

La agregación pandas se acota aparte: sin eso, un threadpool dimensionado para
lecturas IO-bound repite la inanición de CPU que lo dejó clavado en 4 hilos.
"""

from __future__ import annotations

import sys
from typing import Any

import anyio
import anyio.to_thread
import pytest

from api.cache_http import cache_response
from config.settings import settings
from shared import concurrency
from shared.cache import get_cache


@pytest.fixture(autouse=True)
def _limiters_limpios():
    concurrency.reset_limiters()
    yield
    concurrency.reset_limiters()


@pytest.mark.parametrize(("configurados", "esperados"), [(3, 3), (0, 1)])
def test_los_turnos_salen_de_settings_y_nunca_bajan_de_uno(
    monkeypatch: pytest.MonkeyPatch, configurados: int, esperados: int
) -> None:
    monkeypatch.setattr(settings, "API_CPU_BOUND_TOKENS", configurados, raising=False)
    assert concurrency.cpu_limiter().total_tokens == esperados


def test_un_fallo_al_leer_settings_no_deja_sin_bulkhead(monkeypatch: pytest.MonkeyPatch) -> None:
    # `_limiter_tokens` importa settings dentro de la función: anular el módulo lo hace fallar.
    monkeypatch.setitem(sys.modules, "config.settings", None)
    assert concurrency._limiter_tokens("API_CPU_BOUND_TOKENS", 2) == 2


@pytest.mark.parametrize("cpu_bound", [True, False])
def test_solo_el_handler_cpu_bound_pasa_por_el_carril_y_el_hit_no_pide_turno(
    monkeypatch: pytest.MonkeyPatch, cpu_bound: bool
) -> None:
    ejecuciones: list[str] = []

    @cache_response(ttl=60, namespace="analytics", cpu_bound=cpu_bound)
    def _handler(*, q: str) -> dict[str, str]:
        ejecuciones.append(q)
        return {"q": q}

    def _llamar() -> Any:
        return anyio.run(lambda: _handler(q="misma"))

    # La primera llamada calcula además la huella del DTO en el pool general: se
    # gasta antes de espiar, y vaciar la caché fuerza otro fallo que sí se mide.
    get_cache("analytics").clear()
    _llamar()
    get_cache("analytics").clear()
    ejecuciones.clear()

    limitadores: list[Any] = []
    original = anyio.to_thread.run_sync

    async def _espia(fn: Any, *args: Any, **kwargs: Any) -> Any:
        limitadores.append(kwargs.get("limiter"))
        return await original(fn, *args, **kwargs)

    monkeypatch.setattr(anyio.to_thread, "run_sync", _espia)

    assert _llamar() == {"q": "misma"}
    assert limitadores == [concurrency.cpu_limiter() if cpu_bound else None]

    assert _llamar() == {"q": "misma"}
    assert ejecuciones == ["misma"]
    assert concurrency.cpu_limiter() not in limitadores[1:]
