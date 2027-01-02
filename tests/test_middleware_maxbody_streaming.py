"""`_MaxBodyMiddleware`: el tope del cuerpo, con `Content-Length` y sin él, y su plazo.

Con la cabecera se rechaza sin leer nada. Casi todo el fichero prueba el camino
lento (`limiting_receive`), el único que limita un cuerpo con
`Transfer-Encoding: chunked`. Casi todo se habla en ASGI y no con `TestClient`:
el de Starlette junta los trozos en un único mensaje, y lo que se fija es que el
límite se aplica a la **suma** de los trozos.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Iterator
from itertools import repeat

import pytest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.middleware import _BodyTooLargeError, _MaxBodyMiddleware

LIMITE = _MaxBodyMiddleware._MAX_BYTES
TROZO = b"x" * (256 * 1024)
DOS_MIB = [TROZO] * 8
METODOS_CON_CUERPO = ("POST", "PUT", "PATCH", "DELETE")
_CUERPO_413: Message = {"type": "http.response.body", "body": _MaxBodyMiddleware._413_BODY}
_RUTA_ADJUNTOS = "/api/v1/pursuits/7/adjuntos"


class _AppQueLeeTodo:
    """App ASGI que consume el cuerpo entero, como `Request.body()`, y responde 200."""

    def __init__(self) -> None:
        self.bytes_recibidos = 0
        self.leyo_el_cuerpo_entero = False

    async def leer(self, receive: Receive) -> None:
        while not self.leyo_el_cuerpo_entero:
            mensaje = await receive()
            self.bytes_recibidos += len(mensaje.get("body", b""))
            self.leyo_el_cuerpo_entero = not mensaje.get("more_body", False)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.leer(receive)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def _app_que_convierte_el_error_en_400(scope: Scope, receive: Receive, send: Send) -> None:
    """Lo que hace FastAPI con una ruta con cuerpo: el error de lectura acaba en un 400."""
    try:
        await _AppQueLeeTodo().leer(receive)
    except Exception:
        await send({"type": "http.response.start", "status": 400, "headers": []})
        await send({"type": "http.response.body", "body": b"There was an error parsing the body"})


async def _app_que_responde_antes_de_leer(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await _AppQueLeeTodo().leer(receive)
    await send({"type": "http.response.body", "body": b"ok"})


def _ejecutar(
    app: ASGIApp,
    trozos: list[bytes],
    enviados: list[Message],
    metodo: str = "POST",
    path: str = "/",
) -> list[int]:
    """Pasa `trozos` por el middleware, un mensaje por trozo y sin `Content-Length`.

    Lo que sale hacia el servidor queda en `enviados`, también si lanza; devuelve
    el estado de cada inicio de respuesta.
    """
    pendientes = list(trozos)

    async def receive() -> Message:
        cuerpo = pendientes.pop(0)
        return {"type": "http.request", "body": cuerpo, "more_body": bool(pendientes)}

    async def send(mensaje: Message) -> None:
        enviados.append(mensaje)

    scope: Scope = {
        "type": "http",
        "method": metodo,
        "path": path,
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(_MaxBodyMiddleware(app)(scope, receive, send))
    return _estados(enviados)


def _estados(enviados: list[Message]) -> list[int]:
    return [m["status"] for m in enviados if m["type"] == "http.response.start"]


@pytest.mark.parametrize(
    ("content_length", "status", "lecturas"),
    [(LIMITE + 1, 413, 0), (LIMITE, 200, 1)],
    ids=["un_byte_de_mas", "justo_el_limite"],
)
def test_el_content_length_se_rechaza_sin_leer_el_cuerpo(
    content_length: int, status: int, lecturas: int
) -> None:
    """El camino rápido: con un byte de más no se lee nada; el límite exacto pasa."""
    leidos: list[int] = []
    enviados: list[Message] = []

    async def receive() -> Message:
        leidos.append(1)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(mensaje: Message) -> None:
        enviados.append(mensaje)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(b"content-length", str(content_length).encode())],
    }
    asyncio.run(_MaxBodyMiddleware(_AppQueLeeTodo())(scope, receive, send))

    assert _estados(enviados) == [status]
    assert len(leidos) == lecturas


@pytest.mark.parametrize(
    "ruta",
    [
        _RUTA_ADJUNTOS,
        "/api/v1/organizations/7/documentos",
        "/api/v1/pursuits/historico",
        "/api/v1/pursuits/historico/lectura",
    ],
)
def test_un_adjunto_de_mas_de_1_mib_llega_a_la_ruta(ruta: str) -> None:
    """La subida de un fichero propio admite su tope, no el de un JSON."""
    app = _AppQueLeeTodo()

    assert _ejecutar(app, DOS_MIB, [], path=ruta) == [200]
    assert app.bytes_recibidos == 8 * len(TROZO)


def test_un_adjunto_por_encima_de_su_tope_da_413_con_su_cifra() -> None:
    from services.pursuit_attachments import MAX_BYTES

    app = _AppQueLeeTodo()
    enviados: list[Message] = []
    trozos = [b"x" * (4 * 1024 * 1024)] * (MAX_BYTES // (4 * 1024 * 1024) + 1)

    assert _ejecutar(app, trozos, enviados, path=_RUTA_ADJUNTOS) == [413]
    assert b"25 MB" in enviados[-1]["body"]
    assert app.leyo_el_cuerpo_entero is False


def test_la_hoja_del_historico_tiene_un_tope_menor_que_el_adjunto() -> None:
    enviados: list[Message] = []
    trozos = [b"x" * (3 * 1024 * 1024)] * 2

    assert _ejecutar(
        _AppQueLeeTodo(), trozos, enviados, path="/api/v1/pursuits/historico/lectura"
    ) == [413]
    assert b"5 MB" in enviados[-1]["body"]


@pytest.mark.parametrize("metodo", ["PUT", "PATCH", "DELETE"])
def test_el_tope_del_adjunto_es_solo_para_su_post(metodo: str) -> None:
    assert _ejecutar(_AppQueLeeTodo(), DOS_MIB, [], metodo, _RUTA_ADJUNTOS) == [413]


@pytest.mark.parametrize("metodo", METODOS_CON_CUERPO)
def test_trozos_que_juntos_pasan_del_limite_dan_413(metodo: str) -> None:
    """La app no lee el cuerpo entero ni responde; el cliente ve el 413 `problem+json`."""
    assert len(TROZO) < LIMITE < sum(map(len, DOS_MIB))
    app = _AppQueLeeTodo()
    enviados: list[Message] = []

    assert _ejecutar(app, DOS_MIB, enviados, metodo) == [413]
    assert (b"content-type", b"application/problem+json") in enviados[0]["headers"]
    # Lo que falta por llegar no se va a leer: la conexión no se reutiliza.
    assert (b"connection", b"close") in enviados[0]["headers"]
    assert enviados[-1] == _CUERPO_413
    assert app.leyo_el_cuerpo_entero is False
    assert app.bytes_recibidos <= LIMITE


@pytest.mark.parametrize("metodo", METODOS_CON_CUERPO)
def test_trozos_que_suman_justo_el_limite_llegan_enteros(metodo: str) -> None:
    app = _AppQueLeeTodo()

    assert _ejecutar(app, [TROZO] * 4, [], metodo) == [200]
    assert app.leyo_el_cuerpo_entero is True
    assert app.bytes_recibidos == LIMITE


def test_un_byte_por_encima_del_limite_en_el_ultimo_trozo_ya_es_413() -> None:
    app = _AppQueLeeTodo()

    assert _ejecutar(app, [TROZO] * 4 + [b"x"], []) == [413]
    assert app.leyo_el_cuerpo_entero is False


def test_si_la_app_responde_al_error_de_lectura_el_cliente_solo_ve_el_413() -> None:
    """La respuesta que la app dé tras el corte se descarta entera."""
    enviados: list[Message] = []

    assert _ejecutar(_app_que_convierte_el_error_en_400, DOS_MIB, enviados) == [413]
    assert enviados[-1] == _CUERPO_413
    assert len(enviados) == 2


def test_si_la_app_ya_habia_empezado_a_responder_el_corte_no_manda_otro_inicio() -> None:
    """Un segundo `http.response.start` rompería el protocolo ASGI."""
    enviados: list[Message] = []

    with pytest.raises(_BodyTooLargeError):
        _ejecutar(_app_que_responde_antes_de_leer, DOS_MIB, enviados)

    assert _estados(enviados) == [200]
    assert _CUERPO_413 not in enviados


# El plazo para recibir el cuerpo


def _a_goteo(app: ASGIApp, trozos: Iterable[bytes], pausa: float) -> list[Message]:
    """Lo que recibe un cliente que manda un trozo cada `pausa` y no dice que ha acabado.

    Agotados los trozos, `receive` avisa de que el cliente se ha ido.
    """
    pendientes = iter(trozos)
    enviados: list[Message] = []

    async def receive() -> Message:
        await asyncio.sleep(pausa)
        trozo = next(pendientes, None)
        if trozo is None:
            return {"type": "http.disconnect"}
        return {"type": "http.request", "body": trozo, "more_body": trozo != b""}

    async def send(mensaje: Message) -> None:
        enviados.append(mensaje)

    async def _peticion() -> None:
        scope: Scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
        await asyncio.wait_for(_MaxBodyMiddleware(app)(scope, receive, send), timeout=5)

    asyncio.run(_peticion())
    return enviados


@pytest.mark.parametrize("app", [_AppQueLeeTodo(), _app_que_convierte_el_error_en_400])
def test_un_cuerpo_que_no_termina_da_408_y_cierra_la_conexion(
    monkeypatch: pytest.MonkeyPatch, app: ASGIApp
) -> None:
    """El plazo es del cuerpo entero, no de cada trozo."""
    monkeypatch.setattr(_MaxBodyMiddleware, "_ESPERA_CUERPO_S", 0.2)

    enviados = _a_goteo(app, repeat(b"x"), pausa=0.02)

    assert _estados(enviados) == [408]
    assert (b"content-type", b"application/problem+json") in enviados[0]["headers"]
    assert (b"connection", b"close") in enviados[0]["headers"]


def test_un_envio_lento_que_avanza_llega_entero(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un adjunto por una conexión mala tarda más que el plazo, y no se corta."""
    monkeypatch.setattr(_MaxBodyMiddleware, "_ESPERA_CUERPO_S", 0.2)
    monkeypatch.setattr(_MaxBodyMiddleware, "_RITMO_MINIMO", 1024 * 1024)
    app = _AppQueLeeTodo()

    enviados = _a_goteo(app, [TROZO] * 4 + [b""], pausa=0.1)

    assert _estados(enviados) == [200]
    assert app.bytes_recibidos == LIMITE


