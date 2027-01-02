"""Tests de llm/budget.py — presupuesto + breaker de coste LLM.

RFC 2026-06-30 (llm-dependencia-gestionada). Reloj inyectado y Redis falso
hand-rolled (sin fakeredis) para determinismo total.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import UTC, date, datetime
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
    IAApagada,
    LLMBudgetExceeded,
    get_budget_guard,
    queda_medio_presupuesto,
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
    """incrbyfloat/expire/get/mget sobre un dict; lo que esté en ``caidas`` falla."""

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

    def mget(self, keys: Sequence[str]) -> list[str | None]:
        self._operar("mget")
        return [str(self.store[k]) if k in self.store else None for k in keys]


def _guard(mode: str = "enforce", daily: float = 1.0, monthly: float = 10.0, **kw) -> BudgetGuard:
    dobles = {"clock": FrozenClock(), "redis_client": FakeRedis(), **kw}
    return BudgetGuard(daily_limit_usd=daily, monthly_limit_usd=monthly, mode=mode, **dobles)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def notify(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Los correos de tope, sin mandarlos."""
    doble = MagicMock(return_value="enviada")
    monkeypatch.setattr("observability.alerts.notify", doble)
    return doble


def _esperar(nombre: str) -> None:
    for hilo in threading.enumerate():
        if hilo.name == nombre:
            hilo.join(timeout=5)


def _esperar_avisos() -> None:
    _esperar("llm-aviso-tope")


class LibroFalso:
    """Lo que hace ``gasto_ia_diario``: sumar por día y devolver el total del día y del mes."""

    def __init__(self) -> None:
        self.filas: dict[date, float] = {}
        self.llamadas: list[dict[date, float]] = []
        self.caido = False
        self.sin_atasco = threading.Event()
        self.sin_atasco.set()

    def __call__(self, gastos: Mapping[date, float], hoy: date) -> tuple[float, float]:
        self.sin_atasco.wait(5)
        self.llamadas.append(dict(gastos))
        if self.caido:
            raise ConnectionError("postgres down")
        for dia, usd in gastos.items():
            self.filas[dia] = self.filas.get(dia, 0.0) + usd
        del_mes = sum(u for d, u in self.filas.items() if d.replace(day=1) == hoy.replace(day=1))
        return self.filas.get(hoy, 0.0), del_mes


@pytest.fixture
def libro(monkeypatch: pytest.MonkeyPatch) -> LibroFalso:
    doble = LibroFalso()
    monkeypatch.setattr(budget_mod, "_libro_de_gasto", doble)
    monkeypatch.setattr(settings, "REDIS_URL", "", raising=False)
    return doble


def _gastar(guardia: BudgetGuard, usd: float) -> None:
    guardia.record(usd)
    _esperar("llm-libro-de-gasto")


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
    ("limites", "frase"),
    [
        (
            {"daily": 1.0},
            "La plataforma ha llegado a su límite de uso de la IA por hoy. "
            "Vuelve a intentarlo mañana.",
        ),
        (
            {"monthly": 1.0},
            "La plataforma ha llegado a su límite de uso de la IA por este mes. "
            "Vuelve a intentarlo el mes que viene.",
        ),
        (
            {"daily_limit_usd_per_org": 1.0},
            "Tu organización ha llegado a su límite de uso de la IA por hoy. "
            "Vuelve a intentarlo mañana.",
        ),
        (
            {"daily_limit_usd_per_user": 1.0},
            "Has llegado a tu límite de uso de la IA por hoy. Vuelve a intentarlo mañana.",
        ),
    ],
    ids=["dia", "mes", "organizacion", "persona"],
)
def test_quien_topa_lee_a_quien_corta_y_el_importe_queda_en_el_log(monkeypatch, limites, frase):
    avisado = MagicMock()
    monkeypatch.setattr(budget_mod.log, "warning", avisado)
    g = _guard(**{"daily": 100.0, "monthly": 100.0, **limites})
    g.record(1.5, "7", "3")
    with pytest.raises(LLMBudgetExceeded) as exc_info:
        g.check("7", "3")
    assert exc_info.value.para_personas == frase
    assert (avisado.call_args.kwargs["spent_usd"], avisado.call_args.kwargs["limit_usd"]) == (
        1.5,
        1,
    )


