"""``cache_response`` por HTTP: la respuesta cacheada sale serializada y con ETag.

Sin BD: una app FastAPI mínima con el decorador y el backend en memoria. El
contrato es que nadie note el decorador: mismos bytes que serializaría FastAPI,
mismas cabeceras y mismo OpenAPI, en fallo y en acierto.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
import typing
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Depends, FastAPI, Query, Response
from fastapi.exceptions import ResponseValidationError
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

import api.cache_http as cache_http
import config as config_mod
import shared.cache as kv_mod
from api.cache_http import cache_response
from api.routes import admin_revision, analytics, competitive, licitaciones, predicciones
from shared.etag import etag_debil


class _Item(BaseModel):
    nombre: str
    importe: float | None = None
    fecha: date | None = None
    con_alias: int = Field(default=0, alias="conAlias")


class _Resultado(BaseModel):
    total: int
    items: list[_Item]
    cuando: datetime
    ratio: float


def _resultado() -> _Resultado:
    return _Resultado(
        total=2,
        # `ñ`, un float grande y un alias: los tres sitios donde un serializador
        # distinto del de FastAPI se delataría en los bytes.
        items=[_Item(nombre="ñandú", importe=1e16, fecha=date(2026, 9, 1), conAlias=3)],
        cuando=datetime(2026, 9, 24, 10, 0, tzinfo=UTC),
        ratio=0.1,
    )


def _dependencia(response: Response) -> dict[str, Any]:
    response.headers["X-Desde-Dependencia"] = "si"
    return {"user_id": 1}


@pytest.fixture(autouse=True)
def _cache_en_memoria(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(config_mod, "settings", SimpleNamespace(REDIS_URL=""))
    kv_mod.reset_cache()
    yield
    kv_mod.reset_cache()


def _apps() -> tuple[FastAPI, FastAPI, list[None]]:
    """La misma ruta con y sin ``cache_response``, y una marca por llamada al handler."""
    llamadas: list[None] = []

    def handler(
        ccaa: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(_dependencia),
    ) -> _Resultado:
        llamadas.append(None)
        return _resultado()

    con_cache = FastAPI()
    sin_cache = FastAPI()
    con_cache.get("/r", response_model=_Resultado)(cache_response(ttl=60, namespace="r")(handler))
    sin_cache.get("/r", response_model=_Resultado)(handler)
    return con_cache, sin_cache, llamadas


def test_fallo_y_acierto_son_la_respuesta_de_fastapi_con_etag() -> None:
    con_cache, sin_cache, llamadas = _apps()
    cliente = TestClient(con_cache)

    fallo = cliente.get("/r?ccaa=Madrid")
    acierto = cliente.get("/r?ccaa=Madrid")
    assert len(llamadas) == 1
    referencia = TestClient(sin_cache).get("/r?ccaa=Madrid")

    assert fallo.status_code == acierto.status_code == 200
    assert fallo.content == acierto.content == referencia.content
    assert fallo.headers["content-type"] == referencia.headers["content-type"]
    # Lo que las dependencias fijan en la respuesta temporal también llega.
    assert fallo.headers["x-desde-dependencia"] == acierto.headers["x-desde-dependencia"] == "si"
    # La ETag es la del middleware (`shared.etag`), calculada una vez al guardar.
    assert fallo.headers["etag"] == acierto.headers["etag"] == etag_debil(fallo.content)

    # Lo guardado es el JSON ya serializado.
    backend = kv_mod.get_cache("r")
    (clave,) = backend._store
    entrada = backend.get_respuesta(clave)
    assert isinstance(entrada, kv_mod._RespuestaCacheada)
    assert (entrada.cuerpo, entrada.etag) == (fallo.content, fallo.headers["etag"])


def test_el_openapi_no_cambia() -> None:
    con_cache, sin_cache, _ = _apps()

    assert con_cache.openapi() == sin_cache.openapi()


def test_en_un_acierto_el_wrapper_devuelve_una_response() -> None:
    """FastAPI entrega una ``Response`` tal cual: sin validar ni serializar."""
    llamadas: list[None] = []

    @cache_response(ttl=60, namespace="r")
    def handler(*, _user: dict[str, Any]) -> _Resultado:
        llamadas.append(None)
        return _resultado()

    async def _dos_veces() -> tuple[Any, Any]:
        primera = await handler(_user={"user_id": 1}, _cache_response_temporal=Response())
        segunda = await handler(_user={"user_id": 1}, _cache_response_temporal=Response())
        return primera, segunda

    primera, segunda = asyncio.run(_dos_veces())

    assert isinstance(primera, Response)
    assert isinstance(segunda, Response)
    assert primera.body == segunda.body
    assert segunda.headers["etag"] == etag_debil(segunda.body)
    assert segunda.media_type == "application/json"
    assert len(llamadas) == 1


def test_hasta_ingesta_recalcula_al_llegar_datos_y_no_antes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    senal = {"ts": 100.0}
    hilos: set[int] = set()

    def _leer() -> float:
        hilos.add(threading.get_ident())
        return senal["ts"]

    monkeypatch.setattr(cache_http, "get_signal_timestamp", _leer)
    llamadas = {"con": 0, "sin": 0}

    @cache_response(ttl=60, namespace="t-ingesta", hasta_ingesta=True)
    def con_senal(*, _user: dict[str, Any]) -> _Resultado:
        llamadas["con"] += 1
        return _resultado()

    @cache_response(ttl=60, namespace="t-ingesta")
    def sin_senal(*, _user: dict[str, Any]) -> _Resultado:
        llamadas["sin"] += 1
        return _resultado()

    async def _pedir_dos_veces() -> int:
        for _ in range(2):
            await con_senal(_user={"user_id": 1})
            await sin_senal(_user={"user_id": 1})
        return threading.get_ident()

    loop = asyncio.run(_pedir_dos_veces())
    assert llamadas == {"con": 1, "sin": 1}
    assert loop not in hilos, "la señal puede leer Postgres: no va en el event loop"

    senal["ts"] = 200.0
    asyncio.run(_pedir_dos_veces())
    assert llamadas == {"con": 2, "sin": 1}


class _Cacheada:
    """Un handler cacheado que cuenta: su respuesta es el número de llamada."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **opciones: Any) -> None:
        self.calculos = 0
        self.senal = 100.0
        self.ahora = 1_000.0
        self.falla = False
        self.respondido = threading.Event()
        self.al_calcular: Callable[[], object] = lambda: None
        monkeypatch.setattr(cache_http, "get_signal_timestamp", lambda: self.senal)
        monkeypatch.setattr(cache_http, "time", SimpleNamespace(time=lambda: self.ahora))

        @cache_response(ttl=60, namespace="r", hasta_ingesta=True, **opciones)
        def contada(*, _user: dict[str, Any]) -> int:
            if self.falla:
                raise RuntimeError("la base no responde")
            self.calculos += 1
            self.al_calcular()
            return self.calculos

        self._handler = contada

    async def pedir(self, veces: int = 1) -> list[int]:
        """Lo que ve cada una de ``veces`` peticiones simultáneas; espera al recálculo."""
        self.respondido.clear()
        respuestas = await asyncio.gather(
            *(
                self._handler(_user={"user_id": 1}, _cache_response_temporal=Response())
                for _ in range(veces)
            )
        )
        self.respondido.set()
        await asyncio.gather(*cache_http._refrescos.values())
        return [int(r.body) for r in respuestas]


