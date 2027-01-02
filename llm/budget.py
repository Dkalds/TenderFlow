"""Presupuesto de gasto LLM + circuit-breaker de coste.

RFC 2026-06-30 (llm-dependencia-gestionada): el RFC de tokens cerró la
*medición* (``llm_cost_usd_total``); este módulo cierra la *política*.

- :class:`BudgetGuard` acumula el gasto por ventana (día/mes) en Redis
  (``INCRBYFLOAT`` + TTL, consistente con ADR-006) con fallback in-memory si
  Redis no está disponible.
- El gasto global consta además en Postgres (``gasto_ia_diario``), que es lo único
  que comparten la API y los trabajos de GitHub Actions. Manda el mayor de los dos:
  ambos cuentan lo mismo y a cada uno le puede faltar algo, así que sumarlos
  contaría dos veces.
- ``check()`` se llama antes de iniciar un stream LLM. Si una ventana está
  agotada: en modo ``enforce`` (default) lanza :class:`LLMBudgetExceeded` (que
  ``/ask`` traduce a 429); en modo ``monitor`` solo sube la métrica
  ``llm_budget_exceeded_total`` y loguea — medir antes de cortar.
- ``record(cost_usd)`` lo alimenta ``llm/client.py::_record_usage`` con el
  mismo cálculo de coste que ya nutre ``llm_cost_usd_total``.

El estado por-ventana rota solo: las claves llevan la fecha (``YYYY-MM-DD`` /
``YYYY-MM``) y expiran por TTL, así que no hay que resetear contadores.

Además del tope global hay un tope diario **por sujeto** (``scope_key``, el
``user_id`` en texto que da ``shared.identity.sujeto_del_principal``; ADR-030):
sin él una sola cuenta agota la
ventana de todos los demás, que es una denegación de servicio barata. Los
acumuladores viven en claves distintas, así que el gasto de un usuario nunca
enmascara el del resto. ``scope_key`` es opcional: sin sujeto el guard se
comporta exactamente como antes (solo global).

``check()`` mira además si el administrador apagó la IA (la bandera
``ia_apagada``) y entonces lanza :class:`IAApagada`, también en ``monitor``. Y al
pasar del 80 % de un tope global, y al agotarlo, sale un correo por ventana.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

from observability.logging import get_logger
from observability.runtime_metrics import llm_budget_exceeded_total
from shared.numeric import formatear_numero
from shared.redis_client import (
    DEFAULT_CONNECT_TIMEOUT_S,
    DEFAULT_SOCKET_TIMEOUT_S,
    RedisCircuitBreaker,
    contrasena_redis,
    get_shared_redis_client,
    reset_shared_redis_clients,
)

log = get_logger(__name__)

_KEY_PREFIX = "llm:budget"
# TTLs holgados: la clave rota por fecha, el TTL solo evita basura en Redis.
_TTL_SECONDS = {"daily": 3 * 86400, "monthly": 40 * 86400}
#: Enfriamiento tras un fallo de Redis antes de reintentar (segundos).
_REDIS_BREAKER_S = 30.0
#: Tope de claves con gasto pendiente de sincronizar tras una caída de Redis.
_MAX_PENDIENTES_SYNC = 256
#: Cada cuánto se vuelve a leer si la IA está apagada (segundos).
_TTL_APAGADA_S = 60.0
#: Cada cuánto se vuelven a leer los totales de Postgres sin gasto propio que apuntar.
_TTL_LIBRO_S = 60.0
#: Enfriamiento tras un fallo de Postgres antes de volver a intentarlo.
_REINTENTO_LIBRO_S = 30.0
#: Sin lectura buena en este rato ya no consta lo que han gastado los demás.
_LIBRO_VIGENTE_S = 300.0
#: Parte de un tope global que avisa antes de llegar a él.
_PARTE_AVISO = 0.8
#: Si el correo del aviso no salió, cuánto se espera para repetirlo (segundos).
_REINTENTO_AVISO_S = 3600.0

BudgetMode = Literal["monitor", "enforce"]
BudgetScope = Literal["global", "user", "org"]


class _BudgetRedis(Protocol):
    """Subconjunto mínimo de ``redis.Redis`` que usa ``BudgetGuard``."""

    def get(self, key: str) -> object: ...
    def incrbyfloat(self, key: str, amount: float) -> object: ...
    def expire(self, key: str, ttl: int) -> object: ...
    def mget(self, keys: Sequence[str]) -> Iterable[object]: ...


_lector_ia_apagada: Callable[[], bool] | None = None


def register_lector_ia_apagada(lector: Callable[[], bool] | None) -> Callable[[], bool] | None:
    """Registra quién dice si la IA está apagada (inversión de capa: ``llm`` no lee la base).

    Lo registra ``db/connection.py`` al importarse. Devuelve el anterior.
    """
    global _lector_ia_apagada
    anterior, _lector_ia_apagada = _lector_ia_apagada, lector
    return anterior


#: Suma ``{día UTC: USD}`` a lo apuntado en la base y devuelve los totales ``(del día,
#: de su mes)`` de la fecha que se le pasa. Con ``{}`` solo lee.
LibroDeGasto = Callable[[Mapping[date, float], date], tuple[float, float]]

_libro_de_gasto: LibroDeGasto | None = None


def register_libro_de_gasto(libro: LibroDeGasto | None) -> LibroDeGasto | None:
    """Registra dónde consta el gasto en la base, como :func:`register_lector_ia_apagada`."""
    global _libro_de_gasto
    anterior, _libro_de_gasto = _libro_de_gasto, libro
    return anterior


# Sujeto al que atribuir el gasto cuando el llamador no puede pasarlo explícito.
# El coste real solo se conoce dentro de ``llm/client.py::_record_usage``, que no
# recibe al usuario; el borde HTTP lo deja aquí antes de arrancar el stream.
_current_subject: ContextVar[str | None] = ContextVar("llm_budget_subject", default=None)
# Organización a la que atribuir el gasto (C2.9). Mismo mecanismo y mismo
# motivo que el de arriba: `llm/client.py::_record_usage` calcula el coste
# real y no recibe ni al usuario ni a su organización.
_current_org: ContextVar[str | None] = ContextVar("llm_budget_org", default=None)


def bind_budget_org(org_key: str | None) -> None:
    """Fija la organización del gasto para el contexto actual (C2.9).

    Gemela de :func:`bind_budget_subject`, con las mismas reglas: sin token de
    reset, pensada para un contexto ya copiado.
    """
    _current_org.set(org_key or None)


def bind_budget_subject(scope_key: str | None) -> None:
    """Fija el sujeto del gasto para el contexto actual, sin token de reset.

    Pensado para llamarse dentro de un contexto ya copiado (``asyncio.to_thread``
    copia el contexto por llamada), donde la mutación muere con el thread y no
    puede filtrarse a otra request. Fuera de ese caso usá ``scope_key`` explícito.
    """
    _current_subject.set(scope_key)


class LLMBudgetExceeded(RuntimeError):
    """El presupuesto LLM de una ventana está agotado (solo en modo enforce)."""

    def __init__(
        self, window: str, spent: float, limit: float, scope: BudgetScope = "global"
    ) -> None:
        self.window = window
        self.spent = spent
        self.limit = limit
        self.scope = scope
        ambito = {
            "user": "de tu cuenta",
            "org": "de tu organización",
        }.get(scope, "global")
        super().__init__(
            f"Presupuesto LLM {window} {ambito} agotado "
            f"({spent:.4f} USD >= {limit:.4f} USD). "
            "Reintentá cuando la ventana rote o ampliá LLM_BUDGET_USD_*."
        )

    @property
    def motivo(self) -> str:
        """En corto, para el resumen de un trabajo por lotes."""
        return f"presupuesto {self.window} agotado"

    @property
    def para_personas(self) -> str:
        """Lo que lee quien pidió la IA, sin importes: el global es de toda la plataforma.

        Dice a quién corta: sin eso, quien agota su cuota cree que está todo caído.
        """
        quien = {
            "user": "Has llegado a tu límite",
            "org": "Tu organización ha llegado a su límite",
        }.get(self.scope, "La plataforma ha llegado a su límite")
        plazo, vuelve = (
            ("este mes", "el mes que viene") if self.window == "monthly" else ("hoy", "mañana")
        )
        return f"{quien} de uso de la IA por {plazo}. Vuelve a intentarlo {vuelve}."


class IAApagada(LLMBudgetExceeded):
    """El administrador apagó la IA: para quien llama, lo mismo que un tope agotado."""

    def __init__(self) -> None:
        super().__init__("apagada", 0.0, 0.0)

    def __str__(self) -> str:
        return "La IA está apagada por el administrador de la plataforma."

    @property
    def motivo(self) -> str:
        return "la IA está apagada"

    @property
    def para_personas(self) -> str:
        return str(self)


@dataclass(frozen=True)
class GastoCompartido:
    """Lo gastado, en USD. Los repartos son de hoy y solo traen a quien gastó.

    ``None`` en los repartos = sin dato: solo los lleva Redis.
    """

    hoy: float
    mes: float
    organizaciones: dict[int, float] | None
    usuarios: dict[int, float] | None


class BudgetGuard:
    """Acumulador de gasto LLM por ventana con enforcement configurable.

    ``clock`` y ``redis_client`` son inyectables para tests deterministas
    (reloj congelado, Redis falso) sin dependencias nuevas.
    """

    def __init__(
        self,
        *,
        daily_limit_usd: float,
        monthly_limit_usd: float,
        daily_limit_usd_per_user: float = 0.0,
        daily_limit_usd_per_org: float = 0.0,
        mode: BudgetMode = "monitor",
        clock: Callable[[], float] | None = None,
        redis_client: Any | None = None,
    ) -> None:
        self.daily_limit_usd = daily_limit_usd
        self.monthly_limit_usd = monthly_limit_usd
        self.daily_limit_usd_per_user = daily_limit_usd_per_user
        self.daily_limit_usd_per_org = daily_limit_usd_per_org
        self.mode: BudgetMode = mode
        self._clock = clock or time.time
        self._redis = redis_client
        self._redis_inyectado = redis_client is not None
        self._sin_redis_url = False
        self._breaker = RedisCircuitBreaker(cooldown_s=_REDIS_BREAKER_S, componente="llm_budget")
        self._lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._sync_en_curso = False
        # Fallback in-memory: key -> (acumulado, expira_epoch).
        self._mem: dict[str, tuple[float, float]] = {}
        # Deltas acumulados durante una caída de Redis: key -> (importe_usd, ttl).
        self._pendientes_sync: dict[str, tuple[float, int]] = {}
        self._apagada = False
        self._releer_apagada_en = 0.0
        #: Avisos de tope ya lanzados: clave -> desde cuándo se puede repetir.
        self._avisos: dict[str, float] = {}
        # Gasto propio que aún no consta en Postgres, por día: sin enviar y enviándose.
        self._por_apuntar: dict[date, float] = {}
        self._apuntandose: dict[date, float] = {}
        self._apuntador_en_marcha = False
        self._libro_lock = threading.Lock()
        #: Lo último que dijo Postgres: (día de la lectura, total del día, total del mes).
        self._libro: tuple[date, float, float] | None = None
        self._libro_leido_en = 0.0
        self._releer_libro_en = 0.0
        self._libro_en_pausa_hasta = 0.0

    # ── Backend ──────────────────────────────────────────────────────────

    def _get_redis(self) -> _BudgetRedis | None:
        """Cliente Redis compartido (con enfriamiento recuperable); None si no hay o en cooldown."""
        if not self._breaker.esta_activo():
            return None
        if self._redis is not None:
            return self._redis  # type: ignore[no-any-return]  # redis_client inyectable en tests
        if self._redis_inyectado or self._sin_redis_url:
            return None
        from config import settings

        if not settings.REDIS_URL:
            self._sin_redis_url = True
            return None
        try:
            self._redis = get_shared_redis_client(
                settings.REDIS_URL,
                password=contrasena_redis(settings),
                decode_responses=True,
                socket_timeout=DEFAULT_SOCKET_TIMEOUT_S,
                socket_connect_timeout=DEFAULT_CONNECT_TIMEOUT_S,
            )
        except Exception as exc:
            log.warning("llm_budget_redis_unavailable_fallback_memory", exc_info=True)
            self._breaker.abrir("connect", exc)
            return None
        return self._redis

    def _registrar_fallo_redis(self, operacion: str, exc: BaseException) -> None:
        """Abre el cortacircuitos temporalmente y degrada a memoria hasta el cooldown."""
        log.warning("llm_budget_redis_error_fallback_memory", operacion=operacion, error=str(exc))
        self._breaker.abrir(operacion, exc)

    def _encolar_pendiente_sync(self, key: str, amount: float, ttl: int) -> None:
        """Anota gasto acumulado durante una caída de Redis para volcarlo al recuperarse."""
        with self._lock:
            actual, ttl_actual = self._pendientes_sync.get(key, (0.0, ttl))
            if (
                key not in self._pendientes_sync
                and len(self._pendientes_sync) >= _MAX_PENDIENTES_SYNC
            ):
                return
            self._pendientes_sync[key] = (actual + amount, max(ttl_actual, ttl))

    def _sincronizar_pendientes(self, client: _BudgetRedis) -> bool:
        """Vuelca a Redis el gasto acumulado durante una caída antes de operar.

        Mantiene ``_sync_en_curso`` activo antes de vaciar ``_pendientes_sync``
        para que ningún hilo concurrente lea Redis antes de terminar el volcado,
        y separa ``incrbyfloat`` de ``expire`` para no duplicar el gasto si solo
        falla el refresco de TTL.
        """
        if not self._sync_en_curso and not self._pendientes_sync:
            return True
        with self._sync_lock:
            if not self._breaker.esta_activo():
                return False
            with self._lock:
                if not self._pendientes_sync:
                    return True
                self._sync_en_curso = True
                pendientes = list(self._pendientes_sync.items())
                self._pendientes_sync.clear()
            try:
                for idx, (key, (amount, ttl)) in enumerate(pendientes):
                    try:
                        client.incrbyfloat(key, amount)
                    except Exception as exc:
                        for rem_key, (rem_amount, rem_ttl) in pendientes[idx:]:
                            self._encolar_pendiente_sync(rem_key, rem_amount, rem_ttl)
                        self._registrar_fallo_redis("sync_pendientes", exc)
                        return False
                    try:
                        client.expire(key, ttl)
                    except Exception as exc:
                        # ``incrbyfloat`` ya se aplicó: solo re-encolar las siguientes.
                        for rem_key, (rem_amount, rem_ttl) in pendientes[idx + 1 :]:
                            self._encolar_pendiente_sync(rem_key, rem_amount, rem_ttl)
                        self._registrar_fallo_redis("sync_pendientes_expire", exc)
                        return False
                with self._lock:
                    self._mem.clear()
                return True
            finally:
                self._sync_en_curso = False

    def _preparar_redis(self) -> _BudgetRedis | None:
        client = self._get_redis()
        if client is None:
            return None
        if not self._sincronizar_pendientes(client):
            return None
        return client

    # ── Libro en Postgres ────────────────────────────────────────────────

    def _apuntar(self, cost_usd: float) -> None:
        """Deja el gasto para Postgres sin hacer esperar a quien pregunta.

        Un solo hilo por proceso: lo que llega mientras escribe va junto en la
        escritura siguiente. No es ``daemon`` para que un trabajo que termina no se
        lleve el último gasto sin apuntar.

        shortcut: si Postgres falla justo en la última escritura, ese gasto no consta;
        reintentar al salir si el correo de tope llega tarde alguna vez.
        """
        if _libro_de_gasto is None:
            return
        hoy = self._ahora().date()
        with self._lock:
            self._por_apuntar[hoy] = self._por_apuntar.get(hoy, 0.0) + cost_usd
            if self._apuntador_en_marcha:
                return
            self._apuntador_en_marcha = True
        try:
            threading.Thread(target=self._vaciar_por_apuntar, name="llm-libro-de-gasto").start()
        except RuntimeError as exc:  # sin hilos libres: lo apunta el siguiente gasto o lectura
            log.warning("llm_budget_libro_error", error=str(exc)[:200])
            with self._lock:
                self._apuntador_en_marcha = False

    def _vaciar_por_apuntar(self) -> None:
        sigue = True
        while sigue:
            # Recién caída no se insiste: lo pendiente espera al siguiente gasto o lectura.
            escrito = self._clock() >= self._libro_en_pausa_hasta and self._sincronizar_libro()
            with self._lock:
                sigue = escrito and bool(self._por_apuntar)
                self._apuntador_en_marcha = sigue

    def _sincronizar_libro(self) -> bool:
        """Apunta lo pendiente y se trae los totales, en un solo viaje. ¿Ha contestado?"""
        libro = _libro_de_gasto
        if libro is None:
            return False
        with self._libro_lock:
            hoy = self._ahora().date()
            with self._lock:
                self._apuntandose, self._por_apuntar = self._por_apuntar, {}
            try:
                del_dia, del_mes = libro(self._apuntandose, hoy)
            except Exception as exc:
                log.warning("llm_budget_libro_error", error=str(exc)[:200])
                with self._lock:
                    for dia, usd in self._apuntandose.items():
                        self._por_apuntar[dia] = self._por_apuntar.get(dia, 0.0) + usd
                    self._apuntandose = {}
                self._libro_en_pausa_hasta = self._clock() + _REINTENTO_LIBRO_S
                self._releer_libro_en = self._libro_en_pausa_hasta
                return False
            with self._lock:
                self._libro = (hoy, del_dia, del_mes)
                self._apuntandose = {}
            self._libro_leido_en = self._clock()
            self._releer_libro_en = self._clock() + _TTL_LIBRO_S
            return True

    def _gasto_en_libro(self, window: str) -> float:
        """Lo que consta en Postgres de la ventana, más lo propio que aún no ha llegado."""
        if _libro_de_gasto is None:
            return 0.0
        if self._clock() >= self._releer_libro_en:
            # Antes de leer: mientras, los demás hilos siguen con lo que sabían.
            self._releer_libro_en = self._clock() + _TTL_LIBRO_S
            self._sincronizar_libro()
        hoy = self._ahora().date()

        def _en_ventana(dia: date) -> bool:
            return (
                dia == hoy if window == "daily" else (dia.year, dia.month) == (hoy.year, hoy.month)
            )

        with self._lock:
            propio = sum(
                usd
                for pendientes in (self._por_apuntar, self._apuntandose)
                for dia, usd in pendientes.items()
                if _en_ventana(dia)
            )
            if self._libro is None:
                return propio
            leido, del_dia, del_mes = self._libro
            if not _en_ventana(leido):
                return propio
            return propio + (del_dia if window == "daily" else del_mes)

    def _libro_vigente(self) -> bool:
        return self._libro is not None and self._clock() - self._libro_leido_en <= _LIBRO_VIGENTE_S

    # ── Claves por ventana ───────────────────────────────────────────────

    def _ahora(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), tz=UTC)

    def _key(self, window: str, scope_key: str | None = None) -> str:
        now = self._ahora()
        stamp = now.strftime("%Y-%m-%d") if window == "daily" else now.strftime("%Y-%m")
        if scope_key:
            return f"{_KEY_PREFIX}:u:{scope_key}:{window}:{stamp}"
        return f"{_KEY_PREFIX}:{window}:{stamp}"

    def _org(self, org_key: str | None) -> str | None:
        """Organización efectiva: la explícita gana sobre la del contexto.

        El prefijo `org:` va aquí y en un solo sitio: sin él, una organización
        con id "7" y el usuario 7 compartirían acumulador.
        """
        efectiva = org_key or _current_org.get()
        return f"org:{efectiva}" if efectiva else None

    def _subject(self, scope_key: str | None) -> str | None:
        """Sujeto efectivo: el explícito gana sobre el del contexto."""
        return scope_key or _current_subject.get()

    # ── In-memory fallback ───────────────────────────────────────────────

    def _mem_incr(self, key: str, amount: float, ttl: int) -> None:
        now = self._clock()
        with self._lock:
            current, expires = self._mem.get(key, (0.0, now + ttl))
            if expires <= now:
                current, expires = 0.0, now + ttl
            self._mem[key] = (current + amount, expires)
            # Poda de claves rotadas para que el dict no crezca sin límite.
            expired = [k for k, (_, exp) in self._mem.items() if exp <= now]
            for k in expired:
                del self._mem[k]

    def _mem_get(self, key: str) -> float:
        now = self._clock()
        with self._lock:
            current, expires = self._mem.get(key, (0.0, 0.0))
            return current if expires > now else 0.0

    # ── API pública ──────────────────────────────────────────────────────

    def spent(self, window: str, scope_key: str | None = None) -> float:
        """Gasto acumulado (USD) de la ventana actual, global o del sujeto.

        El global es el mayor entre Redis y Postgres; el de un sujeto, solo de Redis.
        """
        en_redis = self._en_redis_o_memoria(self._key(window, scope_key))
        return en_redis if scope_key else max(en_redis, self._gasto_en_libro(window))

    def _en_redis_o_memoria(self, key: str) -> float:
        client = self._preparar_redis()
        if client is not None:
            try:
                raw = client.get(key)
            except Exception as exc:
                self._registrar_fallo_redis("get", exc)
            else:
                self._breaker.registrar_exito()
                return float(str(raw)) if raw is not None else 0.0
        return self._mem_get(key)

    def compartido(self) -> bool:
        """¿Consta en Redis o en Postgres? En memoria solo sabe del gasto de este proceso."""
        self.spent("monthly")
        return self._get_redis() is not None or self._libro_vigente()

    def _incr(self, key: str, cost_usd: float, ttl: int) -> None:
        client = self._preparar_redis()
        if client is not None:
            try:
                client.incrbyfloat(key, cost_usd)
                # La clave rota por fecha: refrescar TTL es inofensivo.
                client.expire(key, ttl)
            except Exception as exc:
                self._registrar_fallo_redis("incrbyfloat", exc)
            else:
                self._breaker.registrar_exito()
                return
        self._mem_incr(key, cost_usd, ttl)
        if not self._sin_redis_url:
            self._encolar_pendiente_sync(key, cost_usd, ttl)

    def record(
        self, cost_usd: float, scope_key: str | None = None, org_key: str | None = None
    ) -> None:
        """Suma ``cost_usd`` al acumulado de ambas ventanas (best-effort).

        Con sujeto (explícito o del contexto) alimenta además su acumulador
        diario, y con organización el de ella. Solo los diarios: los topes por
        sujeto y por organización son diarios, y un contador mensual que nadie
        lee es estado que hay que purgar sin ganar nada.

        **Un cubo que no se alimenta nunca corta.** Es el modo de fallo de
        cualquier tope por ámbito: la comprobación existe, el límite está
        configurado, y el acumulador se queda en cero porque `record` no lo
        toca. Por eso el cubo de organización se escribe aquí y no solo se
        comprueba en `check`.
        """
        if cost_usd <= 0:
            return
        for window, ttl in _TTL_SECONDS.items():
            self._incr(self._key(window), cost_usd, ttl)
        for scope in (self._subject(scope_key), self._org(org_key)):
            if scope:
                self._incr(self._key("daily", scope), cost_usd, _TTL_SECONDS["daily"])
        self._apuntar(cost_usd)

    def ia_apagada(self) -> bool:
        """Si el administrador apagó la IA. Se relee cada minuto.

        Si la lectura falla vale lo último que se supo, y sin nada sabido la IA
        está encendida: una base caída no puede apagar el asistente.
        """
        if _lector_ia_apagada is not None and self._clock() >= self._releer_apagada_en:
            # Antes de leer: mientras, los demás hilos siguen con lo que sabían.
            self._releer_apagada_en = self._clock() + _TTL_APAGADA_S
            try:
                self._apagada = _lector_ia_apagada()
            except Exception as exc:
                log.warning("llm_ia_apagada_sin_leer", error=str(exc)[:200])
        return self._apagada

    def gasto_compartido(
        self, organizaciones: Iterable[int] = (), usuarios: Iterable[int] = ()
    ) -> GastoCompartido | None:
        """El gasto global y el de hoy de esas cuentas, en un solo viaje a Redis.

        Sin Redis, solo el global, de Postgres; sin ninguno, ``None``, a diferencia de
        :meth:`spent`: la memoria del proceso solo sabe de lo suyo, y enseñarla sería dar
        por medido lo que no lo está.
        """
        hoy_pg, mes_pg = self._gasto_en_libro("daily"), self._gasto_en_libro("monthly")
        sin_reparto = GastoCompartido(hoy_pg, mes_pg, None, None) if self._libro_vigente() else None
        client = self._preparar_redis()
        if client is None:
            return sin_reparto
        cuentas = [(True, i, f"org:{i}") for i in organizaciones]
        cuentas += [(False, i, str(i)) for i in usuarios]
        claves = [self._key("daily"), self._key("monthly")]
        claves += [self._key("daily", sujeto) for _, _, sujeto in cuentas]
        try:
            hoy, mes, *resto = (float(str(v or 0)) for v in client.mget(claves))
        except Exception as exc:
            self._registrar_fallo_redis("mget", exc)
            return sin_reparto
        self._breaker.registrar_exito()
        gastado = list(zip(cuentas, resto, strict=True))
        return GastoCompartido(
            hoy=max(hoy, hoy_pg),
            mes=max(mes, mes_pg),
            organizaciones={i: usd for (es_org, i, _), usd in gastado if es_org and usd > 0},
            usuarios={i: usd for (es_org, i, _), usd in gastado if not es_org and usd > 0},
        )

    def _avisar(self, window: str, spent: float, limit: float) -> None:
        """Lanza el correo del 80 % o del tope agotado, una vez por ventana.

        En otro hilo: el SMTP puede tardar 15 s y quien pregunta está esperando. No es
        ``daemon`` para que un trabajo que termina no se lleve el correo sin mandar.
        """
        if spent < limit * _PARTE_AVISO:
            return
        clave = f"{self._key(window)}:{'agotado' if spent >= limit else 'cerca'}"
        with self._lock:
            if self._clock() < self._avisos.get(clave, 0.0):
                return
            self._avisos[clave] = self._clock() + _REINTENTO_AVISO_S
        threading.Thread(
            target=self._enviar_aviso, args=(clave, window, spent, limit), name="llm-aviso-tope"
        ).start()

    def _enviar_aviso(self, clave: str, window: str, spent: float, limit: float) -> None:
        from observability.alerts import notify

        agotado = spent >= limit
        cual, vuelve = (
            ("del día", "mañana")
            if window == "daily"
            else ("del mes", "el día 1 del mes que viene")
        )
        gastado, tope = (formatear_numero(v, decimales=2) for v in (spent, limit))
        if self.mode == "monitor":
            efecto = "El tope solo avisa (LLM_BUDGET_MODE=monitor): la IA sigue contestando."
        else:
            efecto = (
                f"{'El' if agotado else 'Al llegar al tope, el'} asistente, los resúmenes, los "
                "guiones, la lectura de pliegos y actas y el etiquetado de cada carga de datos se "
                f"paran hasta {vuelve} (00:00 UTC)."
            )
        titulo = "agotado el tope" if agotado else "gastado más del 80 % del tope"
        resultado = notify(
            "error" if agotado else "warn",
            f"IA: {titulo} {cual}",
            f"Van {gastado} USD de {tope}. {efecto}\n"
            "Con los modelos de NVIDIA el importe es nocional: no se factura.\n"
            "Quién lo gasta y cómo apagar la IA: en la consola, Ejecuciones.",
            dedup_key=clave,
            cooldown_s=_TTL_SECONDS[window],
        )
        if resultado != "fallida":
            self._avisos[clave] = math.inf

    def _check_window(
        self, window: str, limit: float, scope: BudgetScope, subject: str | None
    ) -> None:
        if limit <= 0:
            return
        spent = self.spent(window, subject)
        if scope == "global":
            self._avisar(window, spent, limit)
        if spent < limit:
            return
        # La métrica no tiene label de ámbito (su definición es de otro módulo):
        # el sufijo en `window` distingue las series sin tocar el contrato.
        label = window if scope == "global" else f"{window}_{scope}"
        llm_budget_exceeded_total.labels(window=label, mode=self.mode).inc()
        log.warning(
            "llm_budget_exceeded",
            mode=self.mode,
            window=window,
            scope=scope,
            spent_usd=round(spent, 4),
            limit_usd=limit,
        )
        if self.mode == "enforce":
            raise LLMBudgetExceeded(window, spent, limit, scope=scope)

    def check(self, scope_key: str | None = None, org_key: str | None = None) -> None:
        """Verifica los presupuestos; lanza :class:`LLMBudgetExceeded` en enforce.

        Con sujeto se verifica también su ventana diaria. El orden importa: los
        topes globales se evalúan primero porque agotarlos corta a todo el
        mundo, mientras que el del sujeto solo corta a ese usuario.

        En modo ``monitor`` no lanza: sube ``llm_budget_exceeded_total`` y
        loguea warning, para poder observar cuántas requests se habrían
        cortado antes de activar el enforcement. Con la IA apagada lanza
        siempre :class:`IAApagada`, haya o no topes.
        """
        if self.ia_apagada():
            raise IAApagada
        self._check_window("daily", self.daily_limit_usd, "global", None)
        self._check_window("monthly", self.monthly_limit_usd, "global", None)
        # C2.9 — el cubo de la ORGANIZACIÓN va antes que el del usuario, por el
        # mismo criterio que pone el global el primero: agotar el de la
        # organización corta a todo su equipo, y el del usuario solo a uno. El
        # 429 dice cuál se agotó, así que quien lo recibe sabe si esperar o
        # hablar con su administrador.
        org = self._org(org_key)
        if org:
            self._check_window("daily", self.daily_limit_usd_per_org, "org", org)
        subject = self._subject(scope_key)
        if subject:
            self._check_window("daily", self.daily_limit_usd_per_user, "user", subject)


# ── Singleton por proceso ────────────────────────────────────────────────

_guard: BudgetGuard | None = None
_guard_lock = threading.Lock()


def get_budget_guard() -> BudgetGuard:
    """Guard singleton configurado desde settings (lazy)."""
    global _guard
    if _guard is None:
        with _guard_lock:
            if _guard is None:
                from config import settings

                _guard = BudgetGuard(
                    daily_limit_usd=settings.LLM_BUDGET_USD_DAILY,
                    monthly_limit_usd=settings.LLM_BUDGET_USD_MONTHLY,
                    daily_limit_usd_per_user=settings.LLM_BUDGET_USD_DAILY_PER_USER,
                    daily_limit_usd_per_org=settings.LLM_BUDGET_USD_DAILY_PER_ORG,
                    mode=settings.LLM_BUDGET_MODE,
                )
    return _guard


def medio_mes_gastado() -> bool:
    """¿Se ha ido ya la mitad del presupuesto LLM del mes? El resto es del asistente."""
    from config import settings

    tope = settings.LLM_BUDGET_USD_MONTHLY / 2
    return tope > 0 and get_budget_guard().spent("monthly") >= tope


def queda_medio_presupuesto() -> bool:
    """¿Consta que no se ha gastado la mitad del día ni del mes?

    Sin contador compartido, o sin tope del mes, no.
    """
    from config import settings

    medio_dia = settings.LLM_BUDGET_USD_DAILY / 2
    return (
        settings.LLM_BUDGET_USD_MONTHLY > 0
        and not medio_mes_gastado()
        and not (medio_dia > 0 and get_budget_guard().spent("daily") >= medio_dia)
        and get_budget_guard().compartido()
    )


def reset_budget_guard() -> None:
    """Descarta el singleton (para tests que cambian settings)."""
    global _guard
    with _guard_lock:
        _guard = None
    reset_shared_redis_clients()
