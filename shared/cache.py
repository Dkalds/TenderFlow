"""Cache unificado con backends Memory (LRU+TTL) y Redis.

Reemplaza las implementaciones históricas de caché con una única implementación
thread-safe y correctamente testeada.

Uso::

    from shared.cache import get_cache

    cache = get_cache("api")          # namespace "api", backend auto-detectado
    cache.set("key", value, ttl=60)
    value = cache.get("key")

Backends:
  - **Memory** (default): ``OrderedDict`` con LRU eviction y TTL por entrada.
    Thread-safe con ``threading.Lock``.
  - **Redis** (si ``REDIS_URL`` está configurado): Compartido entre procesos/workers.
    Falla de forma silenciosa volviendo a Memory si Redis no está disponible,
    tanto al arrancar (si el ``PING`` inicial falla, devuelve el backend con el
    cortacircuitos ya abierto para reintentar tras el cooldown) como en
    caliente (ver :class:`_RedisBackend`).

Redis y el event loop
---------------------
El cliente Redis es **síncrono** (redis-py) y lo siguen usando llamadores
síncronos (jobs, ``run_db``). Desde un ``async def`` no se le llama directamente:
se usan los métodos ``a*`` de los backends (``aget``, ``aset``,
``aget_respuesta``…), que despachan la E/S a un hilo con
``anyio.to_thread.run_sync`` — el backend en memoria no tiene E/S y responde en
el propio loop. Se descartó ``redis.asyncio``: un cliente asíncrono queda atado
al loop que lo creó (la suite abre uno por ``TestClient``) y exigiría un segundo
pool de conexiones para los llamadores síncronos. Un salto a un hilo cuesta
décimas de milisegundo; lo que había que evitar era parar el loop, no el hilo.
``tests/test_async_handlers_no_blocking_io.py`` vigila los wrappers async de
este módulo.

Capas de caché del sistema
--------------------------

Este módulo es una de varias. La tabla existe porque la pregunta que más cuesta
responder tras una ingesta no es «¿hay caché?» sino «¿quién invalida cuál?», y
la respuesta estaba repartida por siete ficheros. ``api/cache.py`` —una fachada
de 57 líneas sobre este módulo, con su propio ``cache_key``— se retiró el
2026-09-03 justo por eso: era una capa más que contar sin ser una capa más.

============================== ==================================== =========================================
Capa                           Qué guarda                           Quién la invalida tras una ingesta
============================== ==================================== =========================================
``shared/cache`` (este)        Respuestas de endpoints por           **Nadie: expira por TTL.** Es la
                               namespace (``api``, ``analytics``,    decisión, no un olvido — la mayoría de
                               ``llm_resumen``…); las de             los namespaces tienen TTL de 60-300 s.
                               ``cache_response``, ya serializadas   Excepción: ``cache_response`` con
                               y con su ``ETag``                     ``hasta_ingesta`` guarda la señal de
                                                                     ingesta con la que calculó, con un TTL
                                                                     de 1 h. Una respuesta caducada se sirve
                                                                     mientras se recalcula.
                                                                     Las invalidaciones puntuales por acción
                                                                     del usuario (no por ingesta) usan
                                                                     :func:`invalidate_user_scoped` y
                                                                     :func:`invalidate_organization_scoped`.
``services/_data_cache``       Agregados de solo lectura de la       La **señal de ingesta**: el scraper
(``SignalAwareCache``)         capa de servicios (señales de          escribe la marca al terminar y la
                               scoring, lo que no está en plazo)     siguiente lectura recarga. La marca se
                                                                     repite al acabar los precálculos.
``services/analytics/``        La lista de órganos de los últimos    La **señal de ingesta** y el día van en
``organos_lista``              ocho ámbitos, por proceso             la clave; TTL de 10 min.
``db/cache_signal``        La marca de tiempo de esa señal       Se **escribe** en la ingesta (event log
                               (event log de Postgres + fichero      de Postgres); las lecturas se memoizan
                               centinela como fallback)              5 s.
ETag (``api/middleware``)      Nada en servidor: emite ``ETag`` y    El **cuerpo de la respuesta**. Si el
                               responde 304 (respeta la que ya       dato cambia, el hash cambia y el 304
                               trae una respuesta de                 deja de emitirse. No hay que invalidar.
                               ``cache_response``)
``functools.lru_cache``        Config derivada y cara de recalcular  Nadie en caliente: **muere con el
de proceso                     (claves de firma, catálogos i18n,     proceso**. Lo que sí se invalida a mano
                               versión del servicio)                 es ``shared/signing`` tras rotar clave
                                                                     (``reload_keys``).
Nonce store                    Nonces OAuth de un solo uso           TTL de ``cachetools.TTLCache`` (o la
(``shared/auth_core``)                                               tabla equivalente). Ajeno a la ingesta.
Rate limiting — Redis          Ventana deslizante por clave          TTL de la propia ventana.
(``services/rate_limiting``)
Rate limiting — Postgres       Lo mismo, en la tabla ``rate_limits`` La poda de la ventana. Es el fallback
(``services/rate_limiting``)                                         cuando no hay Redis; los dos backends
                                                                     nunca se coordinan entre sí.
============================== ==================================== =========================================

Lo que **desapareció** de esta tabla el 2026-09-03: el store en memoria de los
jobs de export asíncrono (``api/routes/exports.py``), que era un ``dict`` de
proceso con TTL de 15 minutos. Se retiró con los endpoints que lo usaban.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import anyio.to_thread

from observability.logging import get_logger
from shared.redis_client import (
    DEFAULT_BREAKER_S,
    contrasena_redis,
    get_shared_redis_client,
    reset_shared_redis_clients,
)

log = get_logger(__name__)

_MEMORY_MAX_SIZE = 256  # entradas máximas por namespace en modo memory

#: Prefijo interno en Redis para conjuntos de índices secundarios ``O(K)``.
_PREFIJO_INDICE = "__idx__:"

#: Namespace de las respuestas de la API REST. Cambiarlo invalida de golpe las
#: entradas vivas en Redis.
API_NAMESPACE = "api"


def cache_key(*parts: object) -> str:
    """Clave determinista a partir de varios componentes.

    Formato heredado (``licsap:`` + los 16 primeros hex de un MD5): cambiarlo
    habría dejado huérfanas las entradas ya escritas en Redis, que es exactamente el efecto
    que se quería evitar al unificar las dos capas.

    MD5 sin ``usedforsecurity``: es un identificador de caché, no un resumen
    criptográfico; nadie autentica nada con esto.
    """
    raw = ":".join(str(p) for p in parts)
    return "licsap:" + hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()[:16]


#: Namespace de las respuestas del LLM (C5.5).
LLM_NAMESPACE = "llm_respuestas"

#: TTL de una respuesta cacheada. 24 h, como pide el ítem.
#:
#: El límite no es el modelo sino el **corpus**: el contexto se reconstruye en
#: cada request y su huella entra en la clave, así que un pliego nuevo invalida
#: la entrada por sí solo. Lo que el TTL cubre es lo que la huella no ve — un
#: cambio de temperatura del proveedor, un modelo re-desplegado con el mismo
#: nombre — y para eso un día es suficiente.
LLM_CACHE_TTL_SECONDS = 86_400


def llm_cache_key(
    *,
    modo: str,
    modelo: str,
    prompt_version: str,
    contexto: object,
) -> str:
    """Clave de una respuesta del LLM: modo + modelo + versión de prompt + contexto.

    Los cuatro componentes son necesarios y ninguno es redundante:

    - **modo** y **modelo** cambian la respuesta con el mismo contexto.
    - **prompt_version** es el hash del *system prompt* vigente, no un número a
      mano. Sin él, cambiar el prompt —como hizo C5.3 al pedir citas— seguiría
      sirviendo durante 24 h respuestas generadas bajo el prompt anterior, sin
      las citas que la UI ya espera. Un número manual sirve igual hasta el día
      que alguien olvide subirlo, que es el día que importa.
    - **contexto**: la huella de los documentos y fragmentos enviados. Es lo que
      hace que un pliego recién indexado invalide la entrada.
    """
    return cache_key("llm", modo, modelo, prompt_version, contexto)


# ---------------------------------------------------------------------------
# Respuesta cacheada por ``cache_response``
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _RespuestaCacheada:
    """Una respuesta de endpoint lista para servir: el JSON exacto y su ``ETag``.

    Se guarda **serializada** y no como ``dict``: en un acierto el cuerpo sale
    tal cual, sin volver a validarlo contra el ``response_model`` ni a
    serializarlo, que era trabajo de CPU dentro del event loop en cada acierto.
    La ``ETag`` se calcula una sola vez, al guardar, con la misma fórmula que
    el ``ETagMiddleware`` (:func:`shared.etag.etag_debil`): así el middleware no
    hashea el cuerpo en cada acierto, y un fallo y un acierto del mismo cuerpo
    llevan la misma etiqueta.

    ``fresca_hasta`` (hora Unix) y ``senal`` (la de ingesta con la que se calculó)
    dicen si sigue al día: el backend la guarda un rato más, para servirla
    mientras se recalcula (``api.cache_http``). Caducada, solo la sirve el
    ``commit`` que la calculó.
    """

    cuerpo: bytes
    etag: str
    fresca_hasta: float = math.inf
    senal: float = 0.0
    commit: str = ""


#: Prefijo de una respuesta cacheada en Redis. Una entrada con otro formato no lo
#: lleva y se trata como fallo: se recalcula y se sobrescribe, sin mezclar
#: formatos. Mientras convivan dos versiones en un despliegue, cada una ignora lo
#: que escribe la otra.
_MARCA_RESPUESTA = "tf-respuesta-v2\n"


def _codificar_respuesta(entrada: _RespuestaCacheada) -> str:
    """Marca, cuándo y con qué se calculó, etag y cuerpo, uno por línea: se parte sin parsear JSON."""
    return (
        f"{_MARCA_RESPUESTA}{entrada.fresca_hasta!r}\n{entrada.senal!r}\n{entrada.commit}\n"
        f"{entrada.etag}\n{entrada.cuerpo.decode('utf-8')}"
    )


def _decodificar_respuesta(crudo: object) -> _RespuestaCacheada | None:
    """Inversa de :func:`_codificar_respuesta`; ``None`` si no tiene ese formato."""
    if isinstance(crudo, bytes):
        crudo = crudo.decode("utf-8", errors="replace")
    if not isinstance(crudo, str) or not crudo.startswith(_MARCA_RESPUESTA):
        return None
    try:
        fresca_hasta, senal, commit, etag, cuerpo = crudo[len(_MARCA_RESPUESTA) :].split("\n", 4)
        if not etag:
            return None
        return _RespuestaCacheada(
            cuerpo.encode("utf-8"), etag, float(fresca_hasta), float(senal), commit
        )
    except ValueError:  # faltan líneas o un número no lo es
        return None


def _como_respuesta(valor: object) -> _RespuestaCacheada | None:
    return valor if isinstance(valor, _RespuestaCacheada) else None


def _segundos_redis(ttl: float) -> int:
    """TTL entero para ``SETEX``: nunca 0, que Redis rechaza como plazo inválido."""
    return max(1, math.ceil(ttl))


# ---------------------------------------------------------------------------
# Backend abstracto (duck-typed Protocol)
# ---------------------------------------------------------------------------


class _MemoryBackend:
    """Cache en memoria con LRU eviction, TTL e índices secundarios ``O(K)``. Thread-safe."""

    def __init__(self, max_size: int = _MEMORY_MAX_SIZE) -> None:
        self._store: OrderedDict[str, tuple[object, float]] = OrderedDict()
        self._indices: dict[str, set[str]] = {}
        self._key_indices: dict[str, tuple[str, ...]] = {}
        self._lock = threading.Lock()
        self._max_size = max_size

    def _quitar(self, key: str) -> tuple[object, float] | None:
        for idx in self._key_indices.pop(key, ()):
            grupo = self._indices.get(idx)
            if grupo is not None:
                grupo.discard(key)
                if not grupo:
                    del self._indices[idx]
        return self._store.pop(key, None)

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at != -1 and time.monotonic() > expires_at:
                self._quitar(key)
                return None
            # LRU: mover al final (most recently used)
            self._store.move_to_end(key)
            return value

    def set(
        self, key: str, value: object, ttl: float = 60.0, indices: tuple[str, ...] = ()
    ) -> None:
        with self._lock:
            now = time.monotonic()
            self._quitar(key)
            # Evicción: primero los expirados, luego LRU si aún hace falta
            if len(self._store) >= self._max_size:
                for k in [k for k, (_, exp) in self._store.items() if exp != -1 and exp < now]:
                    self._quitar(k)
            while len(self._store) >= self._max_size:
                self._quitar(next(iter(self._store)))
            self._store[key] = (value, -1 if ttl <= 0 else now + ttl)
            self._key_indices[key] = indices
            for idx in indices:
                self._indices.setdefault(idx, set()).add(key)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._indices.clear()
            self._key_indices.clear()

    def invalidar_por_indice(self, indice: str) -> int:
        """Elimina en ``O(K)`` las claves registradas bajo ``indice``."""
        with self._lock:
            now = time.monotonic()
            quitadas = [self._quitar(k) for k in self._indices.pop(indice, ())]
            return sum(1 for e in quitadas if e is not None and (e[1] == -1 or e[1] > now))

    # -- respuestas de ``cache_response`` -----------------------------------

    def get_respuesta(self, key: str) -> _RespuestaCacheada | None:
        return _como_respuesta(self.get(key))

    # -- variantes para ``async def`` ---------------------------------------
    #
    # Mismo contrato que en ``_RedisBackend``, para que el llamador async no
    # tenga que distinguir backends. Aquí no hay E/S —un ``dict`` con un lock
    # que nadie retiene más que unos microsegundos—, así que se responde en el
    # propio event loop: un salto a un hilo costaría más que la operación.

    async def aget(self, key: str) -> Any | None:
        return self.get(key)

    async def aset(self, key: str, value: object, ttl: float = 60.0) -> None:
        self.set(key, value, ttl)

    async def aget_respuesta(self, key: str) -> _RespuestaCacheada | None:
        return self.get_respuesta(key)

    async def aset_respuesta(
        self, key: str, entrada: _RespuestaCacheada, ttl: float, indices: tuple[str, ...]
    ) -> None:
        self.set(key, entrada, ttl, indices)


# Claves por viaje a Redis al barrer (``SCAN ... COUNT``) y al borrar en tanda.
_TANDA_SCAN = 1000

#: Clave del sobre JSON para valores ``bytes`` en Redis (p. ej. PDFs binarios).
#: ``json.dumps(..., default=str)`` convertía ``bytes`` en ``"b'...'"``, perdiendo
#: tipo y contenido al leerlo con ``get``/``aget``.
_CLAVE_SOBRE_BYTES = "__tf_b64_bytes__"

#: Tope de invalidaciones diferidas mientras el circuito está abierto; superado,
#: se escala a un borrado completo del namespace al recuperarse Redis para
#: acotar la memoria sin perder invalidaciones.
_MAX_INVALIDACIONES_PENDIENTES = 1024


class _RedisBackend:
    """Cache Redis con serialización JSON. Falla en silencio a Memory.

    **Cortacircuitos.** Toda llamada al cliente lleva ``socket_timeout``
    (``DEFAULT_SOCKET_TIMEOUT_S``), y el primer fallo —timeout, conexión
    rechazada, lo que sea— abre el circuito durante ``DEFAULT_BREAKER_S``:
    en ese plazo ni se intenta Redis y las operaciones van a un
    :class:`_MemoryBackend` de respaldo, el mismo fallback a memoria que ya se
    aplicaba al arrancar. Sin esto, con Redis colgado cada operación pagaba su
    timeout, y con el cliente sin timeout la esperaba entera. Pasado el plazo,
    la siguiente operación vuelve a probar Redis; si responde, aplica las
    invalidaciones acumuladas durante la caída y vacía el respaldo, porque sus
    entradas son de la caída y ninguna invalidación las alcanzaría después.

    Un error al **decodificar** un valor no abre el circuito: es un dato raro,
    no un Redis caído, y se trata como fallo de caché.

    Las carreras entre hilos sobre los atributos del cortacircuitos solo pueden
    costar una prueba de más contra Redis o una entrada de respaldo perdida: es
    una caché.
    """

    def __init__(self, url: str, namespace: str, *, password: str | None = None) -> None:
        self._ns = f"{namespace}:"
        #: Instante (``time.monotonic``) hasta el que se salta Redis.
        self._saltar_hasta = 0.0
        self._respaldo = _MemoryBackend()
        #: ``True`` si el respaldo recibió escrituras durante la caída.
        self._respaldo_usado = False
        self._clear_pendiente = False
        self._purga_en_curso = False
        self._indices_pendientes: set[str] = set()
        self._pendientes_lock = threading.Lock()
        self._recuperacion_lock = threading.Lock()
        self._estado_lock = threading.Lock()
        self._r = get_shared_redis_client(url, password=password)
        try:
            self._r.ping()
        except Exception as exc:
            self._registrar_fallo("ping", exc)

    def _k(self, key: str) -> str:
        return f"{self._ns}{key}"

    def _k_idx(self, indice: str) -> str:
        return f"{self._ns}{_PREFIJO_INDICE}{indice}"

    # -- cortacircuitos -----------------------------------------------------

    def _redis_activo(self) -> bool:
        return time.monotonic() >= self._saltar_hasta

    def _encolar_indices(self, indices: Collection[str]) -> None:
        with self._pendientes_lock:
            if self._clear_pendiente:
                return
            self._indices_pendientes.update(indices)
            if len(self._indices_pendientes) > _MAX_INVALIDACIONES_PENDIENTES:
                self._clear_pendiente = True
                self._indices_pendientes.clear()

    def _limpiar_namespace_en_redis(self) -> None:
        cursor = 0
        while True:
            cursor, keys = self._r.scan(cursor=cursor, match=f"{self._ns}*", count=_TANDA_SCAN)
            if keys:
                self._r.delete(*keys)
            if cursor == 0:
                break

    def _limpiar_indice_en_redis(self, indice: str) -> int:
        """Elimina en ``O(K)`` las claves del conjunto ``__idx__:<indice>`` sin ``SCAN``."""
        idx_key = self._k_idx(indice)
        miembros = list(self._r.smembers(idx_key))
        borradas = 0
        for inicio in range(0, len(miembros), _TANDA_SCAN):
            tanda = [self._k(str(k)) for k in miembros[inicio : inicio + _TANDA_SCAN]]
            borradas += self._r.delete(*tanda)
        if miembros:
            self._r.delete(idx_key)
        return borradas

    def _purgar_pendientes(self) -> bool:
        """Aplica en Redis las invalidaciones acumuladas con el circuito abierto.

        Mantiene ``_recuperacion_lock`` durante toda la purga para impedir que
        otro hilo lea datos obsoletos mientras el primero todavía borra en Redis.
        """
        if not (self._purga_en_curso or self._clear_pendiente or self._indices_pendientes):
            return True
        with self._recuperacion_lock:
            if not self._redis_activo():
                return False
            with self._pendientes_lock:
                hacer_clear = self._clear_pendiente
                indices = list(self._indices_pendientes)
                if not hacer_clear and not indices:
                    return True
                # Activar la bandera ANTES de vaciar el conjunto para cerrar la
                # ventana frente a la lectura sin lock del principio.
                self._purga_en_curso = True
                self._clear_pendiente = False
                self._indices_pendientes.clear()
            try:
                if hacer_clear:
                    self._limpiar_namespace_en_redis()
                for indice in indices:
                    self._limpiar_indice_en_redis(indice)
            except Exception as exc:
                if hacer_clear:
                    self._clear_pendiente = True
                self._encolar_indices(indices)
                self._registrar_fallo("purge_pendientes", exc)
                return False
            finally:
                self._purga_en_curso = False
            return True

    def _preparar_redis(self) -> bool:
        return self._redis_activo() and self._purgar_pendientes()

    def _registrar_fallo(self, operacion: str, exc: BaseException) -> None:
        with self._estado_lock:
            self._saltar_hasta = time.monotonic() + DEFAULT_BREAKER_S
        log.warning(
            "shared_cache_redis_breaker_abierto",
            namespace=self._ns.rstrip(":"),
            operacion=operacion,
            error=str(exc),
            segundos=DEFAULT_BREAKER_S,
        )

    def _registrar_exito(self) -> None:
        with self._estado_lock:
            limpiar_respaldo = self._respaldo_usado
            recuperado = limpiar_respaldo or self._saltar_hasta > 0.0
            self._respaldo_usado = False
            self._saltar_hasta = 0.0
        if limpiar_respaldo:
            self._respaldo.clear()
        if recuperado:
            log.info("shared_cache_redis_recuperado", namespace=self._ns.rstrip(":"))

    def _guardar_en_respaldo(
        self, key: str, valor: object, ttl: float, indices: tuple[str, ...] = ()
    ) -> None:
        with self._estado_lock:
            self._respaldo_usado = True
        self._respaldo.set(key, valor, ttl, indices)

    # -- operaciones --------------------------------------------------------

    def get(self, key: str) -> Any | None:
        if not self._preparar_redis():
            return self._respaldo.get(key)
        try:
            raw = self._r.get(self._k(key))
        except Exception as exc:
            self._registrar_fallo("get", exc)
            return self._respaldo.get(key)
        self._registrar_exito()
        if raw is None:
            return None
        try:
            decoded = json.loads(raw)
        except (TypeError, ValueError) as exc:
            log.debug("shared_cache_redis_get_error", key=key, error=str(exc))
            return None
        if isinstance(decoded, dict) and len(decoded) == 1:
            raw_b64 = decoded.get(_CLAVE_SOBRE_BYTES)
            if isinstance(raw_b64, str):
                try:
                    return base64.b64decode(raw_b64, validate=True)
                except (TypeError, ValueError) as exc:
                    log.debug("shared_cache_redis_get_error", key=key, error=str(exc))
                    return None
        return decoded

    def set(self, key: str, value: object, ttl: float = 60.0) -> None:
        if not self._preparar_redis():
            self._guardar_en_respaldo(key, value, ttl)
            return
        payload: object = (
            {_CLAVE_SOBRE_BYTES: base64.b64encode(value).decode("ascii")}
            if isinstance(value, bytes)
            else value
        )
        try:
            serialized = json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError) as exc:
            log.debug("shared_cache_redis_set_error", key=key, error=str(exc))
            return
        try:
            if ttl > 0:
                self._r.setex(self._k(key), _segundos_redis(ttl), serialized)
            else:
                self._r.set(self._k(key), serialized)
        except Exception as exc:
            self._registrar_fallo("set", exc)
            self._guardar_en_respaldo(key, value, ttl)
            return
        self._registrar_exito()

    def get_respuesta(self, key: str) -> _RespuestaCacheada | None:
        """La respuesta de ``cache_response`` guardada en ``key``, o ``None``."""
        if not self._preparar_redis():
            return _como_respuesta(self._respaldo.get(key))
        try:
            raw = self._r.get(self._k(key))
        except Exception as exc:
            self._registrar_fallo("get_respuesta", exc)
            return _como_respuesta(self._respaldo.get(key))
        self._registrar_exito()
        return _decodificar_respuesta(raw)

    def set_respuesta(
        self, key: str, entrada: _RespuestaCacheada, ttl: float, indices: tuple[str, ...]
    ) -> None:
        if not self._preparar_redis():
            self._guardar_en_respaldo(key, entrada, ttl, indices)
            return
        ttl_s = _segundos_redis(ttl)
        try:
            pipe = self._r.pipeline()
            pipe.setex(self._k(key), ttl_s, _codificar_respuesta(entrada))
            for idx in indices:
                pipe.sadd(self._k_idx(idx), key)
                pipe.expire(self._k_idx(idx), ttl_s)
            pipe.execute()
        except Exception as exc:
            self._registrar_fallo("set_respuesta", exc)
            self._guardar_en_respaldo(key, entrada, ttl, indices)
            return
        self._registrar_exito()

    def invalidar_por_indice(self, indice: str) -> int:
        """Elimina en ``O(K)`` las claves de ``indice`` en respaldo y en Redis."""
        # El respaldo se limpia siempre: puede guardar la entrada de una caída.
        borradas_mem = self._respaldo.invalidar_por_indice(indice)
        if not self._preparar_redis():
            self._encolar_indices((indice,))
            return borradas_mem
        try:
            borradas = self._limpiar_indice_en_redis(indice)
        except Exception as exc:
            self._encolar_indices((indice,))
            self._registrar_fallo("invalidar_por_indice", exc)
            return borradas_mem
        self._registrar_exito()
        return borradas

    # -- variantes para ``async def``: la E/S va a un hilo -------------------

    async def aget(self, key: str) -> Any | None:
        return await anyio.to_thread.run_sync(self.get, key)

    async def aset(self, key: str, value: object, ttl: float = 60.0) -> None:
        await anyio.to_thread.run_sync(self.set, key, value, ttl)

    async def aget_respuesta(self, key: str) -> _RespuestaCacheada | None:
        return await anyio.to_thread.run_sync(self.get_respuesta, key)

    async def aset_respuesta(
        self, key: str, entrada: _RespuestaCacheada, ttl: float, indices: tuple[str, ...]
    ) -> None:
        await anyio.to_thread.run_sync(self.set_respuesta, key, entrada, ttl, indices)


# ---------------------------------------------------------------------------
# Singleton factory por namespace
# ---------------------------------------------------------------------------

_instances: dict[str, _MemoryBackend | _RedisBackend] = {}
_instances_lock = threading.Lock()


def get_cache(namespace: str = "default") -> _MemoryBackend | _RedisBackend:
    """Devuelve el backend de cache para ``namespace``.

    Singleton por namespace: primera llamada crea la instancia (Redis si
    ``REDIS_URL`` está configurado, Memory como fallback).

    Args:
        namespace: Identificador lógico del cache (ej. "api", "analytics").
                   Prefija todas las keys en Redis para evitar colisiones.
    """
    if namespace in _instances:
        return _instances[namespace]

    with _instances_lock:
        # Double-checked locking
        if namespace in _instances:
            return _instances[namespace]

        backend: _MemoryBackend | _RedisBackend = _try_redis(namespace)
        _instances[namespace] = backend
        return backend


async def aget_cache(namespace: str = "default") -> _MemoryBackend | _RedisBackend:
    """:func:`get_cache` para ``async def``.

    Una vez creado el backend es una lectura de ``dict``. La **primera** vez lo
    construye, y con Redis eso incluye un ``PING`` con timeout de conexión: ese
    único caso va a un hilo para no parar el loop mientras se conecta.
    """
    existente = _instances.get(namespace)
    if existente is not None:
        return existente
    return await anyio.to_thread.run_sync(get_cache, namespace)


def es_compartida(backend: _MemoryBackend | _RedisBackend) -> bool:
    """True si lo que se escriba en ``backend`` lo verá otro proceso.

    Lo necesita quien escribe en la caché **para otro**: un job que calienta
    entradas que servirá la API. Con el backend de memoria esas escrituras
    mueren con el proceso del job, y hacerlas es gasto sin efecto.
    """
    return isinstance(backend, _RedisBackend) and backend._redis_activo()


def _try_redis(namespace: str) -> _MemoryBackend | _RedisBackend:
    """Intenta conectar con Redis; devuelve :class:`_RedisBackend` si ``REDIS_URL`` está configurado.

    Si el ``PING`` inicial falla, :class:`_RedisBackend` arranca con el
    cortacircuitos ya abierto (sirve del respaldo en memoria durante el
    cooldown y reintenta Redis después). Si ``REDIS_URL`` está vacío o el
    cliente no puede construirse, devuelve :class:`_MemoryBackend`.
    """
    try:
        from config import settings

        if not settings.REDIS_URL:
            return _MemoryBackend()

        backend = _RedisBackend(
            settings.REDIS_URL, namespace=namespace, password=contrasena_redis(settings)
        )
        if backend._redis_activo():
            log.info("shared_cache_redis_connected", namespace=namespace)
        else:
            log.error(
                "shared_cache_redis_unavailable",
                namespace=namespace,
                env=os.getenv("ENV", ""),
                fallback="memory_breaker",
            )
        return backend
    except Exception as exc:
        log.error(
            "shared_cache_redis_unavailable",
            error=str(exc),
            env=os.getenv("ENV", ""),
            fallback="memory",
        )
        return _MemoryBackend()


def reset_cache(namespace: str | None = None) -> None:
    """Elimina instancias del singleton (útil en tests o tras cambio de config).

    Args:
        namespace: Si se da, elimina solo ese namespace. Si None, elimina todos.
    """
    with _instances_lock:
        if namespace is None:
            _instances.clear()
        else:
            _instances.pop(namespace, None)
    if namespace is None:
        reset_shared_redis_clients()


# ---------------------------------------------------------------------------
# Protección anti-estampida (lock por clave) e invalidación dirigida O(K)
# ---------------------------------------------------------------------------

_CACHE_LOCKS_MAX_SIZE = 1024  # LRU global — ver docstring de _get_cache_lock
_cache_locks: OrderedDict[str, asyncio.Lock] = OrderedDict()
_cache_locks_mutex = threading.Lock()


def _get_cache_lock(key: str) -> asyncio.Lock:
    """Obtiene (o crea) un ``asyncio.Lock`` por *key* de forma thread-safe."""
    with _cache_locks_mutex:
        lock = _cache_locks.get(key)
        if lock is not None:
            _cache_locks.move_to_end(key)
            return lock
        if len(_cache_locks) >= _CACHE_LOCKS_MAX_SIZE:
            _cache_locks.popitem(last=False)
        lock = asyncio.Lock()
        _cache_locks[key] = lock
        return lock


@asynccontextmanager
async def single_flight(key: str) -> AsyncIterator[None]:
    """Serializa el recálculo de ``key`` entre corrutinas concurrentes."""
    async with _get_cache_lock(key):
        yield


def indice_funcion(func_name: str) -> str:
    """Etiqueta de índice secundario para todas las entradas de ``func_name``."""
    return f"f:{func_name}"


def indice_usuario(func_name: str, user_id: int | str) -> str:
    """Etiqueta de índice secundario para las entradas de ``user_id`` en ``func_name``."""
    return f"u:{func_name}:{user_id}"


def indice_organizacion(func_name: str, organization_id: int | str) -> str:
    """Etiqueta de índice secundario para las entradas de ``organization_id`` en ``func_name``."""
    return f"o:{func_name}:{organization_id}"


_invalidaciones = 0


def invalidaciones() -> int:
    """Cuántas ha habido en este proceso: dice si hubo alguna durante un cálculo."""
    return _invalidaciones


def _invalidar(namespace: str, indice: str) -> int:
    global _invalidaciones
    _invalidaciones += 1
    borradas = get_cache(namespace).invalidar_por_indice(indice)
    if borradas:
        log.debug("cache_invalidated", indice=indice, borradas=borradas)
    return borradas


def invalidate_function(namespace: str, func_name: str) -> int:
    """Borra en ``O(K)`` las entradas cacheadas de ``func_name`` en ``namespace``."""
    return _invalidar(namespace, indice_funcion(func_name))


def invalidate_user_scoped(namespace: str, func_name: str, user_id: int) -> int:
    """Borra en ``O(K)`` las entradas cacheadas de ``func_name`` para ``user_id``."""
    return _invalidar(namespace, indice_usuario(func_name, user_id))


def invalidate_organization_scoped(namespace: str, func_name: str, organization_id: int) -> int:
    """Borra en ``O(K)`` las entradas de ``func_name`` para ``organization_id``."""
    return _invalidar(namespace, indice_organizacion(func_name, organization_id))


async def ainvalidate_user_scoped(namespace: str, func_name: str, user_id: int) -> int:
    """:func:`invalidate_user_scoped` para ``async def``: la E/S va a un hilo."""
    return await anyio.to_thread.run_sync(invalidate_user_scoped, namespace, func_name, user_id)


async def ainvalidate_organization_scoped(
    namespace: str, func_name: str, organization_id: int
) -> int:
    """:func:`invalidate_organization_scoped` para ``async def`` (ver arriba)."""
    return await anyio.to_thread.run_sync(
        invalidate_organization_scoped, namespace, func_name, organization_id
    )
