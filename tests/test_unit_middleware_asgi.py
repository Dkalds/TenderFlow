"""El stack de middlewares como ASGI puro, sin BD.

Lo que depende de *cuándo* sale cada mensaje (streams, peticiones concurrentes) se habla
en ASGI directamente: el ``TestClient`` de Starlette ejecuta la app entera antes de
devolver la respuesta, así que no ve si un middleware retiene el cuerpo.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import re
import socket
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import Mock

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient
from structlog.contextvars import get_contextvars

import api.middleware as mw
from api.middleware import (
    ETagMiddleware,
    ObservabilityMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from shared.etag import etag_debil

_SEGURIDAD = (
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
    "content-security-policy",
)
_ORIGEN = "https://app.example.test"

Message = dict[str, Any]


# Utilidades ASGI


def _scope(
    path: str, *, headers: dict[str, str] | None = None, cliente: str = "203.0.113.9"
) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": (cliente, 50000),
        "server": ("testserver", 80),
    }


def _receive_vacio() -> Callable[[], Awaitable[Message]]:
    entregado = False

    async def receive() -> Message:
        nonlocal entregado
        if not entregado:
            entregado = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # como un cliente que no se va
        raise AssertionError("inalcanzable")

    return receive


async def _llamar(app: Any, path: str) -> None:
    async def send(message: Message) -> None:
        pass

    await app(_scope(path), _receive_vacio(), send)


def _app(middleware: Any, handler: Any, path: str = "/recurso", **kwargs: Any) -> Starlette:
    """Una app mínima con un solo middleware y una sola ruta."""
    app = Starlette(routes=[Route(path, handler, methods=["GET", "POST"])])
    app.add_middleware(middleware, **kwargs)
    return app


def _app_completa(ruta: Callable[..., Any]) -> FastAPI:
    """El stack real de ``api.app.register_middlewares`` sobre una ruta de prueba."""
    from api.app import register_middlewares

    target = FastAPI()
    target.add_api_route("/api/v1/probe", ruta, methods=["GET"])
    register_middlewares(target, cors_origins=[_ORIGEN])
    return target


@contextmanager
def _uvicorn(app: Any) -> Iterator[int]:
    """La app tras uvicorn con h11, como en producción, en el puerto que devuelve.

    Una conexión ociosa no la cierra uvicorn durante el test: si se cierra, es por la app.
    """
    servidor = uvicorn.Server(
        uvicorn.Config(app, port=0, http="h11", log_config=None, timeout_keep_alive=60)
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    try:
        while not servidor.started:
            assert hilo.is_alive(), "uvicorn no arrancó"
            time.sleep(0.01)
        yield servidor.servers[0].sockets[0].getsockname()[1]
    finally:
        servidor.should_exit = True
        hilo.join(timeout=5)


async def _ok(request: Request) -> Response:
    return JSONResponse({"ok": True})


async def _probe() -> dict[str, bool]:
    return {"ok": True}


# De quién es la petición


@pytest.mark.parametrize(
    ("proxies", "directa", "reenviada", "esperada"),
    [
        pytest.param("10.0.0.1", "1.2.3.4", None, "1.2.3.4", id="directa"),
        pytest.param(
            "10.0.0.1", "10.0.0.1", "203.0.113.50, 10.0.0.1", "203.0.113.50", id="proxy_de_fiar"
        ),
        pytest.param("10.0.0.1", "9.9.9.9", "203.0.113.50", "9.9.9.9", id="proxy_ajeno"),
        # El proxy de la plataforma añade la IP real al final; los hops de la
        # izquierda los escribe el cliente (RFC-051).
        pytest.param(
            "*", "10.220.3.7", "6.6.6.6, 203.0.113.50", "203.0.113.50", id="comodin_ultimo_hop"
        ),
        pytest.param("*", "10.220.3.7", None, "10.220.3.7", id="comodin_sin_cabecera"),
    ],
)
def test_la_ip_solo_sale_de_la_cabecera_que_escribe_un_proxy_de_confianza(
    monkeypatch: pytest.MonkeyPatch,
    proxies: str,
    directa: str,
    reenviada: str | None,
    esperada: str,
) -> None:
    monkeypatch.setattr("config.settings.FORWARDED_ALLOW_IPS", proxies)
    cabeceras = {"X-Forwarded-For": reenviada} if reenviada else {}
    conexion = HTTPConnection(_scope("/", headers=cabeceras, cliente=directa))
    assert mw._trusted_client_ip(conexion) == esperada


def test_sin_configuracion_la_ip_es_desconocida(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "config", None)
    assert mw._trusted_client_ip(HTTPConnection(_scope("/"))) == "unknown"


def test_la_clave_de_cuota_es_la_ip_aunque_llegue_una_api_key() -> None:
    conexion = HTTPConnection(_scope("/", headers={"X-API-Key": "k"}, cliente="1.2.3.4"))
    assert mw._client_key(conexion) == "ip:1.2.3.4"


# Rate limit


def _hay_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


class _Limitador:
    """Doble del rate limiter: registra dónde y con qué se le consulta."""

    def __init__(self) -> None:
        self.permitir = True
        self.al_comprobar: Callable[[], object] = lambda: None
        self.llamadas: list[dict[str, Any]] = []

    def check(self, key: str, *, max_calls: int = 120, window_seconds: float = 60.0) -> bool:
        self.llamadas.append(
            {
                "key": key,
                "max_calls": max_calls,
                "hilo": threading.get_ident(),
                "con_loop": _hay_loop(),
            }
        )
        self.al_comprobar()
        return self.permitir


@pytest.fixture()
def limitador(monkeypatch: pytest.MonkeyPatch) -> _Limitador:
    doble = _Limitador()
    monkeypatch.setattr(mw, "get_rate_limiter", lambda: doble)
    # Un CapacityLimiter nuevo por test: el singleton del módulo es de proceso.
    monkeypatch.setattr(mw, "_hilos_cuota", None)
    return doble


class TestRateLimit:
    def test_permitida_llega_al_handler_y_se_comprueba_fuera_del_event_loop(
        self, limitador: _Limitador
    ) -> None:
        hilos: list[int] = []

        async def ok(request: Request) -> Response:
            hilos.append(threading.get_ident())
            return JSONResponse({"ok": True})

        resp = TestClient(_app(RateLimitMiddleware, ok)).get("/recurso")

        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
        (llamada,) = limitador.llamadas
        assert llamada["key"] == "api:ip:testclient"
        assert llamada["con_loop"] is False, "check() corrió dentro de un event loop"
        assert hilos != [llamada["hilo"]]

    def test_denegada_responde_429_problem_json(self, limitador: _Limitador) -> None:
        limitador.permitir = False
        app = _app(RateLimitMiddleware, _ok, max_calls=7, window_seconds=30)

        resp = TestClient(app).get("/recurso")

        assert resp.status_code == 429
        assert resp.headers["content-type"] == "application/problem+json"
        assert resp.headers["Retry-After"] == "30"
        assert resp.headers["X-RateLimit-Limit"] == "7"
        assert resp.headers["X-RateLimit-Window"] == "30"
        assert resp.json() == {
            "type": "https://licitaciones-sap/errors/rate-limit-exceeded",
            "title": "Too Many Requests",
            "status": 429,
            "detail": "Límite de 7 requests por 30s excedido.",
        }

    def test_el_formulario_de_la_landing_redirige_en_vez_de_ensenar_json(
        self, limitador: _Limitador
    ) -> None:
        """El corte por cuota ocurre antes del router, que es quien evita el JSON."""
        limitador.permitir = False
        app = _app(RateLimitMiddleware, _ok, path=mw.SOLICITUDES_PATH)

        resp = TestClient(app).post(mw.SOLICITUDES_PATH, follow_redirects=False)

        assert resp.status_code == 303
        assert resp.headers["location"] == "/solicitud-recibida?estado=limite"
        assert "Retry-After" in resp.headers
        assert "json" not in resp.headers.get("content-type", "")

    def test_el_loop_sigue_atendiendo_mientras_una_comprobacion_espera(
        self, limitador: _Limitador
    ) -> None:
        """La comprobación de ``/lenta`` espera a que se atienda ``/health``, que está excluido.

        Si ``check()`` corriera en el loop, ``/health`` no llegaría a ejecutarse y la espera
        caducaría.
        """
        liberada = threading.Event()
        esperas: list[bool] = []
        limitador.al_comprobar = lambda: esperas.append(liberada.wait(timeout=5))

        async def health(request: Request) -> Response:
            liberada.set()
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/lenta", _ok), Route("/api/v1/health", health)])
        app.add_middleware(RateLimitMiddleware)

        async def main() -> None:
            primera = asyncio.create_task(_llamar(app, "/lenta"))
            await asyncio.sleep(0.05)
            await asyncio.wait_for(_llamar(app, "/api/v1/health"), timeout=2)
            await asyncio.wait_for(primera, timeout=5)

        asyncio.run(main())
        assert esperas == [True]

    def test_las_comprobaciones_simultaneas_no_pasan_del_cupo_de_hilos(
        self, limitador: _Limitador
    ) -> None:
        """Con la BD de respaldo cada hilo retiene una conexión de escritura."""
        activos = 0
        maximo = 0
        cerrojo = threading.Lock()

        def ocupar() -> None:
            nonlocal activos, maximo
            with cerrojo:
                activos += 1
                maximo = max(maximo, activos)
            time.sleep(0.05)
            with cerrojo:
                activos -= 1

        limitador.al_comprobar = ocupar
        app = _app(RateLimitMiddleware, _ok)

        async def main() -> None:
            await asyncio.gather(*(_llamar(app, "/recurso") for _ in range(10)))

        asyncio.run(main())
        assert 2 <= maximo <= mw._HILOS_CUOTA, maximo

    @pytest.mark.parametrize("path", ["/", "/api/v1/health", "/api/v1/health/live"])
    def test_la_sonda_de_la_plataforma_ni_consulta_el_limitador(
        self, limitador: _Limitador, path: str
    ) -> None:
        """``/health/live`` es la que vigila Render: un 429 le haría reiniciar la API."""
        limitador.permitir = False

        resp = TestClient(_app(RateLimitMiddleware, _ok, path=path)).get(path)

        assert resp.status_code == 200
        assert limitador.llamadas == []

    @pytest.mark.parametrize(
        "path", ["/api/openapi.json", "/api/docs", "/api/docs/oauth2-redirect", "/api/redoc"]
    )
    def test_la_documentacion_gasta_cuota_como_el_resto(
        self, limitador: _Limitador, path: str
    ) -> None:
        limitador.permitir = False

        assert TestClient(_app(RateLimitMiddleware, _ok, path=path)).get(path).status_code == 429

    def test_el_tier_de_la_api_key_se_consulta_fuera_del_loop(
        self, limitador: _Limitador, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """En un fallo de caché, el tier va a la BD: también tiene que ir a un hilo."""
        con_loop: list[bool] = []

        def _tier(key_hash: str) -> tuple[bool, int | None]:
            con_loop.append(_hay_loop())
            return True, 50

        monkeypatch.setattr(mw, "_tier_de_clave", _tier)

        TestClient(_app(RateLimitMiddleware, _ok)).get("/recurso", headers={"X-API-Key": "k"})

        assert con_loop == [False]
        assert limitador.llamadas[0]["key"].startswith("apikey:")
        assert limitador.llamadas[0]["max_calls"] == 50

    @pytest.mark.parametrize(
        ("path", "tope"),
        [
            ("/api/v1/ask", 10),
            ("/api/v1/ask/models", 30),
            # Se decide con el path que enruta Starlette: la URL reconstruida
            # cortaba en el `?` y dejaba `/resumen` con el tope por defecto.
            ("/api/v1/licitaciones/X?/resumen", 10),
        ],
    )
    def test_los_endpoints_pesados_tienen_su_tope(
        self, limitador: _Limitador, path: str, tope: int
    ) -> None:
        asyncio.run(_llamar(_app(RateLimitMiddleware, _ok), path))
        assert [c["max_calls"] for c in limitador.llamadas] == [tope]


# ETag


_CUERPO = b'{"items":[1,2,3]}'


def _responde(cuerpo: bytes = _CUERPO, tipo: str = "application/json", **kwargs: Any) -> TestClient:
    """Un cliente contra ``ETagMiddleware`` con esa respuesta detrás."""

    async def handler(request: Request) -> Response:
        return Response(cuerpo, media_type=tipo, **kwargs)

    return TestClient(_app(ETagMiddleware, handler))


def _prohibir_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    def _prohibido(cuerpo: bytes) -> str:
        pytest.fail("no debe hashear una respuesta que ya trae ETag")

    monkeypatch.setattr(mw, "etag_debil", _prohibido)


class TestETag:
    def test_sin_etag_previa_se_hashea_con_blake2b_y_queda_privada(self) -> None:
        """Casi todo el tráfico va autenticado: sin ETag ahí no habría ninguna."""
        resp = _responde().get("/recurso", headers={"X-API-Key": "k"})

        assert resp.status_code == 200
        assert resp.content == _CUERPO
        assert resp.headers["ETag"] == etag_debil(_CUERPO)
        assert (
            resp.headers["ETag"]
            == 'W/"' + hashlib.blake2b(_CUERPO, digest_size=16).hexdigest() + '"'
        )
        assert resp.headers["Cache-Control"] == "private, no-cache"

    def test_con_etag_previa_ni_se_hashea_ni_se_retiene(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Contrato con ``shared/cache.py``: la etiqueta que trae la respuesta manda."""
        _prohibir_hash(monkeypatch)

        resp = _responde(headers={"ETag": 'W/"de-la-cache"'}).get(
            "/recurso", headers={"X-API-Key": "k"}
        )

        assert resp.status_code == 200
        assert resp.content == _CUERPO
        assert resp.headers["ETag"] == 'W/"de-la-cache"'
        assert resp.headers["Cache-Control"] == "private, no-cache"
        assert resp.headers["Vary"] == "Cookie, X-API-Key"

    @pytest.mark.parametrize("de_la_cache", [False, True], ids=["hasheada", "de_la_cache"])
    def test_el_304_es_el_mismo_venga_de_donde_venga_la_etiqueta(
        self, monkeypatch: pytest.MonkeyPatch, de_la_cache: bool
    ) -> None:
        etag = etag_debil(_CUERPO)
        previas = {"X-Request-Id": "r-1"}
        if de_la_cache:
            _prohibir_hash(monkeypatch)
            previas["ETag"] = etag

        resp = _responde(headers=previas).get(
            "/recurso", headers={"If-None-Match": etag, "Cookie": "s=1"}
        )

        assert resp.status_code == 304
        assert resp.content == b""
        assert sorted(resp.headers.multi_items()) == [
            ("cache-control", "private, no-cache"),
            ("etag", etag),
            ("vary", "Cookie, X-API-Key"),
            ("x-request-id", "r-1"),
        ]

    @pytest.mark.parametrize(
        ("if_none_match", "codigo"),
        [('W/"fuerte"', 304), ('"otra", "fuerte"', 304), ('"otra"', 200)],
    )
    def test_if_none_match_compara_en_debil(self, if_none_match: str, codigo: int) -> None:
        """RFC 9110 §13.1.2: ``"x"`` y ``W/"x"`` son la misma etiqueta."""
        cliente = _responde(headers={"ETag": '"fuerte"'})
        resp = cliente.get("/recurso", headers={"If-None-Match": if_none_match})
        assert resp.status_code == codigo

    def test_el_cache_control_del_handler_se_conserva_junto_al_del_middleware(self) -> None:
        """En ``/publico/*`` salen los dos y manda el más restrictivo.

        Cambiarlo decide la cacheabilidad de la superficie pública en el CDN.
        """
        resp = _responde(headers={"Cache-Control": "public, max-age=300"}).get("/recurso")

        valores = [v for k, v in resp.headers.multi_items() if k == "cache-control"]
        assert valores == ["public, max-age=300", "no-cache"]

    @pytest.mark.parametrize(
        ("cuerpo", "tipo", "codigo"),
        [
            pytest.param(
                b'{"x":"' + b"a" * (512 * 1024) + b'"}', "application/json", 200, id="enorme"
            ),
            pytest.param(b'{"error":"not found"}', "application/json", 404, id="no_es_200"),
            pytest.param(b"plain", "text/plain", 200, id="no_es_json"),
            pytest.param(b"data: hola\n\n", "text/event-stream", 200, id="stream"),
        ],
    )
    def test_lo_que_no_lleva_etag_pasa_sin_tocar_y_no_se_guarda(
        self, cuerpo: bytes, tipo: str, codigo: int
    ) -> None:
        """Sin revalidación posible, relajarlo a ``no-cache`` lo dejaría en el disco del cliente."""
        resp = _responde(cuerpo, tipo, status_code=codigo).get(
            "/recurso", headers={"X-API-Key": "k"}
        )

        assert resp.status_code == codigo
        assert resp.content == cuerpo
        assert "ETag" not in resp.headers
        assert resp.headers["cache-control"] == "private, no-store"
        assert resp.headers["vary"] == "Cookie, X-API-Key"

    def test_lo_que_no_es_get_pasa_intacto(self) -> None:
        resp = _responde().post("/recurso")

        assert resp.content == _CUERPO
        assert "ETag" not in resp.headers
        assert "Vary" not in resp.headers


