"""Cache unificado con backends Memory (LRU+TTL) y Redis.

Reemplaza las implementaciones históricas de caché con una única implementación
thread-safe y correctamente testeada.

Uso::

    from shared.cache import get_cache

    cache = get_cache("api")          # namespace "api", backend auto-detectado
    cache.set("key", value, ttl=60)
    value = cache.get("key")
    cache.delete("key")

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
                               y con su ``ETag``                     ``hasta_ingesta`` lleva la señal de
                                                                     ingesta en la clave y un TTL de 1 h.
                                                                     Las invalidaciones puntuales por acción
                                                                     del usuario (no por ingesta) usan
                                                                     :func:`invalidate_user_scoped` y
                                                                     :func:`invalidate_organization_scoped`.
``services/_data_cache``       Agregados de solo lectura de la       La **señal de ingesta**: el scraper
(``SignalAwareCache``)         capa de servicios (señales de          escribe la marca al terminar y la
                               scoring)                              siguiente lectura recarga. La marca se
                                                                     repite al acabar los precálculos.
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
``api/model_cache``            El clasificador ML cargado en         La **activación de versión**
                               memoria                               (``POST /models/{n}/activate/{v}``),
                                                                     explícitamente. No la ingesta.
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
proceso con TTL de 15 minutos. Se retiró con los endpoints que lo usaban (ver
``docs/rfc/2026-09-03-rfc-retirada-exports-asincronos.md``).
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
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, cast

import anyio.to_thread

from observability.logging import get_logger
from shared.redis_client import (
    DEFAULT_BREAKER_S,
    DEFAULT_CONNECT_TIMEOUT_S,
    DEFAULT_SOCKET_TIMEOUT_S,
    contrasena_redis,
    get_shared_redis_client,
    reset_shared_redis_clients,
)

log = get_logger(__name__)

_MEMORY_MAX_SIZE = 256  # entradas máximas por namespace en modo memory

#: Tiempo máximo de una operación contra Redis (segundos).
_REDIS_SOCKET_TIMEOUT_S = DEFAULT_SOCKET_TIMEOUT_S
#: Tiempo máximo para abrir una conexión nueva con Redis (segundos).
_REDIS_CONNECT_TIMEOUT_S = DEFAULT_CONNECT_TIMEOUT_S
#: Tras un fallo, cuánto tiempo se salta Redis y se sirve del respaldo en
#: memoria (segundos).
_REDIS_BREAKER_S = DEFAULT_BREAKER_S

#: Lock de módulo para inicializar perezosamente locks/respaldos de instancias
#: construidas con ``__new__`` (tests).
_BACKEND_INIT_LOCK = threading.Lock()
#: Prefijo interno en Redis para conjuntos de índices secundarios ``O(K)``.
_PREFIJO_INDICE = "__idx__:"

#: Namespace de las respuestas de la API REST. Era el ``_NAMESPACE`` privado de
#: ``api/cache.py``; se conserva con el mismo valor para no invalidar de golpe
#: las entradas vivas en Redis al retirar aquella fachada.
API_NAMESPACE = "api"


def cache_key(*parts: object) -> str:
    """Clave determinista a partir de varios componentes.

    Formato conservado tal cual venía de ``api/cache.py``
    (``licsap:`` + los 16 primeros hex de un MD5): cambiarlo habría dejado
    huérfanas las entradas ya escritas en Redis, que es exactamente el efecto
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
    """

    cuerpo: bytes
    etag: str


#: Prefijo de una respuesta cacheada en Redis. Las entradas anteriores a este
#: formato (un ``dict`` en JSON) no lo llevan y se tratan como fallo: se
#: recalculan y se sobrescriben, sin mezclar formatos. Mientras convivan dos
#: versiones en un despliegue, cada una ignora lo que escribe la otra.
_MARCA_RESPUESTA = "tf-respuesta-v1\n"


def _codificar_respuesta(entrada: _RespuestaCacheada) -> str:
    """``marca + etag + "\\n" + cuerpo``: se parte sin parsear JSON."""
    return f"{_MARCA_RESPUESTA}{entrada.etag}\n{entrada.cuerpo.decode('utf-8')}"


def _decodificar_respuesta(crudo: object) -> _RespuestaCacheada | None:
    """Inversa de :func:`_codificar_respuesta`; ``None`` si no tiene ese formato."""
    if isinstance(crudo, bytes):
        crudo = crudo.decode("utf-8", errors="replace")
    if not isinstance(crudo, str) or not crudo.startswith(_MARCA_RESPUESTA):
        return None
    etag, separador, cuerpo = crudo[len(_MARCA_RESPUESTA) :].partition("\n")
    if not separador or not etag:
        return None
    return _RespuestaCacheada(cuerpo=cuerpo.encode("utf-8"), etag=etag)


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

    def _desregistrar_clave(self, key: str) -> None:
        anteriores = self._key_indices.pop(key, None)
        if not anteriores:
            return
        for idx in anteriores:
            grupo = self._indices.get(idx)
            if grupo is not None:
                grupo.discard(key)
                if not grupo:
                    del self._indices[idx]

    def _registrar_indices(self, key: str, indices: tuple[str, ...]) -> None:
        self._desregistrar_clave(key)
        if not indices:
            return
        self._key_indices[key] = indices
        for idx in indices:
            self._indices.setdefault(idx, set()).add(key)

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at != -1 and time.monotonic() > expires_at:
                self._store.pop(key, None)
                self._desregistrar_clave(key)
                return None
            # LRU: mover al final (most recently used)
            self._store.move_to_end(key)
            return value

    def set(
        self,
        key: str,
        value: object,
        ttl: float = 60.0,
        *,
        indices: tuple[str, ...] = (),
    ) -> None:
        with self._lock:
            expires_at = -1 if ttl <= 0 else time.monotonic() + ttl
            if key in self._store:
                self._store[key] = (value, expires_at)
                self._store.move_to_end(key)
                self._registrar_indices(key, indices)
                return
            # Evicción: primero los expirados
            if len(self._store) >= self._max_size:
                now = time.monotonic()
                expired = [k for k, (_, exp) in self._store.items() if exp != -1 and exp < now]
                for k in expired:
                    self._store.pop(k, None)
                    self._desregistrar_clave(k)
            # Luego LRU si aún hace falta
            while len(self._store) >= self._max_size:
                evicted, _ = self._store.popitem(last=False)
                self._desregistrar_clave(evicted)
            self._store[key] = (value, expires_at)
            self._registrar_indices(key, indices)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)
            self._desregistrar_clave(key)

    def delete_many(self, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                self._store.pop(key, None)
                self._desregistrar_clave(key)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._indices.clear()
            self._key_indices.clear()

    def invalidar_por_indice(
        self,
        indice: str,
        *,
        fallback_patron: str | None = None,
        fallback_marca: str | None = None,
    ) -> int:
        """Elimina en ``O(K)`` las claves registradas bajo ``indice``."""
        with self._lock:
            now = time.monotonic()
            claves_idx = self._indices.pop(indice, None)
            a_borrar: set[str] = set(claves_idx) if claves_idx else set()
            if fallback_patron is not None:
                prefijo = fallback_patron[:-1] if fallback_patron.endswith("*") else fallback_patron
                for k in list(self._store):
                    if k in a_borrar or k in self._key_indices:
                        continue
                    coincide_patron = (
                        k.startswith(prefijo) if fallback_patron.endswith("*") else k == prefijo
                    )
                    if coincide_patron and (fallback_marca is None or fallback_marca in k):
                        a_borrar.add(k)
            borradas = 0
            for k in a_borrar:
                entry = self._store.pop(k, None)
                self._desregistrar_clave(k)
                if entry is not None and (entry[1] == -1 or entry[1] > now):
                    borradas += 1
            return borradas

    def keys(self, pattern: str = "*") -> list[str]:
        with self._lock:
            now = time.monotonic()
            all_keys = [k for k, (_, exp) in self._store.items() if exp == -1 or exp > now]
        if pattern == "*":
            return all_keys
        # Simple glob: solo soportamos "prefix*"
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            return [k for k in all_keys if k.startswith(prefix)]
        return [k for k in all_keys if k == pattern]

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

    # -- respuestas de ``cache_response`` -----------------------------------

    def get_respuesta(self, key: str) -> _RespuestaCacheada | None:
        return _como_respuesta(self.get(key))

    def set_respuesta(
        self,
        key: str,
        entrada: _RespuestaCacheada,
        ttl: float = 60.0,
        *,
        indices: tuple[str, ...] = (),
    ) -> None:
        self.set(key, entrada, ttl, indices=indices)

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
        self,
        key: str,
        entrada: _RespuestaCacheada,
        ttl: float = 60.0,
        *,
        indices: tuple[str, ...] = (),
    ) -> None:
        self.set_respuesta(key, entrada, ttl, indices=indices)


# Claves por viaje a Redis al barrer (``SCAN ... COUNT``) y al borrar en tanda.
# Con 100, invalidar la caché de un usuario recorría el keyspace entero —cuota
# de rate limit incluida— de cien en cien, y luego borraba clave a clave.
_TANDA_SCAN = 1000

#: Clave del sobre JSON para valores ``bytes`` en Redis (p. ej. PDFs binarios).
#: ``json.dumps(..., default=str)`` convertía ``bytes`` en ``"b'...'"``, perdiendo
#: tipo y contenido al leerlo con ``get``/``aget``.
_CLAVE_SOBRE_BYTES = "__tf_b64_bytes__"

#: Tope de invalidaciones diferidas (claves + patrones) mientras el circuito
#: está abierto; superado, se escala a un borrado completo del namespace al
#: recuperarse Redis para acotar la memoria sin perder invalidaciones.
_MAX_INVALIDACIONES_PENDIENTES = 1024


class _RedisBackend:
    """Cache Redis con serialización JSON. Falla en silencio a Memory.

    **Cortacircuitos.** Toda llamada al cliente lleva ``socket_timeout``
    (:data:`_REDIS_SOCKET_TIMEOUT_S`), y el primer fallo —timeout, conexión
    rechazada, lo que sea— abre el circuito durante :data:`_REDIS_BREAKER_S`:
    en ese plazo ni se intenta Redis y las operaciones van a un
    :class:`_MemoryBackend` de respaldo, el mismo fallback a memoria que ya se
    aplicaba al arrancar. Sin esto, con Redis colgado cada operación pagaba su
    timeout, y con el cliente sin timeout la esperaba entera. Pasado el plazo,
    la siguiente operación vuelve a probar Redis; si responde, aplica las
    invalidaciones acumuladas durante la caída y vacía el respaldo, porque sus
    entradas son de la caída y ninguna invalidación las alcanzaría después.

    Un error al **decodificar** un valor no abre el circuito: es un dato raro,
    no un Redis caído, y se trata como fallo de caché.

    Los atributos del cortacircuitos tienen valor de clase para que un backend
    construido sin ``__init__`` (``tests/test_shared_cache.py`` lo hace así para
    inyectar un cliente simulado) funcione igual. Las carreras entre hilos sobre
    ellos solo pueden costar una prueba de más contra Redis o una entrada de
    respaldo perdida: es una caché.
    """

    #: Instante (``time.monotonic``) hasta el que se salta Redis.
    _saltar_hasta: float = 0.0
    #: ``True`` si el respaldo recibió escrituras durante la caída.
    _respaldo_usado: bool = False
    _respaldo: _MemoryBackend | None = None
    _clear_pendiente: bool = False
    _purga_en_curso: bool = False
    _pendientes_borrar: set[str] | None = None
    _pendientes_patrones: set[tuple[str, str]] | None = None
    _pendientes_indices: set[tuple[str, str | None, str | None]] | None = None
    _pendientes_lock: threading.Lock | None = None
    _recuperacion_lock: threading.Lock | None = None
    _estado_lock: threading.Lock | None = None

    def __init__(self, url: str, namespace: str = "", *, password: str | None = None) -> None:
        self._ns = f"{namespace}:" if namespace else ""
        self._respaldo = _MemoryBackend()
        self._clear_pendiente = False
        self._purga_en_curso = False
        self._pendientes_borrar = set()
        self._pendientes_patrones = set()
        self._pendientes_indices = set()
        self._pendientes_lock = threading.Lock()
        self._recuperacion_lock = threading.Lock()
        self._estado_lock = threading.Lock()
        self._r = get_shared_redis_client(
            url,
            password=password,
            decode_responses=True,
            socket_connect_timeout=_REDIS_CONNECT_TIMEOUT_S,
            socket_timeout=_REDIS_SOCKET_TIMEOUT_S,
        )
        try:
            self._r.ping()
        except Exception as exc:
            self._registrar_fallo("ping", exc)

    def _k(self, key: str) -> str:
        return f"{self._ns}{key}"

    def _k_idx(self, indice: str) -> str:
        return f"{self._ns}{_PREFIJO_INDICE}{indice}"

    # -- cortacircuitos -----------------------------------------------------

    def _memoria(self) -> _MemoryBackend:
        respaldo = self._respaldo
        if respaldo is None:
            with _BACKEND_INIT_LOCK:
                respaldo = self._respaldo
                if respaldo is None:
                    respaldo = self._respaldo = _MemoryBackend()
        return respaldo

    def _lock_pendientes(self) -> threading.Lock:
        lock = self._pendientes_lock
        if lock is None:
            with _BACKEND_INIT_LOCK:
                lock = self._pendientes_lock
                if lock is None:
                    lock = self._pendientes_lock = threading.Lock()
        return lock

    def _lock_recuperacion(self) -> threading.Lock:
        lock = self._recuperacion_lock
        if lock is None:
            with _BACKEND_INIT_LOCK:
                lock = self._recuperacion_lock
                if lock is None:
                    lock = self._recuperacion_lock = threading.Lock()
        return lock

    def _lock_estado(self) -> threading.Lock:
        lock = self._estado_lock
        if lock is None:
            with _BACKEND_INIT_LOCK:
                lock = self._estado_lock
                if lock is None:
                    lock = self._estado_lock = threading.Lock()
        return lock

    def _redis_activo(self) -> bool:
        return time.monotonic() >= self._saltar_hasta

    def _total_pendientes_sin_lock(self) -> int:
        return (
            (len(self._pendientes_borrar) if self._pendientes_borrar else 0)
            + (len(self._pendientes_patrones) if self._pendientes_patrones else 0)
            + (len(self._pendientes_indices) if self._pendientes_indices else 0)
        )

    def _escalar_a_clear_sin_lock(self) -> None:
        self._clear_pendiente = True
        if self._pendientes_borrar is not None:
            self._pendientes_borrar.clear()
        if self._pendientes_patrones is not None:
            self._pendientes_patrones.clear()
        if self._pendientes_indices is not None:
            self._pendientes_indices.clear()

    def _encolar_borrado(self, keys: Iterable[str]) -> None:
        with self._lock_pendientes():
            if self._clear_pendiente:
                return
            pendientes = self._pendientes_borrar
            if pendientes is None:
                pendientes = self._pendientes_borrar = set()
            for key in keys:
                pendientes.add(key)
                if self._total_pendientes_sin_lock() > _MAX_INVALIDACIONES_PENDIENTES:
                    self._escalar_a_clear_sin_lock()
                    return

    def _encolar_patron(self, pattern: str, marca: str) -> None:
        with self._lock_pendientes():
            if self._clear_pendiente:
                return
            patrones = self._pendientes_patrones
            if patrones is None:
                patrones = self._pendientes_patrones = set()
            patrones.add((pattern, marca))
            if self._total_pendientes_sin_lock() > _MAX_INVALIDACIONES_PENDIENTES:
                self._escalar_a_clear_sin_lock()

    def _encolar_indice(
        self,
        indice: str,
        fallback_patron: str | None = None,
        fallback_marca: str | None = None,
    ) -> None:
        with self._lock_pendientes():
            if self._clear_pendiente:
                return
            pendientes = self._pendientes_indices
            if pendientes is None:
                pendientes = self._pendientes_indices = set()
            pendientes.add((indice, fallback_patron, fallback_marca))
            if self._total_pendientes_sin_lock() > _MAX_INVALIDACIONES_PENDIENTES:
                self._escalar_a_clear_sin_lock()

    def _encolar_clear(self) -> None:
        with self._lock_pendientes():
            self._escalar_a_clear_sin_lock()

    def _limpiar_namespace_en_redis(self) -> None:
        pattern = f"{self._ns}*" if self._ns else "*"
        cursor = 0
        while True:
            cursor, keys = self._r.scan(cursor=cursor, match=pattern, count=_TANDA_SCAN)
            if keys:
                self._r.delete(*keys)
            if cursor == 0:
                break

    def _limpiar_patron_en_redis(self, pattern: str, marca: str | None) -> int:
        full_pattern = f"{self._ns}{pattern}"
        ns_len = len(self._ns)
        borradas = 0
        cursor = 0
        while True:
            cursor, keys = self._r.scan(cursor=cursor, match=full_pattern, count=_TANDA_SCAN)
            coincidentes = [k for k in keys if (marca is None or marca in k[ns_len:])]
            if coincidentes:
                self._r.delete(*coincidentes)
                borradas += len(coincidentes)
            if cursor == 0:
                break
        return borradas

    def _limpiar_indice_en_redis(
        self,
        indice: str,
        *,
        fallback_patron: str | None = None,
        fallback_marca: str | None = None,
    ) -> int:
        """Elimina en ``O(K)`` las claves del conjunto ``__idx__:<indice>`` sin ``SCAN``."""
        if not hasattr(self._r, "smembers"):
            if fallback_patron is not None:
                return self._limpiar_patron_en_redis(fallback_patron, fallback_marca)
            return 0
        idx_key = self._k_idx(indice)
        miembros = list(self._r.smembers(idx_key))
        borradas = 0
        for inicio in range(0, len(miembros), _TANDA_SCAN):
            tanda = [self._k(str(k)) for k in miembros[inicio : inicio + _TANDA_SCAN]]
            res = self._r.delete(*tanda)
            borradas += int(res) if isinstance(res, int) else len(tanda)
        if miembros:
            self._r.delete(idx_key)
        return borradas

    def _hay_pendientes(self) -> bool:
        return bool(
            self._purga_en_curso
            or self._clear_pendiente
            or self._pendientes_borrar
            or self._pendientes_patrones
            or self._pendientes_indices
        )

    def _purgar_pendientes(self) -> bool:
        """Aplica en Redis las invalidaciones acumuladas con el circuito abierto.

        Mantiene ``_lock_recuperacion`` durante toda la purga para impedir que
        otro hilo lea datos obsoletos mientras el primero todavía borra en Redis.
        """
        if not self._hay_pendientes():
            return True
        with self._lock_recuperacion():
            if not self._redis_activo():
                return False
            with self._lock_pendientes():
                hacer_clear = self._clear_pendiente
                claves = list(self._pendientes_borrar) if self._pendientes_borrar else []
                patrones = list(self._pendientes_patrones) if self._pendientes_patrones else []
                indices = list(self._pendientes_indices) if self._pendientes_indices else []
                if not hacer_clear and not claves and not patrones and not indices:
                    return True
                # Activar la bandera ANTES de vaciar los conjuntos para cerrar
                # la ventana frente a lectores sin lock en ``_hay_pendientes``.
                self._purga_en_curso = True
                self._clear_pendiente = False
                if self._pendientes_borrar is not None:
                    self._pendientes_borrar.clear()
                if self._pendientes_patrones is not None:
                    self._pendientes_patrones.clear()
                if self._pendientes_indices is not None:
                    self._pendientes_indices.clear()
                if hacer_clear:
                    claves = []
                    patrones = []
                    indices = []
            try:
                if hacer_clear:
                    self._limpiar_namespace_en_redis()
                else:
                    for inicio in range(0, len(claves), _TANDA_SCAN):
                        self._r.delete(*(self._k(k) for k in claves[inicio : inicio + _TANDA_SCAN]))
                    for patron, marca in patrones:
                        self._limpiar_patron_en_redis(patron, marca)
                    for idx, f_patron, f_marca in indices:
                        self._limpiar_indice_en_redis(
                            idx, fallback_patron=f_patron, fallback_marca=f_marca
                        )
            except Exception as exc:
                if hacer_clear:
                    self._encolar_clear()
                else:
                    if claves:
                        self._encolar_borrado(claves)
                    for patron, marca in patrones:
                        self._encolar_patron(patron, marca)
                    for idx, f_patron, f_marca in indices:
                        self._encolar_indice(idx, f_patron, f_marca)
                self._registrar_fallo("purge_pendientes", exc)
                return False
            finally:
                self._purga_en_curso = False
            return True

    def _preparar_redis(self) -> bool:
        return self._redis_activo() and self._purgar_pendientes()

    def _registrar_fallo(self, operacion: str, exc: BaseException) -> None:
        with self._lock_estado():
            self._saltar_hasta = time.monotonic() + _REDIS_BREAKER_S
        log.warning(
            "shared_cache_redis_breaker_abierto",
            namespace=self._ns.rstrip(":"),
            operacion=operacion,
            error=str(exc),
            segundos=_REDIS_BREAKER_S,
        )

    def _registrar_exito(self) -> None:
        with self._lock_estado():
            limpiar_respaldo = self._respaldo_usado
            recuperado = limpiar_respaldo or self._saltar_hasta > 0.0
            self._respaldo_usado = False
            self._saltar_hasta = 0.0
        if limpiar_respaldo:
            self._memoria().clear()
        if recuperado:
            log.info("shared_cache_redis_recuperado", namespace=self._ns.rstrip(":"))

    def _guardar_en_respaldo(
        self, key: str, valor: object, ttl: float, *, indices: tuple[str, ...] = ()
    ) -> None:
        with self._lock_estado():
            self._respaldo_usado = True
        self._memoria().set(key, valor, ttl, indices=indices)

    # -- operaciones --------------------------------------------------------

    def get(self, key: str) -> Any | None:
        if not self._preparar_redis():
            return self._memoria().get(key)
        try:
            raw = self._r.get(self._k(key))
        except Exception as exc:
            self._registrar_fallo("get", exc)
            return self._memoria().get(key)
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
            return _como_respuesta(self._memoria().get(key))
        try:
            raw = self._r.get(self._k(key))
        except Exception as exc:
            self._registrar_fallo("get_respuesta", exc)
            return _como_respuesta(self._memoria().get(key))
        self._registrar_exito()
        return _decodificar_respuesta(raw)

    def set_respuesta(
        self,
        key: str,
        entrada: _RespuestaCacheada,
        ttl: float = 60.0,
        *,
        indices: tuple[str, ...] = (),
    ) -> None:
        if not self._preparar_redis():
            self._guardar_en_respaldo(key, entrada, ttl, indices=indices)
            return
        raw = _codificar_respuesta(entrada)
        try:
            if indices and hasattr(self._r, "pipeline"):
                pipe = self._r.pipeline()
                if ttl > 0:
                    ttl_s = _segundos_redis(ttl)
                    pipe.setex(self._k(key), ttl_s, raw)
                else:
                    ttl_s = 0
                    pipe.set(self._k(key), raw)
                for idx in indices:
                    idx_key = self._k_idx(idx)
                    pipe.sadd(idx_key, key)
                    if ttl_s > 0:
                        pipe.expire(idx_key, ttl_s)
                pipe.execute()
            elif ttl > 0:
                self._r.setex(self._k(key), _segundos_redis(ttl), raw)
            else:
                self._r.set(self._k(key), raw)
        except Exception as exc:
            self._registrar_fallo("set_respuesta", exc)
            self._guardar_en_respaldo(key, entrada, ttl, indices=indices)
            return
        self._registrar_exito()

    def invalidar_por_indice(
        self,
        indice: str,
        *,
        fallback_patron: str | None = None,
        fallback_marca: str | None = None,
    ) -> int:
        """Elimina en ``O(K)`` las claves de ``indice`` en respaldo y en Redis."""
        borradas_mem = self._memoria().invalidar_por_indice(
            indice, fallback_patron=fallback_patron, fallback_marca=fallback_marca
        )
        if not self._preparar_redis():
            self._encolar_indice(indice, fallback_patron, fallback_marca)
            return borradas_mem
        try:
            borradas = self._limpiar_indice_en_redis(
                indice, fallback_patron=fallback_patron, fallback_marca=fallback_marca
            )
        except Exception as exc:
            self._encolar_indice(indice, fallback_patron, fallback_marca)
            self._registrar_fallo("invalidar_por_indice", exc)
            return borradas_mem
        self._registrar_exito()
        return borradas

    def delete(self, key: str) -> None:
        # El respaldo se limpia siempre: puede guardar la entrada de una caída.
        self._memoria().delete(key)
        if not self._preparar_redis():
            self._encolar_borrado((key,))
            return
        try:
            self._r.delete(self._k(key))
        except Exception as exc:
            self._encolar_borrado((key,))
            self._registrar_fallo("delete", exc)
            return
        self._registrar_exito()

    def delete_many(self, keys: list[str]) -> None:
        """Borra varias claves con un ``DEL`` por tanda, no uno por clave."""
        self._memoria().delete_many(keys)
        if not keys:
            return
        if not self._preparar_redis():
            self._encolar_borrado(keys)
            return
        try:
            for inicio in range(0, len(keys), _TANDA_SCAN):
                self._r.delete(*(self._k(k) for k in keys[inicio : inicio + _TANDA_SCAN]))
        except Exception as exc:
            self._encolar_borrado(keys)
            self._registrar_fallo("delete", exc)
            return
        self._registrar_exito()

    def clear(self) -> None:
        """Elimina solo las keys con el namespace actual (no flushdb)."""
        self._memoria().clear()
        if not self._redis_activo():
            self._encolar_clear()
            return
        with self._lock_pendientes():
            self._clear_pendiente = False
            if self._pendientes_borrar is not None:
                self._pendientes_borrar.clear()
            if self._pendientes_patrones is not None:
                self._pendientes_patrones.clear()
            if self._pendientes_indices is not None:
                self._pendientes_indices.clear()
        try:
            self._limpiar_namespace_en_redis()
        except Exception as exc:
            self._encolar_clear()
            self._registrar_fallo("clear", exc)
            return
        self._registrar_exito()

    def keys(self, pattern: str = "*") -> list[str]:
        if not self._preparar_redis():
            return self._memoria().keys(pattern)
        try:
            full_pattern = f"{self._ns}{pattern}"
            result: list[str] = []
            cursor = 0
            ns_len = len(self._ns)
            while True:
                cursor, keys = self._r.scan(cursor=cursor, match=full_pattern, count=_TANDA_SCAN)
                claves = cast(list[str], keys)  # cliente con decode_responses=True
                result.extend(
                    sufijo for k in claves if not (sufijo := k[ns_len:]).startswith(_PREFIJO_INDICE)
                )
                if cursor == 0:
                    break
        except Exception as exc:
            self._registrar_fallo("keys", exc)
            return self._memoria().keys(pattern)
        self._registrar_exito()
        return result

    # -- variantes para ``async def``: la E/S va a un hilo -------------------

    async def aget(self, key: str) -> Any | None:
        return await anyio.to_thread.run_sync(self.get, key)

    async def aset(self, key: str, value: object, ttl: float = 60.0) -> None:
        await anyio.to_thread.run_sync(self.set, key, value, ttl)

    async def aget_respuesta(self, key: str) -> _RespuestaCacheada | None:
        return await anyio.to_thread.run_sync(self.get_respuesta, key)

    async def aset_respuesta(
        self,
        key: str,
        entrada: _RespuestaCacheada,
        ttl: float = 60.0,
        *,
        indices: tuple[str, ...] = (),
    ) -> None:
        await anyio.to_thread.run_sync(
            lambda: self.set_respuesta(key, entrada, ttl, indices=indices)
        )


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
    cooldown y reintenta Redis después). Si ``REDIS_URL`` está vacío, falta el
    paquete ``redis`` o el cliente no puede construirse, devuelve
    :class:`_MemoryBackend`.
    """
    try:
        from config import settings

        if not settings.REDIS_URL:
            return _MemoryBackend()

        backend = _RedisBackend(
            settings.REDIS_URL, namespace=namespace, password=_contrasena_redis(settings)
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
    except ImportError as exc:
        log.warning(
            "shared_cache_redis_module_missing",
            error=str(exc),
            fallback="memory",
        )
        return _MemoryBackend()
    except Exception as exc:
        log.error(
            "shared_cache_redis_unavailable",
            error=str(exc),
            env=os.getenv("ENV", ""),
            fallback="memory",
        )
        return _MemoryBackend()


def _contrasena_redis(settings_obj: object) -> str | None:
    """``REDIS_PASSWORD`` en claro, o ``None`` si no hay (``SecretStr`` o ``str``)."""
    return contrasena_redis(settings_obj)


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


def _json_canonico_marca(valor: object) -> str:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _marca_de_identidad(campo: str, valor: object) -> str:
    """Fragmento exacto con el que ``campo`` aparece en una clave JSON de caché."""
    return f"{_json_canonico_marca(campo)}:{_json_canonico_marca(str(valor))}"


def indice_funcion(func_name: str) -> str:
    """Etiqueta de índice secundario para todas las entradas de ``func_name``."""
    return f"f:{func_name}"


def indice_usuario(func_name: str, user_id: int | str) -> str:
    """Etiqueta de índice secundario para las entradas de ``user_id`` en ``func_name``."""
    return f"u:{func_name}:{user_id}"


def indice_organizacion(func_name: str, organization_id: int | str) -> str:
    """Etiqueta de índice secundario para las entradas de ``organization_id`` en ``func_name``."""
    return f"o:{func_name}:{organization_id}"


def invalidate_function(namespace: str, func_name: str) -> int:
    """Borra en ``O(K)`` las entradas cacheadas de ``func_name`` en ``namespace``."""
    cache = get_cache(namespace)
    borradas = cache.invalidar_por_indice(
        indice_funcion(func_name),
        fallback_patron=f"{func_name}|*",
        fallback_marca=None,
    )
    if borradas:
        log.debug("cache_invalidated_function", func=func_name, borradas=borradas)
    return borradas


def invalidate_user_scoped(namespace: str, func_name: str, user_id: int) -> int:
    """Borra en ``O(K)`` las entradas cacheadas de ``func_name`` para ``user_id``."""
    cache = get_cache(namespace)
    borradas = cache.invalidar_por_indice(
        indice_usuario(func_name, user_id),
        fallback_patron=f"{func_name}|*",
        fallback_marca=_marca_de_identidad("principal", user_id),
    )
    if borradas:
        log.debug("cache_invalidated_user_scoped", func=func_name, borradas=borradas)
    return borradas


def invalidate_organization_scoped(namespace: str, func_name: str, organization_id: int) -> int:
    """Borra en ``O(K)`` las entradas de ``func_name`` para ``organization_id``."""
    cache = get_cache(namespace)
    borradas = cache.invalidar_por_indice(
        indice_organizacion(func_name, organization_id),
        fallback_patron=f"{func_name}|*",
        fallback_marca=_marca_de_identidad("organization", organization_id),
    )
    if borradas:
        log.debug(
            "cache_invalidated_organization_scoped",
            func=func_name,
            organization_id=organization_id,
            borradas=borradas,
        )
    return borradas


async def ainvalidate_function(namespace: str, func_name: str) -> int:
    """:func:`invalidate_function` para ``async def``: la E/S va a un hilo."""
    return await anyio.to_thread.run_sync(invalidate_function, namespace, func_name)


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