@pytest.mark.parametrize(
    ("limites", "gasto"),
    [({"daily": 1.0}, 0.99), ({"daily": 0.0, "monthly": 0.0}, 9999.0)],
    ids=["por debajo", "limite cero desactiva la ventana"],
)
def test_enforce_no_lanza(limites, gasto):
    g = _guard(**limites)
    g.record(gasto)
    g.check()


# ── La IA apagada por el administrador ────────────────────────────────────────


@pytest.mark.parametrize("modo", ["enforce", "monitor"])
def test_apagada_corta_en_los_dos_modos_y_sin_hablar_de_presupuesto(monkeypatch, modo):
    monkeypatch.setattr(budget_mod, "_lector_ia_apagada", lambda: True)
    with pytest.raises(LLMBudgetExceeded) as exc_info:
        _guard(mode=modo, daily=0.0, monthly=0.0).check()
    assert isinstance(exc_info.value, IAApagada)
    assert "La IA está apagada por el administrador" in str(exc_info.value)
    assert "resupuesto" not in str(exc_info.value) + exc_info.value.motivo


def test_la_bandera_se_relee_cada_minuto(monkeypatch):
    lector = MagicMock(return_value=False)
    monkeypatch.setattr(budget_mod, "_lector_ia_apagada", lector)
    clock = FrozenClock()
    g = _guard(clock=clock)
    g.check()
    lector.return_value = True
    clock.t += 59
    g.check()
    assert lector.call_count == 1
    clock.t += 1
    with pytest.raises(IAApagada):
        g.check()
    lector.return_value = False
    clock.t += 60
    g.check()


def test_si_la_bandera_no_se_puede_leer_vale_lo_ultimo_que_se_supo(monkeypatch):
    lector = MagicMock(side_effect=RuntimeError("base caída"))
    monkeypatch.setattr(budget_mod, "_lector_ia_apagada", lector)
    avisado = MagicMock()
    monkeypatch.setattr(budget_mod.log, "warning", avisado)
    clock = FrozenClock()
    g = _guard(clock=clock)
    g.check()  # sin nada sabido, encendida
    assert avisado.call_args.args == ("llm_ia_apagada_sin_leer",)

    for efecto in ([True], RuntimeError("base caída")):
        lector.side_effect = efecto
        clock.t += 60
        with pytest.raises(IAApagada):
            g.check()


# ── Correos al acercarse a un tope global ─────────────────────────────────────


def test_avisa_una_vez_al_80_y_otra_al_agotarse(notify):
    g = _guard(daily=1.0, monthly=100.0)
    niveles = []
    for gasto in (0.79, 0.01, 0.1, 0.2, 0.1):
        g.record(gasto)
        for _ in range(2):
            with suppress(LLMBudgetExceeded):
                g.check()
            _esperar_avisos()
        niveles.append([ll.args[0] for ll in notify.call_args_list])
    assert niveles == [[], ["warn"], ["warn"], ["warn", "error"], ["warn", "error"]]

    cerca, agotado = notify.call_args_list
    assert "80 % del tope del día" in cerca.args[1]
    assert "agotado el tope del día" in agotado.args[1]
    assert "0,80 USD de 1,00" in cerca.args[2]
    # Desde que el gasto consta en Postgres, el tope para también el cierre de cada carga.
    for correo in (cerca, agotado):
        se_para, _ = correo.args[2].split("se paran hasta mañana")
        assert "el etiquetado de cada carga de datos" in se_para
    dia = datetime.fromtimestamp(FrozenClock.t, tz=UTC).date().isoformat()
    assert cerca.kwargs["dedup_key"] == f"llm:budget:daily:{dia}:cerca"
    # La ventana del aviso no puede acabar antes que la del tope: se repetiría.
    assert cerca.kwargs["cooldown_s"] > _DAY


def test_el_mes_avisa_aparte_y_en_monitor_dice_que_no_corta(notify):
    clock = FrozenClock()
    g = _guard(mode="monitor", daily=100.0, monthly=1.0, clock=clock)
    g.record(1.5)
    g.check()
    _esperar_avisos()
    (llamada,) = notify.call_args_list
    assert "agotado el tope del mes" in llamada.args[1]
    assert "la IA sigue contestando" in llamada.args[2]


