"""El gasto de la IA que consta en Postgres (``gasto_ia_diario``)."""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime

import pytest

import db.connection
import llm.budget as budget_mod
from db.repositories.gasto_ia import apuntar_y_sumar
from llm.budget import BudgetGuard


def test_suma_por_dia_y_el_mes_no_se_mezcla_con_los_vecinos(tmp_db) -> None:
    hoy = date(2027, 1, 31)
    apuntar_y_sumar({date(2026, 12, 31): 8.0, date(2027, 1, 1): 1.0, date(2027, 2, 1): 16.0}, hoy)

    assert apuntar_y_sumar({hoy: 0.25, date(2027, 1, 1): 0.000046}, hoy) == pytest.approx(
        (0.25, 1.250046)
    )
    # Sin nada que apuntar solo lee.
    assert apuntar_y_sumar({}, hoy) == pytest.approx((0.25, 1.250046))
    assert apuntar_y_sumar({}, date(2027, 3, 1)) == (0.0, 0.0)


def test_la_api_y_varios_trabajos_a_la_vez_no_se_pisan(
    tmp_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con lo que registra ``db/connection.py``, no con un doble."""
    monkeypatch.setattr(budget_mod, "_libro_de_gasto", db.connection._libro_de_gasto)
    monkeypatch.setattr("config.settings.REDIS_URL", "", raising=False)
    procesos = [BudgetGuard(daily_limit_usd=0, monthly_limit_usd=0) for _ in range(4)]

    def _trabajar(proceso: BudgetGuard) -> None:
        for _ in range(25):
            proceso.record(0.01)

    hilos = [threading.Thread(target=_trabajar, args=(p,)) for p in procesos]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    for hilo in threading.enumerate():
        if hilo.name == "llm-libro-de-gasto":
            hilo.join(timeout=10)

    assert apuntar_y_sumar({}, datetime.now(UTC).date())[0] == pytest.approx(1.0)
    nuevo = BudgetGuard(daily_limit_usd=0, monthly_limit_usd=0)
    assert nuevo.spent("monthly") == pytest.approx(1.0)
    assert nuevo.compartido()
