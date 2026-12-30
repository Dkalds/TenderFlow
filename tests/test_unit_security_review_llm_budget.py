"""Presupuesto LLM por usuario: el tope por sujeto corta solo a quien lo agota.

Las ventanas globales y el fallback están en ``tests/test_llm_budget.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from config import settings
from llm.budget import (
    BudgetGuard,
    LLMBudgetExceeded,
    bind_budget_subject,
    get_budget_guard,
    reset_budget_guard,
)
from tests.test_llm_budget import FakeRedis
from tests.test_llm_budget import _guard as _guard_global

# Inventadas, con la forma de una user_key real (sha256[:16]).
_ALICE = "a1b2c3d4e5f60718"  # pragma: allowlist secret
_BOB = "0918273645fedcba"  # pragma: allowlist secret


def _guard(per_user: float = 1.0, daily: float = 100.0, **kw: Any) -> BudgetGuard:
    return _guard_global(daily=daily, monthly=1000.0, daily_limit_usd_per_user=per_user, **kw)


@pytest.mark.parametrize(
    "cliente",
    [FakeRedis(), FakeRedis("incrbyfloat", "expire", "get"), None],
    ids=["redis", "redis roto", "sin url"],
)
def test_el_tope_por_usuario_corta_solo_a_ese_usuario(
    monkeypatch: pytest.MonkeyPatch, cliente: FakeRedis | None
) -> None:
    monkeypatch.setattr(settings, "REDIS_URL", "", raising=False)
    g = _guard(redis_client=cliente)
    g.record(1.5, _ALICE)

    with pytest.raises(LLMBudgetExceeded, match="de tu cuenta") as exc_info:
        g.check(_ALICE)
    assert (exc_info.value.scope, exc_info.value.window) == ("user", "daily")
    g.check(_BOB)


def test_el_gasto_se_acumula_por_usuario_y_en_el_global() -> None:
    g = _guard()
    g.record(0.4, _ALICE)
    g.record(0.1, _BOB)
    g.record(0.2)  # sin sujeto no alimenta ninguna clave de usuario

    assert g.spent("daily", _ALICE) == pytest.approx(0.4)
    assert g.spent("daily", _BOB) == pytest.approx(0.1)
    assert g.spent("daily") == pytest.approx(0.7)


@pytest.mark.parametrize(
    ("limites", "gasto", "sujeto"),
    [
        ({"per_user": 0.0}, 50.0, _ALICE),  # en cero se desactiva, como los globales
        ({"per_user": 0.1}, 0.5, None),  # sin sujeto no se verifica ninguno
        ({"mode": "monitor", "daily": 0.5, "per_user": 0.1}, 0.9, _ALICE),
    ],
    ids=["tope en cero", "sin sujeto", "monitor"],
)
def test_no_corta(limites: dict[str, Any], gasto: float, sujeto: str | None) -> None:
    g = _guard(**limites)
    g.record(gasto, sujeto)
    g.check(sujeto)


@pytest.mark.parametrize("sujeto", [_ALICE, _BOB, None])
def test_el_tope_global_corta_a_todos_y_gana_sobre_el_del_usuario(sujeto: str | None) -> None:
    g = _guard(daily=1.0, per_user=0.5)
    g.record(1.2, _ALICE)

    with pytest.raises(LLMBudgetExceeded) as exc_info:
        g.check(sujeto)
    assert exc_info.value.scope == "global"


def test_el_sujeto_del_contexto_atribuye_el_gasto_salvo_que_se_diga_otro() -> None:
    """``_record_usage`` no ve al usuario: el borde HTTP lo deja en el contexto."""
    g = _guard(per_user=0.5)
    bind_budget_subject(_ALICE)
    g.record(0.6)
    g.record(0.3, _BOB)

    with pytest.raises(LLMBudgetExceeded) as exc_info:
        g.check()
    assert exc_info.value.scope == "user"
    assert g.spent("daily", _ALICE) == pytest.approx(0.6)
    assert g.spent("daily", _BOB) == pytest.approx(0.3)


def test_get_budget_guard_pasa_el_tope_por_usuario(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY_PER_USER", 3.5, raising=False)
    reset_budget_guard()
    try:
        assert get_budget_guard().daily_limit_usd_per_user == 3.5
    finally:
        reset_budget_guard()