def test_el_tope_de_un_usuario_o_de_una_organizacion_no_avisa(notify):
    g = _guard(daily=100.0, daily_limit_usd_per_user=1.0, daily_limit_usd_per_org=1.0)
    g.record(5.0, "7", "3")
    for sujeto, organizacion in (("7", None), (None, "3")):
        with pytest.raises(LLMBudgetExceeded):
            g.check(sujeto, organizacion)
    _esperar_avisos()
    notify.assert_not_called()


def test_el_correo_no_hace_esperar_a_quien_pregunta(notify):
    soltar = threading.Event()
    notify.side_effect = lambda *_a, **_k: soltar.wait(5) and "enviada"
    g = _guard(daily=1.0)
    g.record(0.9)
    g.check()  # vuelve con el SMTP todavía esperando
    assert not soltar.is_set()
    soltar.set()
    _esperar_avisos()
    notify.assert_called_once()


def test_un_correo_que_no_salio_se_repite_en_una_hora(notify):
    notify.return_value = "fallida"
    clock = FrozenClock()
    g = _guard(daily=1.0, monthly=100.0, clock=clock)
    g.record(0.9)
    intentos = []
    for espera in (0, 3599, 1):
        clock.t += espera
        g.check()
        _esperar_avisos()
        intentos.append(notify.call_count)
    assert intentos == [1, 1, 2]


# ── Lo que enseña la consola ──────────────────────────────────────────────────


def test_gasto_compartido_reparte_por_cuenta_y_omite_a_quien_no_gasto():
    g = _guard()
    g.record(0.3, "7", "3")
    g.record(0.2, "8")
    gasto = g.gasto_compartido(organizaciones=[3, 4], usuarios=[7, 8, 9])
    assert gasto is not None
    assert (gasto.hoy, gasto.mes) == (pytest.approx(0.5), pytest.approx(0.5))
    assert gasto.organizaciones == {3: pytest.approx(0.3)}
    assert gasto.usuarios == {7: pytest.approx(0.3), 8: pytest.approx(0.2)}


@pytest.mark.parametrize(
    "cliente", [FakeRedis("incrbyfloat", "mget"), None], ids=["caído", "sin url"]
)
def test_sin_redis_no_hay_gasto_que_ensenar(monkeypatch, cliente):
    """La memoria del proceso sirve para cortar, no para decir cuánto se ha gastado."""
    monkeypatch.setattr(settings, "REDIS_URL", "", raising=False)
    g = _guard(redis_client=cliente)
    g.record(0.6)
    assert g.spent("daily") == pytest.approx(0.6)
    assert g.gasto_compartido() is None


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
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY", 0.0)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", tope)
    guardia = _guard(redis_client=cliente)
    guardia.record(gasto)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    assert queda_medio_presupuesto() is queda


@pytest.mark.parametrize(("hoy", "queda"), [(2.4, True), (2.5, False)])
def test_con_medio_dia_gastado_el_resto_es_del_asistente(monkeypatch, hoy, queda):
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY", 5.0)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 50.0)
    clock = FrozenClock()
    guardia = _guard(clock=clock)
    guardia.record(hoy)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    assert queda_medio_presupuesto() is queda
    clock.t += _DAY
    assert queda_medio_presupuesto()


# ── El gasto que consta en Postgres ───────────────────────────────────────────


def test_un_trabajo_sin_redis_ve_lo_que_gastan_los_demas_y_el_tope_lo_para(libro):
    """Lo que no pasaba en GitHub Actions: cada trabajo empezaba de cero."""
    api, trabajo = _guard(), _guard(redis_client=None)
    _gastar(api, 0.6)
    assert trabajo.compartido()
    trabajo.check()

    _gastar(trabajo, 0.5)

    # Cada gasto cuenta una vez, aunque el de la API esté además en Redis.
    assert sum(libro.filas.values()) == pytest.approx(1.1)
    assert trabajo.spent("daily") == pytest.approx(1.1)
    with pytest.raises(LLMBudgetExceeded):
        trabajo.check()
    # Y la API ve lo del trabajo, que en Redis no está.
    api._clock.t += 60
    assert api.spent("monthly") == pytest.approx(1.1)
    gasto = api.gasto_compartido()
    assert gasto is not None
    assert (gasto.hoy, gasto.mes) == (pytest.approx(1.1), pytest.approx(1.1))


