"""Decorador HTTP ``cache_response`` para endpoints FastAPI.

Vive en ``api/`` (y no en ``shared/cache.py``) para mantener ``shared/`` libre
de acoplamiento a FastAPI/Starlette: los backends KV, el lock anti-estampida y
las invalidaciones viven en ``shared/cache.py``, mientras que la serialización
de ``response_model``, la firma de inyección de Starlette ``Response`` y la
construcción de claves por petición HTTP pertenecen a la capa API.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import inspect
import json
import threading
import time
import typing
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from contextvars import ContextVar
from dataclasses import replace
from typing import ParamSpec, cast

import anyio.to_thread
from pydantic import BaseModel, TypeAdapter, ValidationError
from starlette.responses import Response

from config.settings_entorno import commit_desplegado
from db.cache_signal import get_signal_timestamp
from observability.logging import get_logger
from shared.cache import (
    _get_cache_lock,
    _RespuestaCacheada,
    aget_cache,
    indice_funcion,
    indice_organizacion,
    indice_usuario,
    invalidaciones,
)
from shared.dates import hoy_peninsular
from shared.etag import etag_debil
from shared.identity import sujeto_del_principal

log = get_logger(__name__)

P = ParamSpec("P")

#: Parámetro que :func:`cache_response` añade a la firma **pública** del
#: endpoint (``__signature__``) para que FastAPI le inyecte la respuesta
#: temporal de la petición. Que llegue es lo que distingue una llamada HTTP de
#: una llamada directa desde Python, y sus cabeceras (las que fije una
#: dependencia) se copian a la respuesta final, como hace FastAPI. No aparece en
#: el OpenAPI: FastAPI no documenta los parámetros de tipo ``Response``.
_PARAM_RESPUESTA = "_cache_response_temporal"

#: Nombres habituales de dependencias de autenticación cuando no llevan ``_``.
_NOMBRES_PRINCIPAL = frozenset({"user", "principal", "ctx", "admin", "current_user"})

#: Cuánto más, como mucho, se guarda una respuesta caducada para servirla mientras
#: se recalcula.
_MARGEN_CADUCADA_S = 3600

#: Recálculos en vuelo, por clave: uno a la vez, y la referencia que impide que el
#: recolector se lleve la tarea a medias.
_refrescos: dict[str, asyncio.Task[None]] = {}

_Reserva = Callable[[], AbstractAsyncContextManager[None]]

_reserva: ContextVar[_Reserva] = ContextVar("reserva_antes_de_calcular", default=nullcontext)


def reservar_antes_de_calcular(reserva: _Reserva) -> None:
    """Lo que esta petición reserva mientras calcula; un acierto de caché no reserva nada.

    La fija una dependencia ``async`` de la ruta y muere con el contexto de la petición.
    """
    _reserva.set(reserva)


def _json_canonico(valor: object) -> str:
    """JSON compacto y con claves ordenadas: la misma entrada, la misma cadena."""
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _es_principal_auth(nombre_param: str, valor: object) -> bool:
    """True si ``valor`` es una dependencia de autenticación ``Principal``."""
    if not isinstance(valor, dict):
        return False
    if nombre_param.startswith("_"):
        return True
    if "auth_method" in valor:
        return True
    return nombre_param in _NOMBRES_PRINCIPAL and "user_id" in valor


def _extraer_identidad(kwargs: dict[str, object]) -> tuple[str | None, str | None]:
    """Devuelve ``(sujeto, organization_id)`` del principal presente en ``kwargs``."""
    for k, v in sorted(kwargs.items()):
        if not _es_principal_auth(k, v):
            continue
        assert isinstance(v, dict)
        sujeto = sujeto_del_principal(v)
        if sujeto is not None:
            org = str(v["organization_id"]) if v.get("organization_id") is not None else None
            return sujeto, org
    return None, None


def _clave_de_peticion(
    nombre: str,
    kwargs: dict[str, object],
    *,
    user_scoped: bool,
    huella: str,
    modulo: str | None = None,
) -> str:
    """Clave de caché de una llamada: ``<función>|<huella>|<JSON canónico>``.

    ``huella`` identifica la forma de la respuesta (ver
    :meth:`_Serializador.ahuella`): un despliegue que cambia el DTO no sirve
    las entradas que guardó el anterior. ``modulo`` evita colisiones entre dos
    módulos que definan un handler con el mismo nombre en el mismo namespace.
    """
    identidad: dict[str, str] = {}
    parametros: list[list[str]] = []
    for k, v in sorted(kwargs.items()):
        if k.startswith("_") or _es_principal_auth(k, v):
            if (
                user_scoped
                and isinstance(v, dict)
                and (sujeto := sujeto_del_principal(v)) is not None
            ):
                identidad["principal"] = sujeto
                if v.get("organization_id") is not None:
                    identidad["organization"] = str(v["organization_id"])
            continue
        if isinstance(v, BaseModel):
            parametros.append([k, v.model_dump_json(exclude_none=True)])
        elif v is not None:
            parametros.append([k, str(v)])
    cuerpo: dict[str, object] = {**identidad, "parametros": parametros}
    if modulo:
        cuerpo["modulo"] = modulo
    return f"{nombre}|{huella}|{_json_canonico(cuerpo)}"


def _indices_de_peticion(
    nombre: str, kwargs: dict[str, object], *, user_scoped: bool
) -> tuple[str, ...]:
    """Etiquetas de índice secundario para invalidación ``O(K)`` sin ``SCAN``."""
    indices = [indice_funcion(nombre)]
    if user_scoped:
        sujeto, org = _extraer_identidad(kwargs)
        if sujeto is not None:
            indices.append(indice_usuario(nombre, sujeto))
        if org is not None:
            indices.append(indice_organizacion(nombre, org))
    return tuple(indices)


def _adaptador_de_retorno(
    func: Callable[..., object],
) -> TypeAdapter[object] | None:
    """``TypeAdapter`` del tipo de retorno anotado, o ``None`` si no lo hay."""
    try:
        retorno = typing.get_type_hints(func).get("return")
    except Exception:  # anotaciones irresolubles: se cae al camino sin modelo
        log.debug("cache_response_sin_tipo_de_retorno", func=func.__name__, exc_info=True)
        return None
    if retorno is None or retorno is typing.Any or retorno is type(None):
        return None
    try:
        return TypeAdapter(retorno)
    except Exception:  # un tipo que pydantic no sabe adaptar: mismo camino
        log.debug("cache_response_tipo_no_adaptable", func=func.__name__, exc_info=True)
        return None


class _Serializador:
    """Convierte el resultado del handler en el JSON que habría servido FastAPI.

    Corre siempre en un hilo, junto al handler o justo después: es CPU
    proporcional al tamaño de la respuesta.
    """

    def __init__(self, func: Callable[..., object]) -> None:
        self._func = func
        self._adaptador: TypeAdapter[object] | None = None
        self._resuelto = False
        self._huella: str | None = None
        self._lock = threading.Lock()

    def _obtener_adaptador(self) -> TypeAdapter[object] | None:
        if not self._resuelto:
            with self._lock:
                if not self._resuelto:
                    self._adaptador = _adaptador_de_retorno(self._func)
                    self._resuelto = True
        return self._adaptador

    def _calcular_huella(self) -> str:
        """Huella corta del esquema JSON de salida del tipo de retorno."""
        if self._huella is None:
            adaptador = self._obtener_adaptador()
            if adaptador is None:
                huella = "sin-tipo"
            else:
                try:
                    esquema = adaptador.json_schema(mode="serialization", by_alias=True)
                    huella = hashlib.blake2b(
                        _json_canonico(esquema).encode("utf-8"), digest_size=6
                    ).hexdigest()
                except Exception:  # un tipo sin esquema JSON: la caché funciona igual
                    log.debug("cache_response_sin_esquema", func=self._func.__name__, exc_info=True)
                    huella = "sin-esquema"
            self._huella = huella
        return self._huella

    async def ahuella(self) -> str:
        """Huella de la forma de la respuesta, calculada una sola vez en un hilo."""
        if self._huella is not None:
            return self._huella
        return await anyio.to_thread.run_sync(self._calcular_huella)

    def __call__(self, resultado: object) -> _RespuestaCacheada:
        adaptador = self._obtener_adaptador()
        if adaptador is not None:
            try:
                valor = adaptador.validate_python(resultado, from_attributes=True)
            except ValidationError as exc:
                from fastapi.exceptions import ResponseValidationError

                errores = [
                    {**error, "loc": ("response", *error.get("loc", ()))}
                    for error in exc.errors(include_url=False)
                ]
                raise ResponseValidationError(errores, body=resultado) from exc
            cuerpo = adaptador.dump_json(valor, by_alias=True)
        else:
            from fastapi.encoders import jsonable_encoder

            cuerpo = json.dumps(
                jsonable_encoder(resultado),
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        return _RespuestaCacheada(cuerpo=cuerpo, etag=etag_debil(cuerpo))


def _calcular_y_serializar(
    func: Callable[..., object],
    args: tuple[object, ...],
    kwargs: dict[str, object],
    serializador: _Serializador,
) -> tuple[object, _RespuestaCacheada]:
    """Handler síncrono + serialización en el mismo salto al hilo."""
    resultado = func(*args, **kwargs)
    return resultado, serializador(resultado)


def _respuesta_http(entrada: _RespuestaCacheada, temporal: Response) -> Response:
    """La respuesta HTTP de una entrada: el cuerpo tal cual y su ``ETag``."""
    respuesta = Response(
        content=entrada.cuerpo,
        status_code=200,
        media_type="application/json",
        headers={"ETag": entrada.etag},
    )
    if temporal.status_code:
        respuesta.status_code = temporal.status_code
    respuesta.headers.raw.extend(temporal.headers.raw)
    return respuesta


#: Nombres de las clases de respuesta de Starlette/FastAPI, para reconocer una
#: anotación que no se pudo resolver (``from __future__ import annotations``).
_NOMBRES_DE_RESPUESTA_HTTP = frozenset(
    {
        "Response",
        "JSONResponse",
        "ORJSONResponse",
        "UJSONResponse",
        "HTMLResponse",
        "PlainTextResponse",
        "StreamingResponse",
        "FileResponse",
        "RedirectResponse",
    }
)


def _anotacion_de_respuesta_http(anotacion: object) -> bool:
    if isinstance(anotacion, type):
        return issubclass(anotacion, Response)
    if isinstance(anotacion, str):
        return anotacion.rsplit(".", 1)[-1] in _NOMBRES_DE_RESPUESTA_HTTP
    return False


def _firma_con_respuesta(
    func: Callable[..., object],
) -> inspect.Signature:
    """Firma de ``func`` más el parámetro por el que FastAPI inyecta la respuesta."""
    firma = inspect.signature(func)
    try:
        resueltas = typing.get_type_hints(func)
    except Exception:  # anotaciones irresolubles: se mira el texto de la anotación
        resueltas = {}
    parametros = list(firma.parameters.values())
    for parametro in parametros:
        anotacion = resueltas.get(parametro.name, parametro.annotation)
        if parametro.name == _PARAM_RESPUESTA or _anotacion_de_respuesta_http(anotacion):
            raise TypeError(
                f"cache_response no admite handlers que reciben una Response "
                f"({func.__qualname__}.{parametro.name}): la respuesta la construye el "
                "decorador. Fija las cabeceras desde una dependencia."
            )
    nuevo = inspect.Parameter(_PARAM_RESPUESTA, inspect.Parameter.KEYWORD_ONLY, annotation=Response)
    posicion = next(
        (i for i, p in enumerate(parametros) if p.kind is inspect.Parameter.VAR_KEYWORD),
        len(parametros),
    )
    parametros.insert(posicion, nuevo)
    return firma.replace(parameters=parametros)


async def _entregar(entrada: _RespuestaCacheada, temporal: Response | None) -> object:
    """Lo que devuelve el wrapper en un acierto."""
    if temporal is not None:
        return _respuesta_http(entrada, temporal)
    resultado: object = await anyio.to_thread.run_sync(json.loads, entrada.cuerpo)
    return resultado


def cache_response(
    ttl: int = 300,
    namespace: str = "analytics",
    *,
    cpu_bound: bool = False,
    user_scoped: bool = True,
    hasta_ingesta: bool = False,
    guardar_si: Callable[[object], bool] | None = None,
    servir_caducada: bool = True,
) -> Callable[[Callable[P, object]], Callable[P, Awaitable[object]]]:
    """Decorador que cachea respuestas de endpoints FastAPI.

    ``guardar_si`` decide con el resultado si se guarda: una respuesta a la que
    le falta algo por un fallo de un momento se sirve, pero no se repite.

    ``hasta_ingesta`` guarda la señal de ingesta (``db.cache_signal``) con la
    respuesta: en cuanto entran datos nuevos la entrada anterior caduca, y el
    ``ttl`` pasa a ser solo el tope de lo que cambia sin señal (una corrección
    a mano en la BD). Es para respuestas que dependen de lo ingerido y no de la
    hora. Si dependen también del usuario, ``user_scoped`` y una invalidación
    en cada escritura.

    Una entrada **caducada** se guarda un margen más (diez ``ttl``, una hora como
    mucho) y por HTTP se sirve mientras se recalcula en segundo plano: nadie
    espera por un resultado que ya había. Si el recálculo falla no se sirve más, y
    la petición siguiente ve el error; tampoco la sirve otro commit, o el control
    que decide la vuelta atrás no vería que el nuevo está roto. Lo que se
    **invalida** se borra, y la petición siguiente espera a lo nuevo.
    ``servir_caducada=False``, para lo que se mira por ver si acaba de cambiar.

    Características:
      - **Anti-estampida**: ``asyncio.Lock`` por ``(namespace, clave)``.
      - **Async-native**: sin E/S de Redis ni serialización en el event loop.
      - **Índices secundarios O(K)**: registra cada respuesta por función,
        usuario y organización para invalidar sin ``SCAN``.
      - **Respuesta serializada con ETag**: por HTTP entrega una ``Response``
        sin revalidar contra ``response_model`` en cada acierto.
    """

    def decorator(
        func: Callable[P, object],
    ) -> Callable[P, Awaitable[object]]:
        is_sync = not inspect.iscoroutinefunction(func)
        serializador = _Serializador(func)
        firma_publica = _firma_con_respuesta(func)
        modulo = getattr(func, "__module__", None)
        margen = min(10 * ttl, _MARGEN_CADUCADA_S) if servir_caducada else 0
        commit = commit_desplegado()

        @functools.wraps(func)
        async def wrapper(*args: object, **kwargs: object) -> object:
            temporal = cast(Response | None, kwargs.pop(_PARAM_RESPUESTA, None))
            cache = await aget_cache(namespace)
            cache_key = _clave_de_peticion(
                func.__name__,
                kwargs,
                user_scoped=user_scoped,
                huella=await serializador.ahuella(),
                modulo=modulo,
            )
            # El día va en la clave: lo de ayer no se sirve ni mientras se recalcula.
            cache_key = f"{cache_key}|{hoy_peninsular().isoformat()}"
            # La señal se lee antes de calcular: si la ingesta acaba a mitad, lo
            # calculado nace caducado. En un hilo, porque puede consultar
            # Postgres (ADR-035).
            senal = await anyio.to_thread.run_sync(get_signal_timestamp) if hasta_ingesta else 0.0

            def al_dia(entrada: _RespuestaCacheada) -> bool:
                return entrada.senal == senal and time.time() < entrada.fresca_hasta

            async def calcular() -> tuple[object, _RespuestaCacheada]:
                nueva: _RespuestaCacheada
                if is_sync:
                    limiter = None
                    if cpu_bound:
                        from shared.concurrency import cpu_limiter

                        limiter = cpu_limiter()
                    result, nueva = await anyio.to_thread.run_sync(
                        functools.partial(_calcular_y_serializar, func, args, kwargs, serializador),
                        limiter=limiter,
                    )
                else:
                    asincrona = cast(Callable[..., Awaitable[object]], func)
                    result = await asincrona(*args, **kwargs)
                    nueva = await anyio.to_thread.run_sync(serializador, result)
                nueva = replace(nueva, fresca_hasta=time.time() + ttl, senal=senal, commit=commit)
                return result, nueva

            async def guardar(
                result: object, nueva: _RespuestaCacheada, margen: int = margen
            ) -> None:
                if guardar_si is None or guardar_si(result):
                    indices = _indices_de_peticion(func.__name__, kwargs, user_scoped=user_scoped)
                    await cache.aset_respuesta(cache_key, nueva, ttl + margen, indices)

            async def refrescar(caducada: _RespuestaCacheada) -> None:
                """Recalcula en segundo plano lo que se acaba de servir caducado."""
                async with lock:
                    if await cache.aget_respuesta(cache_key) != caducada:
                        return
                    try:
                        result, nueva = await calcular()
                    except Exception:
                        log.warning("cache_refresco_error", func=func.__name__, exc_info=True)
                        # Sin commit no la sirve nadie: la petición siguiente calcula.
                        await cache.aset_respuesta(cache_key, replace(caducada, commit=""), 1, ())
                        return
                    # Si alguien invalidó la entrada a mitad, lo calculado puede
                    # ser de antes de su cambio: no se guarda.
                    if await cache.aget_respuesta(cache_key) == caducada:
                        await guardar(result, nueva)

            # --- Fast path (no lock) ---
            clave_lock = f"{namespace}:{cache_key}"
            lock = _get_cache_lock(clave_lock)
            entrada = await cache.aget_respuesta(cache_key)
            if entrada is not None and al_dia(entrada):
                log.debug("cache_hit", key=cache_key, func=func.__name__)
                return await _entregar(entrada, temporal)
            if (
                margen
                and entrada is not None
                and entrada.commit == commit
                and temporal is not None
                # Con reserva no: su cupo va ligado a la conexión de quien pregunta.
                and _reserva.get() is nullcontext
            ):
                log.debug("cache_caducada", key=cache_key, func=func.__name__)
                if clave_lock not in _refrescos:
                    tarea = asyncio.create_task(refrescar(entrada))
                    _refrescos[clave_lock] = tarea
                    tarea.add_done_callback(lambda _: _refrescos.pop(clave_lock, None))
                return await _entregar(entrada, temporal)

            # --- Stampede-protected slow path ---
            # La reserva va antes que el lock: quien espera hueco no retiene a las
            # demás cuentas que piden esta misma respuesta.
            async with _reserva.get()(), lock:
                # Double-check inside lock
                entrada = await cache.aget_respuesta(cache_key)
                if entrada is not None and al_dia(entrada):
                    log.debug("cache_hit_after_lock", key=cache_key, func=func.__name__)
                    return await _entregar(entrada, temporal)

                log.debug("cache_miss", key=cache_key, func=func.__name__)
                antes = invalidaciones()
                result, nueva = await calcular()
                # Si alguien invalidó a mitad, lo calculado puede ser de antes de su
                # cambio: vale hasta que caduca y no más.
                await guardar(result, nueva, margen if invalidaciones() == antes else 0)

            if temporal is None:
                return result
            return _respuesta_http(nueva, temporal)

        wrapper.__dict__["__signature__"] = firma_publica
        return wrapper

    return decorator