@pytest.mark.parametrize("motivo", ["ttl", "ingesta"])
def test_lo_caducado_se_sirve_mientras_se_recalcula_una_sola_vez(
    monkeypatch: pytest.MonkeyPatch, motivo: str
) -> None:
    ruta = _Cacheada(monkeypatch)

    async def _recorrido() -> None:
        assert await ruta.pedir() == [1]
        if motivo == "ttl":
            ruta.ahora += 61
        else:
            ruta.senal = 200.0
        # El recálculo no acaba hasta que las tres tienen respuesta: nadie lo espera.
        ruta.al_calcular = lambda: ruta.respondido.wait(5)
        assert await ruta.pedir(veces=3) == [1, 1, 1]
        assert ruta.calculos == 2
        assert await ruta.pedir() == [2]

    asyncio.run(_recorrido())


def test_si_el_recalculo_falla_la_siguiente_peticion_ve_el_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lo caducado no tapa una consulta rota: el control de producción tiene que verla."""
    ruta = _Cacheada(monkeypatch)

    async def _recorrido() -> None:
        await ruta.pedir()
        ruta.ahora += 61
        ruta.falla = True
        assert await ruta.pedir() == [1]
        with pytest.raises(RuntimeError):
            await ruta.pedir()
        ruta.falla = False
        assert await ruta.pedir() == [2]

    asyncio.run(_recorrido())


def test_lo_caducado_de_otro_commit_no_se_sirve(monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis sobrevive al despliegue, y el control posterior decide si se vuelve atrás."""
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a" * 40)
    vieja = _Cacheada(monkeypatch)
    monkeypatch.setenv("RENDER_GIT_COMMIT", "b" * 40)
    nueva = _Cacheada(monkeypatch)
    nueva.calculos = 10

    async def _recorrido() -> None:
        assert await vieja.pedir() == [1]
        assert await nueva.pedir() == [1], "al día, sí"
        nueva.ahora += 61
        assert await nueva.pedir() == [11]

    asyncio.run(_recorrido())


