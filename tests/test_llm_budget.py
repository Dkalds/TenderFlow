"""Tests de llm/budget.py — presupuesto + breaker de coste LLM.

RFC 2026-06-30 (llm-dependencia-gestionada). Reloj inyectado y Redis falso
hand-rolled (sin fakeredis) para determinismo total.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import redis
from prometheus_client import REGISTRY
from pydantic import SecretStr
from redis.retry import Retry

import llm.budget as budget_mod
from config import settings
from llm.budget import (
    BudgetGuard,
    LLMBudgetExceeded,
    get_budget_guard,
    queda_medio_mes,
    reset_budget_guard,
)
from llm.client import _record_usage, stream_llm_response
from shared.redis_client import DEFAULT_MAX_CONNECTIONS, reset_shared_redis_clients

_DAY = 86400.0


class FrozenClock:
    t = 1_780_000_000.0  # epoch fijo (2026) — solo importa que sea estable

    def __call__(self) -> float:
        return self.t


class FakeRedis:
    """incrbyfloat/expire/get sobre un dict; lo que esté en ``caidas`` falla."""

    def __init__(self, *caidas: str) -> None:
        self.store: dict[str, float] = {}
        self.caidas = set(caidas)

    def _operar(self, operacion: str) -> None:
        if operacion in self.caidas:
            raise ConnectionError(f"{operacion}: redis down")

    def incrbyfloat(self, key: str, amount: float) -> float:
        self._operar("incrbyfloat")
        self.store[key] = self.store.get(key, 0.0) + amount
        return self.store[key]

    def expire(self, key: str, ttl: int) -> bool:
        self._operar("expire")
        return True

    def get(self, key: str) -> str | None:
        self._operar("get")
        return str(self.store[key]) if key in self.store else None


def _guard(mode: str = "enforce", daily: float = 1.0, monthly: float = 10.0, **kw) -> BudgetGuard:
    dobles = {"clock": FrozenClock(), "redis_client": FakeRedis(), **kw}
    return BudgetGuard(daily_limit_usd=daily, monthly_limit_usd=monthly, mode=mode, **dobles)  # type: ignore[arg-type]


# ── record / spent ────────────────────────────────────────────────────────────


def test_record_acumula_en_dia_y_mes_e_ignora_los_no_positivos():
    g = _guard()
    for coste in (0.30, 0.20, 0.0, -1.0):
        g.record(coste)
    assert g.spent("daily") == pytest.approx(0.50)
    assert g.spent("monthly") == pytest.approx(0.50)


def test_ventana_diaria_rota_con_el_reloj():
    clock = FrozenClock()
    g = _guard(clock=clock)
    g.record(0.9)
    clock.t += _DAY  # día siguiente: la clave diaria es otra
    assert g.spent("daily") == 0.0
    assert g.spent("monthly") == pytest.approx(0.9)  # el mes sigue acumulando


# ── check: monitor vs enforce ─────────────────────────────────────────────────


def test_monitor_no_corta_pero_instrumenta():
    def _excesos() -> float:
        etiquetas = {"window": "daily", "mode": "monitor"}
        return REGISTRY.get_sample_value("llm_budget_exceeded_total", etiquetas) or 0.0

    antes = _excesos()
    g = _guard(mode="monitor", daily=0.5)
    g.record(0.6)
    g.check()  # no lanza
    assert _excesos() - antes == 1.0


@pytest.mark.parametrize(
    ("limites", "gasto", "dias", "ventana"),
    [
        ({"daily": 0.5}, 0.6, 0, "daily"),
        ({"daily": 100.0, "monthly": 1.0}, 1.5, 1, "monthly"),  # el día rota, el mes no
    ],
)
def test_enforce_lanza_con_presupuesto_agotado(limites, gasto, dias, ventana):
    clock = FrozenClock()
    g = _guard(clock=clock, **limites)
    g.record(gasto)
    clock.t += dias * _DAY
    with pytest.raises(LLMBudgetExceeded) as exc_info:
        g.check()
    assert exc_info.value.window == ventana
    assert exc_info.value.spent == pytest.approx(gasto)


@pytest.mark.parametrize(
    ("limites", "gasto"),
    [({"daily": 1.0}, 0.99), ({"daily": 0.0, "monthly": 0.0}, 9999.0)],
    ids=["por debajo", "limite cero desactiva la ventana"],
)
def test_enforce_no_lanza(limites, gasto):
    g = _guard(**limites)
    g.record(gasto)
    g.check()


# ── Fallback in-memory ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "cliente", [FakeRedis("incrbyfloat", "expire", "get"), None], ids=["roto", "sin url"]
)
def test_sin_redis_cae_a_memoria_y_sigue_contando(monkeypatch, cliente):
    monkeypatch.setattr(settings, "REDIS_URL", "", raising=False)
    g = _guard(daily=0.5, redis_client=cliente)
    g.record(0.6)
    with pytest.raises(LLMBudgetExceeded):
        g.check()


@pytest.mark.parametrize(
    ("cliente", "gasto", "tope", "queda"),
    [
        (FakeRedis(), 0.0, 10.0, True),
        (FakeRedis(), 5.0, 10.0, False),
        # Sin Redis no se sabe lo que han gastado los demás.
        (FakeRedis("get"), 0.0, 10.0, False),
        (None, 0.0, 10.0, False),
        (FakeRedis(), 0.0, 0.0, False),
    ],
    ids=["de sobra", "medio mes", "redis caído", "sin url", "sin tope"],
)
def test_solo_queda_medio_mes_si_consta_en_redis(monkeypatch, cliente, gasto, tope, queda):
    monkeypatch.setattr(settings, "REDIS_URL", "", raising=False)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", tope)
    guardia = _guard(redis_client=cliente)
    guardia.record(gasto)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    assert queda_medio_mes() is queda


def test_budget_guard_se_recupera_tras_caida_temporal_y_vuelca_gasto():
    """Un fallo puntual de Redis no debe degradar BudgetGuard para siempre."""
    redis_fake = FakeRedis("incrbyfloat", "get")
    g = _guard(redis_client=redis_fake)
    # 1) Caída de Redis: registra en memoria y abre el cortacircuitos.
    g.record(0.4)
    assert g.spent("daily") == pytest.approx(0.4)
    assert not g._breaker.esta_activo()

    # 2) Redis vuelve y vence el cooldown: vuelca los 0.4 pendientes a Redis.
    redis_fake.caidas.clear()
    g._breaker._saltar_hasta = 0.0
    assert g.spent("daily") == pytest.approx(0.4)
    assert g._breaker.esta_activo()

    # 3) El gasto posterior acumula en Redis sobre lo volcado.
    g.record(0.7)
    assert g.spent("daily") == pytest.approx(1.1)
    with pytest.raises(LLMBudgetExceeded):
        g.check()


def test_budget_guard_no_duplica_gasto_si_falla_expire_al_sincronizar():
    """Si ``incrbyfloat`` ya aplicó pero falla ``expire``, esa clave no se re-encola."""
    redis_fake = FakeRedis("incrbyfloat")
    g = _guard(mode="monitor", daily=10.0, redis_client=redis_fake)
    g.record(0.4)  # falla incr -> encola daily y monthly

    # Recupera incrbyfloat pero falla expire en la primera clave (daily):
    redis_fake.caidas = {"expire"}
    g._breaker._saltar_hasta = 0.0
    g.spent("daily")  # sync aplica daily, falla expire y re-encola solo monthly

    # Recupera todo: sincroniza monthly sin volver a sumar daily.
    redis_fake.caidas = set()
    g._breaker._saltar_hasta = 0.0
    assert g.spent("daily") == pytest.approx(0.4)
    assert g.spent("monthly") == pytest.approx(0.4)


def test_budget_guard_no_pierde_ni_duplica_gasto_si_redis_recae_al_sincronizar():
    """Redis vuelve a caer a mitad del volcado: lo no volcado se re-encola, y solo eso."""
    redis_fake = FakeRedis()
    orig_incr = redis_fake.incrbyfloat
    # Falla el registro, luego vuelca el día y recae con el mes; después, sano.
    fallos = iter([True, False, True])

    def _incr(key: str, amount: float) -> float:
        if next(fallos, False):
            raise ConnectionError("down")
        return orig_incr(key, amount)

    redis_fake.incrbyfloat = _incr  # type: ignore[method-assign]

    g = _guard(daily=10.0, redis_client=redis_fake)
    g.record(0.4)
    g._breaker._saltar_hasta = 0.0
    g.spent("daily")  # vuelca el día y recae con el mes
    assert list(redis_fake.store.values()) == [pytest.approx(0.4)]

    g._breaker._saltar_hasta = 0.0
    assert g.spent("daily") == pytest.approx(0.4)
    assert g.spent("monthly") == pytest.approx(0.4)


def test_budget_guard_usa_cliente_redis_con_retry_y_pool_acotado(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0", raising=False)
    monkeypatch.setattr(settings, "REDIS_PASSWORD", SecretStr(""), raising=False)
    cliente = MagicMock()
    cliente.get.return_value = "0.25"
    reset_shared_redis_clients()
    try:
        with patch.object(redis.Redis, "from_url", return_value=cliente) as from_url:
            assert _guard(redis_client=None).spent("daily") == pytest.approx(0.25)
    finally:
        reset_shared_redis_clients()

    opciones = from_url.call_args.kwargs
    assert isinstance(opciones["retry"], Retry)
    assert opciones["max_connections"] == DEFAULT_MAX_CONNECTIONS
    assert float(opciones["socket_timeout"]) <= 1.0


def test_get_budget_guard_lee_settings_y_es_unico(monkeypatch):
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY", 2.5, raising=False)
    monkeypatch.setattr(settings, "LLM_BUDGET_MODE", "enforce", raising=False)
    reset_budget_guard()
    try:
        g = get_budget_guard()
        assert (g.daily_limit_usd, g.mode) == (2.5, "enforce")
        assert g is get_budget_guard()
    finally:
        reset_budget_guard()


# ── Integración con llm.client y con /ask ─────────────────────────────────────


def test_record_usage_alimenta_el_presupuesto(monkeypatch):
    g = _guard()
    monkeypatch.setattr(budget_mod, "_guard", g)
    # gpt-6-luna: (0.10, 0.50) USD/Mtok → 1M input + 1M output = 0.60 USD
    _record_usage("gpt-6-luna", "openai", {"input_tokens": 1_000_000, "output_tokens": 1_000_000})
    assert g.spent("daily") == pytest.approx(0.60)


def _agotado(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    g = _guard(mode=mode, daily=0.0001)
    g.record(1.0)
    monkeypatch.setattr(budget_mod, "_guard", g)


def test_stream_llm_response_checkea_presupuesto(monkeypatch):
    _agotado(monkeypatch, "enforce")
    with pytest.raises(LLMBudgetExceeded):
        next(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", []))


def _preguntar(client, auth):
    return client.post("/api/v1/ask", json={"question": "¿Cuántas licitaciones hay?"}, headers=auth)


def test_ask_devuelve_429_con_presupuesto_agotado(client, auth, monkeypatch):
    _agotado(monkeypatch, "enforce")
    resp = _preguntar(client, auth)
    assert resp.status_code == 429
    assert "Presupuesto LLM" in resp.json()["detail"]


def test_ask_en_monitor_no_corta(client, auth, monkeypatch):
    _agotado(monkeypatch, "monitor")
    monkeypatch.setattr("api.routes._ask_contexto._retrieve_docs", lambda *_a, **_k: [])
    assert _preguntar(client, auth).status_code == 200  # instrumenta pero no corta