@pytest.mark.parametrize(("gasto", "queda"), [(4.9, True), (5.0, False)])
def test_sin_redis_queda_medio_mes_si_consta_en_postgres(monkeypatch, libro, gasto, queda):
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY", 0.0)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 10.0)
    _gastar(_guard(), gasto)
    trabajo = _guard(redis_client=None)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: trabajo)
    assert queda_medio_presupuesto() is queda


def test_sin_redis_la_consola_ensena_el_total_y_no_inventa_el_reparto(libro):
    guardia = _guard(redis_client=None)
    guardia.record(0.3, "7", "3")
    gasto = guardia.gasto_compartido(organizaciones=[3], usuarios=[7])
    assert gasto is not None
    assert (gasto.hoy, gasto.organizaciones, gasto.usuarios) == (pytest.approx(0.3), None, None)


def test_apuntar_no_hace_esperar_y_lo_que_llega_mientras_va_junto(libro):
    guardia = _guard(redis_client=None)
    libro.sin_atasco.clear()
    for _ in range(5):
        guardia.record(0.1)  # vuelve con Postgres todavía sin contestar
    assert libro.llamadas == []
    libro.sin_atasco.set()
    _esperar("llm-libro-de-gasto")

    # Una si el hilo no llegó a recoger el primero antes que los demás.
    assert len(libro.llamadas) <= 2
    assert sum(libro.filas.values()) == pytest.approx(0.5)
    assert guardia.spent("daily") == pytest.approx(0.5)


def test_sin_hilos_libres_el_gasto_espera_al_siguiente(libro, monkeypatch):
    guardia = _guard(redis_client=None)
    with monkeypatch.context() as m:
        m.setattr(threading.Thread, "start", MagicMock(side_effect=RuntimeError("no threads")))
        guardia.record(0.2)
    _gastar(guardia, 0.1)
    assert sum(libro.filas.values()) == pytest.approx(0.3)


def test_si_postgres_cae_no_se_pierde_ni_se_duplica_y_deja_de_constar(libro):
    clock = FrozenClock()
    guardia = _guard(redis_client=None, clock=clock)
    _gastar(guardia, 0.2)
    libro.caido = True
    for _ in range(3):
        _gastar(guardia, 0.1)
    # Un solo intento fallido: recién caído no se insiste con cada gasto.
    assert len(libro.llamadas) == 2
    assert guardia.spent("daily") == pytest.approx(0.5)
    assert guardia.compartido(), "un corte breve no cambia nada"

    clock.t += 301
    assert not guardia.compartido()
    assert guardia.gasto_compartido() is None
    assert guardia.spent("daily") == pytest.approx(0.5), "lo último que se supo sigue contando"

    libro.caido = False
    clock.t += 30
    assert guardia.compartido()
    assert sum(libro.filas.values()) == pytest.approx(0.5)
    assert guardia.spent("daily") == pytest.approx(0.5)


def test_los_totales_se_leen_una_vez_por_minuto_y_rotan_con_el_dia(libro):
    clock = FrozenClock()
    guardia = _guard(redis_client=None, clock=clock)
    _gastar(guardia, 0.4)
    libro.llamadas.clear()
    for _ in range(50):
        guardia.check()
    assert libro.llamadas == []
    clock.t += 60
    for _ in range(50):
        guardia.check()
    assert libro.llamadas == [{}]

    clock.t += _DAY
    assert guardia.spent("daily") == 0.0
    assert guardia.spent("monthly") == pytest.approx(0.4)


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
    assert resp.json()["detail"].startswith("La plataforma ha llegado a su límite de uso de la IA")


def test_ask_en_monitor_no_corta(client, auth, monkeypatch):
    _agotado(monkeypatch, "monitor")
    monkeypatch.setattr("api.routes._ask_contexto._retrieve_docs", lambda *_a, **_k: [])
    assert _preguntar(client, auth).status_code == 200  # instrumenta pero no corta