def test_una_invalidacion_durante_el_primer_calculo_no_alarga_lo_viejo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ruta = _Cacheada(monkeypatch)
    plazos: list[float] = []
    original = kv_mod._MemoryBackend.aset_respuesta

    async def _anotar(self: Any, key: str, entrada: Any, ttl: float, indices: Any) -> None:
        plazos.append(ttl)
        await original(self, key, entrada, ttl, indices)

    monkeypatch.setattr(kv_mod._MemoryBackend, "aset_respuesta", _anotar)

    async def _recorrido() -> None:
        ruta.al_calcular = lambda: kv_mod.invalidate_user_scoped("r", "contada", 1)
        await ruta.pedir()
        ruta.al_calcular = lambda: None
        kv_mod.invalidate_user_scoped("r", "contada", 1)
        await ruta.pedir()

    asyncio.run(_recorrido())
    assert plazos == [60, 660]


def test_sin_servir_caducada_se_espera_a_lo_nuevo(monkeypatch: pytest.MonkeyPatch) -> None:
    ruta = _Cacheada(monkeypatch, servir_caducada=False)

    async def _recorrido() -> None:
        await ruta.pedir()
        ruta.ahora += 61
        assert await ruta.pedir() == [2]

    asyncio.run(_recorrido())


def test_lo_invalidado_no_se_sirve_aunque_se_invalide_durante_el_recalculo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Quien descarta una señal no la vuelve a ver: su siguiente petición espera."""
    ruta = _Cacheada(monkeypatch)

    async def _recorrido() -> None:
        await ruta.pedir()
        kv_mod.invalidate_user_scoped("r", "contada", 1)
        assert await ruta.pedir() == [2]
        ruta.ahora += 61
        ruta.al_calcular = lambda: kv_mod.invalidate_user_scoped("r", "contada", 1)
        assert await ruta.pedir() == [2]
        ruta.al_calcular = lambda: None
        assert await ruta.pedir() == [4], "el 3 se calculó con lo de antes del cambio"

    asyncio.run(_recorrido())


def test_con_reserva_lo_caducado_se_recalcula_en_primer_plano(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El cupo de una búsqueda con texto va ligado a la conexión de quien pregunta."""
    ruta = _Cacheada(monkeypatch)

    async def _recorrido() -> None:
        cache_http.reservar_antes_de_calcular(lambda: nullcontext())
        await ruta.pedir()
        ruta.ahora += 61
        assert await ruta.pedir() == [2]

    asyncio.run(_recorrido())


def test_lo_de_ayer_no_se_sirve(monkeypatch: pytest.MonkeyPatch) -> None:
    ruta = _Cacheada(monkeypatch)

    async def _recorrido() -> None:
        await ruta.pedir()
        monkeypatch.setattr(cache_http, "hoy_peninsular", lambda: date(2099, 1, 1))
        assert await ruta.pedir() == [2]

    asyncio.run(_recorrido())


def test_llamada_directa_devuelve_el_modelo_y_en_el_acierto_un_dict() -> None:
    """Sin respuesta temporal: así lo llaman tests y scripts."""

    @cache_response(ttl=60, namespace="r")
    def handler(*, _user: dict[str, Any]) -> _Resultado:
        return _resultado()

    async def _dos_veces() -> tuple[Any, Any]:
        return await handler(_user={}), await handler(_user={})

    fallo, acierto = asyncio.run(_dos_veces())

    assert isinstance(fallo, _Resultado)
    assert acierto == fallo.model_dump(mode="json", by_alias=True)


def test_un_handler_que_incumple_su_contrato_es_un_500() -> None:
    """El ValidationError de pydantic es un ValueError: sin traducirlo, la app
    lo convertiría en un 400 (``api/errors.py``). FastAPI lo da como 500."""

    @cache_response(ttl=60, namespace="r")
    def handler(*, _user: dict[str, Any]) -> _Resultado:
        return {"total": "no-es-un-numero"}  # type: ignore[return-value]  # el error es el caso de prueba

    with pytest.raises(ResponseValidationError):
        asyncio.run(handler(_user={}, _cache_response_temporal=Response()))