# Streams: nadie los retiene


async def _servir_stream(
    media_type: str,
    *,
    headers: dict[str, str] | None = None,
    tras_el_primer_trozo: Callable[[], object] = lambda: None,
) -> list[Message]:
    """Pasa por el stack entero un stream que no acaba hasta que el cliente recibe algo.

    Si cualquier capa retuviera el primer trozo, la espera caducaría.
    """
    recibido = asyncio.Event()
    liberar = asyncio.Event()
    enviados: list[Message] = []

    async def generador() -> AsyncIterator[bytes]:
        yield b"data: uno\n\n"
        await liberar.wait()
        yield b"data: dos\n\n"

    async def ruta() -> StreamingResponse:
        return StreamingResponse(generador(), media_type=media_type)

    async def send(message: Message) -> None:
        enviados.append(message)
        if message["type"] == "http.response.body" and message.get("body"):
            recibido.set()

    app = _app_completa(ruta)
    peticion = app(_scope("/api/v1/probe", headers=headers), _receive_vacio(), send)
    tarea = asyncio.create_task(peticion)
    await asyncio.wait_for(recibido.wait(), timeout=5)
    assert not tarea.done()
    tras_el_primer_trozo()
    liberar.set()
    await asyncio.wait_for(tarea, timeout=5)
    return enviados