def test_con_el_cuerpo_entero_esperar_a_que_el_cliente_se_vaya_no_caduca(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Es lo que hace un SSE abierto por POST mientras escribe la respuesta."""
    monkeypatch.setattr(_MaxBodyMiddleware, "_ESPERA_CUERPO_S", 0.1)
    recibidos: list[str] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        for _ in range(2):
            recibidos.append((await receive())["type"])
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def una_peticion() -> None:
        mensajes: list[Message] = [
            {"type": "http.request", "body": b"{}", "more_body": False},
            {"type": "http.disconnect"},
        ]

        async def receive() -> Message:
            if len(mensajes) == 1:
                await asyncio.sleep(0.3)
            return mensajes.pop(0)

        async def send(mensaje: Message) -> None:
            assert mensaje["status"] == 200

        scope: Scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
        await _MaxBodyMiddleware(app)(scope, receive, send)

    asyncio.run(una_peticion())
    assert recibidos == ["http.request", "http.disconnect"]


def test_una_ruta_fastapi_con_cuerpo_json_tambien_responde_413() -> None:
    """FastAPI convierte el error de lectura en su 400; el cliente recibe el 413.

    El relleno son espacios: sin el corte, FastAPI respondería 422 por JSON inválido.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    api = FastAPI()
    ejecuciones: list[int] = []

    @api.put("/json")
    async def _con_cuerpo(body: list[int]) -> dict[str, int]:
        ejecuciones.append(len(body))
        return {"n": len(body)}

    api.add_middleware(_MaxBodyMiddleware)

    def _cuerpo() -> Iterator[bytes]:
        for _ in range(8):
            yield b" " * len(TROZO)

    respuesta = TestClient(api, raise_server_exceptions=False).put(
        "/json", content=_cuerpo(), headers={"content-type": "application/json"}
    )
    assert "content-length" not in respuesta.request.headers, (
        "la petición lleva Content-Length: no ejercita el camino lento"
    )
    assert respuesta.status_code == 413
    assert respuesta.headers["content-type"] == "application/problem+json"
    assert respuesta.content == _MaxBodyMiddleware._413_BODY
    assert ejecuciones == []