def test_rechaza_handlers_que_reciben_una_response() -> None:
    """FastAPI solo inyecta la respuesta temporal en un parámetro por endpoint."""

    def handler(response: Response) -> _Resultado:
        return _resultado()

    with pytest.raises(TypeError, match="Response"):
        cache_response(ttl=60)(handler)


@pytest.mark.parametrize("asincrono", [False, True], ids=["handler-sync", "handler-async"])
def test_ni_la_serializacion_ni_un_handler_sync_corren_en_el_event_loop(
    monkeypatch: pytest.MonkeyPatch, asincrono: bool
) -> None:
    hilos: dict[str, int] = {}

    def _etag_espia(cuerpo: bytes) -> str:
        hilos["serializacion"] = threading.get_ident()
        return etag_debil(cuerpo)

    monkeypatch.setattr(cache_http, "etag_debil", _etag_espia)

    def handler(*, _user: dict[str, Any]) -> _Resultado:
        hilos["handler"] = threading.get_ident()
        return _resultado()

    async def handler_async(*, _user: dict[str, Any]) -> _Resultado:
        return _resultado()

    cacheado = cache_response(ttl=60, namespace="r")(handler_async if asincrono else handler)

    async def _una() -> tuple[Any, int]:
        respuesta = await cacheado(_user={}, _cache_response_temporal=Response())
        return respuesta, threading.get_ident()

    respuesta, hilo_del_loop = asyncio.run(_una())

    assert isinstance(respuesta, Response)
    assert set(hilos) == ({"serializacion"} if asincrono else {"serializacion", "handler"})
    assert hilo_del_loop not in hilos.values()


# ── Las rutas reales ─────────────────────────────────────────────────────────


def _rutas_cacheadas() -> list[APIRoute]:
    return [
        ruta
        for router in (
            analytics.router,
            predicciones.router,
            competitive.router,
            admin_revision.router,
            licitaciones.router_detalle,
        )
        for ruta in router.routes
        if isinstance(ruta, APIRoute)
        and cache_http._PARAM_RESPUESTA in inspect.signature(ruta.endpoint).parameters
    ]


def test_hay_rutas_cacheadas_que_verificar() -> None:
    """Si esta lista quedara vacía, los tests de abajo no probarían nada."""
    assert len(_rutas_cacheadas()) >= 20


def test_el_openapi_de_las_rutas_reales_es_el_de_sus_handlers_sin_cache() -> None:
    """El parámetro por el que llega la respuesta temporal no se documenta."""
    decoradas = FastAPI()
    desnudas = FastAPI()
    for ruta in _rutas_cacheadas():
        comunes = {
            "response_model": ruta.response_model,
            "methods": sorted(ruta.methods),
            "summary": ruta.summary,
            "description": ruta.description,
            "deprecated": ruta.deprecated,
            "responses": ruta.responses,
            "tags": ruta.tags,
            "name": ruta.name,
        }
        decoradas.add_api_route(ruta.path, ruta.endpoint, **comunes)
        desnudas.add_api_route(ruta.path, ruta.endpoint.__wrapped__, **comunes)

    assert decoradas.openapi() == desnudas.openapi()


def test_cada_ruta_real_tiene_huella_de_su_dto() -> None:
    """Sin esquema JSON la huella caería a un valor fijo y un DTO cambiado no
    invalidaría lo guardado por el despliegue anterior."""
    sin_esquema = []
    for ruta in _rutas_cacheadas():
        adaptador = cache_http._adaptador_de_retorno(ruta.endpoint.__wrapped__)
        if adaptador is None:
            sin_esquema.append(ruta.path)
            continue
        try:
            adaptador.json_schema(mode="serialization", by_alias=True)
        except Exception as exc:
            sin_esquema.append(f"{ruta.path}: {exc!r}")
    assert not sin_esquema, sin_esquema


def test_response_model_coincide_con_la_anotacion_de_retorno() -> None:
    """El decorador serializa con la anotación de retorno; FastAPI lo haría con el
    ``response_model``. Tienen que ser el mismo tipo, y la ruta no puede declarar
    otro código de estado: el decorador responde 200."""
    discrepancias = []
    for ruta in _rutas_cacheadas():
        retorno = typing.get_type_hints(ruta.endpoint.__wrapped__).get("return")
        if ruta.response_model is not retorno:
            discrepancias.append(f"{ruta.path}: {ruta.response_model} != {retorno}")
        if ruta.status_code not in (None, 200):
            discrepancias.append(f"{ruta.path}: status_code={ruta.status_code}")
    assert not discrepancias, discrepancias
