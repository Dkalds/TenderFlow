"""``api.concurrency``: la función de trabajo se ejecuta exactamente una vez.

En una ruta de escritura, un segundo intento tras una excepción duplica el efecto.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import anyio
import pytest

from api import concurrency
from shared.concurrency import cpu_limiter, ml_limiter, reset_limiters


def test_run_db_ejecuta_una_vez_y_devuelve_el_resultado() -> None:
    trabajo = MagicMock(return_value="ok")
    assert anyio.run(concurrency.run_db, trabajo) == "ok"
    trabajo.assert_called_once_with()


@pytest.mark.parametrize("ejecutor", ["run_db", "run_ml", "run_cpu", "run_pdf"])
def test_una_excepcion_se_propaga_sin_reintento(ejecutor: str) -> None:
    lanzada = LookupError("mensaje original")
    trabajo = MagicMock(side_effect=lanzada)
    with pytest.raises(LookupError) as exc:
        anyio.run(getattr(concurrency, ejecutor), trabajo)
    assert exc.value is lanzada
    trabajo.assert_called_once_with()


def test_run_cpu_ocupa_su_bulkhead_y_no_el_de_ml(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_limiters()
    vistos: list[object] = []

    async def _run_sync(_fn: object, **kwargs: object) -> None:
        vistos.append(kwargs.get("limiter"))

    monkeypatch.setattr(concurrency.to_thread, "run_sync", _run_sync)
    anyio.run(concurrency.run_cpu, lambda: "ok")

    # El de `shared` es el que usa `cache_response`: con dos, habría el doble de slots.
    assert vistos == [cpu_limiter()]
    assert cpu_limiter() is not ml_limiter()