@pytest.mark.parametrize(
    ("media_type", "aceptada"),
    [
        ("text/event-stream", "identity"),
        ("text/event-stream", "br"),
        ("text/event-stream", "gzip"),
        ("text/csv; charset=utf-8", "identity"),
        # Un JSON troceado también es un stream: no se retiene para hashearlo.
        ("application/json", "identity"),
    ],
)
def test_el_primer_trozo_de_un_stream_sale_antes_de_que_el_stream_acabe(
    media_type: str, aceptada: str
) -> None:
    enviados = asyncio.run(_servir_stream(media_type, headers={"Accept-Encoding": aceptada}))

    inicio = next(m for m in enviados if m["type"] == "http.response.start")
    cabeceras = {k.decode(): v.decode() for k, v in inicio["headers"]}
    assert inicio["status"] == 200
    assert "etag" not in cabeceras
    assert set(_SEGURIDAD) <= set(cabeceras)
    assert cabeceras["x-correlation-id"]


# Correlation id, access log y coste


class _LogGrabador:
    def __init__(self) -> None:
        self.lineas: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    def info(self, evento: str, **campos: Any) -> None:
        self.lineas.append((evento, campos, dict(get_contextvars())))

    warning = info

    def debug(self, *args: object, **kwargs: object) -> None:
        pass

    def accesos(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        return [(campos, ctx) for ev, campos, ctx in self.lineas if ev == "http_request"]


@pytest.fixture()
def grabador(monkeypatch: pytest.MonkeyPatch) -> _LogGrabador:
    doble = _LogGrabador()
    monkeypatch.setattr(mw, "log", doble)
    return doble


def test_el_access_log_de_un_stream_sale_al_empezar_no_al_acabar(grabador: _LogGrabador) -> None:
    al_empezar: list[int] = []
    asyncio.run(
        _servir_stream(
            "text/event-stream",
            tras_el_primer_trozo=lambda: al_empezar.append(len(grabador.accesos())),
        )
    )
    assert al_empezar == [1], "el access log esperó al final del stream"
    assert len(grabador.accesos()) == 1


def _observada(**kwargs: Any) -> TestClient:
    app = FastAPI()

    @app.get("/api/v1/items/{item_id}")
    async def item(item_id: str) -> dict[str, Any]:
        return {"correlation_id": get_contextvars().get("correlation_id")}

    @app.get("/api/v1/sincrono")
    def sincrono() -> dict[str, Any]:
        # Handler `def`: corre en el threadpool, con copia del contexto.
        return {"correlation_id": get_contextvars().get("correlation_id")}

    @app.get("/api/v1/revienta")
    async def revienta() -> dict[str, Any]:
        raise RuntimeError("fallo del handler")

    app.add_middleware(ObservabilityMiddleware)
    return TestClient(app, **kwargs)


class TestObservability:
    @pytest.mark.parametrize("path", ["/api/v1/items/7", "/api/v1/sincrono"])
    def test_el_correlation_id_de_la_peticion_vuelve_y_llega_al_handler(self, path: str) -> None:
        resp = _observada().get(path, headers={"X-Correlation-Id": "abc-123"})

        assert resp.headers["X-Correlation-Id"] == "abc-123"
        assert resp.json()["correlation_id"] == "abc-123"

    def test_sin_cabecera_se_genera_uno_y_no_se_arrastra_el_anterior(self) -> None:
        client = _observada()
        client.get("/api/v1/items/1", headers={"X-Correlation-Id": "primera"})

        resp = client.get("/api/v1/items/7")

        generado = resp.headers["X-Correlation-Id"]
        assert re.fullmatch(r"[0-9a-f-]{36}", generado)
        assert resp.json()["correlation_id"] == generado

    def test_campos_del_access_log(
        self, grabador: _LogGrabador, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mw, "_trusted_client_ip", lambda conexion: "198.51.100.4")

        _observada().get(
            "/api/v1/items/7", headers={"X-Correlation-Id": "log-1", "X-API-Key": "clave-secreta"}
        )

        ((campos, contexto),) = grabador.accesos()
        assert campos["method"] == "GET"
        assert campos["path"] == "/api/v1/items/{item_id}", "la plantilla, no el path crudo"
        assert campos["status"] == 200
        assert isinstance(campos["duration_ms"], float) and campos["duration_ms"] >= 0
        assert campos["key_prefix"] == hashlib.sha256(b"clave-secreta").hexdigest()[:12]
        assert campos["client_ip"] == "198.51.100.4"
        assert contexto["correlation_id"] == "log-1"

    def test_sin_api_key_el_prefijo_es_un_guion(self, grabador: _LogGrabador) -> None:
        _observada().get("/api/v1/items/7")

        ((campos, _),) = grabador.accesos()
        assert campos["key_prefix"] == "-"

    def test_una_excepcion_se_registra_como_500_y_sube_intacta(
        self, grabador: _LogGrabador
    ) -> None:
        with pytest.raises(RuntimeError, match="fallo del handler"):
            _observada().get("/api/v1/revienta")

        ((campos, _),) = grabador.accesos()
        assert campos["status"] == 500
        assert campos["path"] == "/api/v1/revienta"

        resp = _observada(raise_server_exceptions=False).get("/api/v1/revienta")
        assert resp.status_code == 500

    def test_coste_por_plantilla_de_ruta(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import observability.runtime_metrics as metricas

        contador = Mock()
        monkeypatch.setattr(metricas, "api_cost_estimate_total", contador)

        _observada().get("/api/v1/items/7")

        contador.labels.assert_called_once_with(operation="/api/v1/items/{item_id}")
        ((micros,), _) = contador.labels.return_value.inc.call_args
        assert micros >= 100  # el coste base: 0.0001 USD


# Cabeceras de seguridad


def test_cabeceras_de_seguridad_y_hsts_solo_por_https() -> None:
    client = TestClient(_app(SecurityHeadersMiddleware, _ok))

    cabeceras = client.get("/recurso").headers
    assert cabeceras["X-Content-Type-Options"] == "nosniff"
    assert cabeceras["X-Frame-Options"] == "DENY"
    assert cabeceras["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "Permissions-Policy" in cabeceras
    assert "Content-Security-Policy" in cabeceras
    assert "Strict-Transport-Security" not in cabeceras

    por_https = client.get("/recurso", headers={"X-Forwarded-Proto": "https"}).headers
    assert "max-age=" in por_https["Strict-Transport-Security"]


# El stack completo


class TestStack:
    def test_orden_de_ejecucion(self) -> None:
        """El orden no es cosmético (docstring de ``register_middlewares``)."""
        from api._middleware_compresion import CompresionMiddleware

        capas = _app_completa(_probe).user_middleware

        assert capas[5].kwargs["compresor"].func.__name__ == "BrotliMiddleware"
        assert [m.cls for m in capas] == [
            mw._CierreSinCuerpoMiddleware,
            CORSMiddleware,
            SecurityHeadersMiddleware,
            ObservabilityMiddleware,
            RateLimitMiddleware,
            CompresionMiddleware,
            mw._MaxBodyMiddleware,
            mw._RejectNulMiddleware,
            ETagMiddleware,
        ]

    def test_ninguna_capa_de_la_app_real_es_base_http_middleware(self) -> None:
        from prometheus_fastapi_instrumentator.middleware import (
            PrometheusInstrumentatorMiddleware,
        )

        from api.app import app

        clases = [m.cls for m in app.user_middleware]
        assert not [c for c in clases if isinstance(c, type) and issubclass(c, BaseHTTPMiddleware)]
        assert not [m for m in app.user_middleware if "dispatch" in m.kwargs]
        # El del instrumentator se registra antes que el bloque y queda el más interno.
        assert clases[-1] is PrometheusInstrumentatorMiddleware

    def test_cabeceras_de_seguridad_y_correlacion_en_200_304_y_429(
        self, limitador: _Limitador
    ) -> None:
        client = TestClient(_app_completa(_probe), headers={"Origin": _ORIGEN})

        ok = client.get("/api/v1/probe")
        no_modificado = client.get("/api/v1/probe", headers={"If-None-Match": ok.headers["ETag"]})
        limitador.permitir = False
        limitado = client.get("/api/v1/probe")

        assert (ok.status_code, no_modificado.status_code, limitado.status_code) == (200, 304, 429)
        for resp in (ok, no_modificado, limitado):
            assert set(_SEGURIDAD) <= set(resp.headers), resp.status_code
            assert resp.headers["access-control-allow-origin"] == _ORIGEN
            assert resp.headers["X-Correlation-Id"]

    def test_un_metodo_inventado_no_deja_series_en_las_metricas(
        self, limitador: _Limitador
    ) -> None:
        """El método es una etiqueta de las métricas: sus valores son una lista cerrada."""
        from prometheus_client import REGISTRY, generate_latest

        from api.app import app

        resp = TestClient(app).request("INVENTADO", "/api/v1/auth/login")

        assert resp.status_code == 405
        assert "POST" in resp.headers["allow"]
        por_metodo = REGISTRY.restricted_registry(
            ["http_requests_total", "http_request_duration_seconds"]
        )
        assert b"INVENTADO" not in generate_latest(por_metodo)

    @pytest.mark.parametrize("cuerpo", ["Content-Length: 1000", "Transfer-Encoding: chunked"])
    @pytest.mark.parametrize(
        ("peticion", "permitir", "estado"),
        [
            ("GET /api/v1/probe", True, 200),
            ("POST /api/v1/no-existe", True, 404),
            ("POST /api/v1/probe", False, 429),
            ("OPTIONS /api/v1/probe", True, 200),  # la responde CORS
        ],
    )
    def test_responder_sin_el_cuerpo_entero_cierra_la_conexion(
        self, limitador: _Limitador, peticion: str, permitir: bool, estado: int, cuerpo: str
    ) -> None:
        limitador.permitir = permitir
        cabeceras = (
            f"Host: x\r\nOrigin: {_ORIGEN}\r\nAccess-Control-Request-Method: GET\r\n{cuerpo}"
        )

        with (
            _uvicorn(_app_completa(_probe)) as puerto,
            socket.create_connection(("127.0.0.1", puerto), timeout=2) as cliente,
        ):
            cliente.sendall(f"{peticion} HTTP/1.1\r\n{cabeceras}\r\n\r\n".encode())
            # Hasta el fin de la conexión: si uvicorn la conserva, `recv` caduca.
            respuesta = b"".join(iter(lambda: cliente.recv(4096), b""))

        assert respuesta.startswith(f"HTTP/1.1 {estado} ".encode())

    def test_con_el_cuerpo_entero_la_conexion_se_reutiliza(self, limitador: _Limitador) -> None:
        async def eco(request: Request) -> Response:
            return Response(await request.body())

        app = _app_completa(_probe)
        app.add_route("/api/v1/eco", eco, methods=["POST"])

        with _uvicorn(app) as puerto:
            cliente = http.client.HTTPConnection("127.0.0.1", puerto, timeout=2)
            cliente.connect()
            conexion = cliente.sock
            for metodo, ruta, enviado, recibido in [
                ("POST", "/api/v1/eco", b"hola", b"hola"),
                ("POST", "/api/v1/eco", iter([b"ho", b"la"]), b"hola"),
                ("POST", "/api/v1/no-existe", b"", b'{"detail":"Not Found"}'),
                ("GET", "/api/v1/probe", None, b'{"ok":true}'),
            ]:
                cliente.request(metodo, ruta, body=enviado)
                respuesta = cliente.getresponse()
                assert respuesta.read() == recibido
                assert respuesta.getheader("Connection") is None
                assert cliente.sock is conexion
            cliente.close()

    def test_en_http2_no_se_anade_la_cabecera_que_ese_protocolo_prohibe(
        self, limitador: _Limitador
    ) -> None:
        cabeceras: list[tuple[bytes, bytes]] = []

        async def send(message: Message) -> None:
            cabeceras.extend(message.get("headers", []))

        scope = _scope("/api/v1/probe", headers={"Content-Length": "1000"}) | {"http_version": "2"}
        asyncio.run(_app_completa(_probe)(scope, _receive_vacio(), send))

        assert cabeceras
        assert b"connection" not in dict(cabeceras)

    def test_un_json_pequeno_llega_entero_a_la_compresion(self) -> None:
        """Troceado por un relé, el compresor no vería el tamaño y comprimiría hasta lo mínimo."""
        resp = TestClient(_app_completa(_probe)).get(
            "/api/v1/probe", headers={"Accept-Encoding": "br, gzip"}
        )

        assert resp.status_code == 200
        assert "content-encoding" not in resp.headers
        assert resp.headers["content-length"] == str(len(resp.content))

    @pytest.mark.parametrize("aceptada", ["br", "gzip"])
    def test_lo_ya_comprimido_no_se_vuelve_a_comprimir(
        self, aceptada: str, limitador: _Limitador
    ) -> None:
        """Comprimir un XLSX o un ZIP ocupa el event loop y no lo hace más pequeño.
        El texto sigue saliendo comprimido, también el que sirve la misma ruta."""
        from services.pursuit_attachments import TIPOS_PERMITIDOS

        cuerpo = b"Ayuntamiento;mantenimiento SAP;1.000,00\n" * 200

        async def fichero(tipo: str) -> Response:
            return Response(cuerpo, media_type=tipo)

        client = TestClient(_app_completa(fichero))
        codificacion = {}
        for tipo in [*TIPOS_PERMITIDOS, "application/octet-stream", "application/json"]:
            resp = client.get(
                "/api/v1/probe", params={"tipo": tipo}, headers={"Accept-Encoding": aceptada}
            )
            assert resp.content == cuerpo, tipo  # httpx ya lo entrega descomprimido
            codificacion[tipo] = resp.headers.get("content-encoding")
            if codificacion[tipo] is None:
                assert resp.headers["content-length"] == str(len(cuerpo))

        assert {tipo for tipo, codigo in codificacion.items() if codigo} == {
            "application/json",
            "application/msword",
            "application/vnd.ms-excel",
            "application/vnd.ms-powerpoint",
            "text/csv",
            "text/plain",
        }
        assert set(codificacion.values()) == {aceptada, None}
