"""Middlewares ASGI de seguridad perimetral: cabeceras OWASP, tope de body y byte NUL."""

from __future__ import annotations

import re
from typing import Literal

from anyio import current_time, fail_after
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.pursuit_attachments import MAX_BYTES as _ADJUNTO_MAX_BYTES
from shared.hoja_calculo import MAX_BYTES as _HOJA_MAX_BYTES


class SecurityHeadersMiddleware:
    """Añade cabeceras de seguridad recomendadas por OWASP.

    Implementado como middleware ASGI puro para evitar el overhead de
    ``BaseHTTPMiddleware`` (que bufferiza el body completo). Este middleware
    solo necesita interceptar los headers de la respuesta, no el body.

    Cabeceras añadidas:
    - ``X-Content-Type-Options: nosniff``
    - ``X-Frame-Options: DENY``
    - ``Referrer-Policy: strict-origin-when-cross-origin``
    - ``Permissions-Policy``: deshabilita APIs sensibles del navegador
    - ``Strict-Transport-Security``: solo si la request llega por HTTPS
    - ``Content-Security-Policy``: la que corresponde a una API JSON
    """

    _BASE_HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"permissions-policy", b"geolocation=(), microphone=(), camera=(), payment=(), usb=()"),
        (
            b"content-security-policy",
            b"default-src 'none'; frame-ancestors 'none'; report-uri /api/v1/security/csp-report",
        ),
    )
    _HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")  # 1 año

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # HTTPS directo o detrás de proxy
        is_https = scope.get("scheme") == "https" or (b"x-forwarded-proto", b"https") in (
            tuple(cabecera) for cabecera in scope.get("headers", [])
        )
        nuevas = (*self._BASE_HEADERS, self._HSTS) if is_https else self._BASE_HEADERS

        async def _send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existentes = {h[0].lower() for h in headers}
                headers.extend(h for h in nuevas if h[0] not in existentes)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_with_security_headers)


async def _enviar_problema(
    send: Send, status: int, cuerpo: bytes, *cabeceras: tuple[bytes, bytes]
) -> None:
    """Respuesta ``problem+json`` en ASGI crudo, y fin de la conexión.

    Todas se mandan sin haber leído el cuerpo de la petición.
    """
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/problem+json"),
                (b"content-length", str(len(cuerpo)).encode()),
                (b"connection", b"close"),
                *cabeceras,
            ],
        }
    )
    await send({"type": "http.response.body", "body": cuerpo})


class _CierreSinCuerpoMiddleware:
    """Cierra la conexión si la respuesta empieza sin haber recibido el cuerpo entero.

    Una conexión con un cuerpo a medias no se reutiliza. Es la capa más externa: vale
    para cualquier método y para lo que responden el rate limit y CORS. HTTP/2 no
    admite la cabecera ``Connection``, y allí no se añade.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        peticion = dict(scope.get("headers") or [])
        con_cuerpo = (
            b"transfer-encoding" in peticion or peticion.get(b"content-length", b"0") != b"0"
        )
        if (
            scope["type"] != "http"
            or not con_cuerpo
            or not scope.get("http_version", "1.1").startswith("1")
        ):
            await self.app(scope, receive, send)
            return

        entero = False

        async def recibir() -> Message:
            nonlocal entero
            message = await receive()
            if message["type"] == "http.request":
                entero = not message.get("more_body", False)
            return message

        async def enviar(message: Message) -> None:
            if message["type"] == "http.response.start" and not entero:
                cabeceras = MutableHeaders(raw=list(message.get("headers", [])))
                cabeceras["Connection"] = "close"
                message = {**message, "headers": cabeceras.raw}
            await send(message)

        await self.app(scope, recibir, enviar)


class _BodyTooLargeError(Exception):
    """Señal interna para abortar el pipeline cuando el body excede el límite."""


class _MaxBodyMiddleware:
    """Rechaza requests con body > 1 MB, o que no termina de llegar, usando raw ASGI.

    Comprueba Content-Length (fast path) y acumula tamaño en streaming
    (slow path) sin buffering completo del body.

    Las subidas de un adjunto y de un documento de la biblioteca son las únicas
    rutas cuyo cuerpo es un fichero que se guarda: su tope es el del adjunto. Con
    el de 1 MB, el 413 salía de aquí antes de llegar a la ruta y ningún fichero
    mayor podía subirse. La hoja del histórico de ofertas tiene el suyo.

    **Plazo.** Se espera al cliente ``_ESPERA_CUERPO_S`` en total, más un segundo por
    cada ``_RITMO_MINIMO`` bytes que haya mandado: un adjunto por una conexión mala
    llega. Corre mientras la ruta lee; si responde sin leer, cierra
    :class:`_CierreSinCuerpoMiddleware`.
    """

    _MAX_BYTES = 1 * 1024 * 1024  # 1 MB
    _ESPERA_CUERPO_S = 20.0
    _RITMO_MINIMO = 16 * 1024
    _RUTA_FICHEROS = re.compile(
        r"^/api/v1/(?:pursuits/\d+/adjuntos|organizations/\d+/documentos)/?$"
    )
    #: La hoja de ofertas pasadas y sus filas, que son hasta dos mil.
    _RUTA_HISTORICO = re.compile(r"^/api/v1/pursuits/historico(?:/lectura)?/?$")
    # RFC 7807 como el resto de la API. El 413 se emite en ASGI crudo (el body
    # se corta antes de llegar al router, así que no hay exception handler que
    # lo formatee), pero el contrato que ve el cliente es el mismo: un
    # `application/problem+json` con type/title/status.
    _413_BODY = (
        b'{"type":"https://licitaciones-sap/errors/payload-too-large",'
        b'"title":"Payload Too Large","status":413,'
        b'"detail":"Request body demasiado grande (m\\u00e1x. 1 MB)."}'
    )
    _408_BODY = (
        b'{"type":"https://licitaciones-sap/errors/request-timeout",'
        b'"title":"Request Timeout","status":408,'
        b'"detail":"El cuerpo de la petici\\u00f3n no termin\\u00f3 de llegar a tiempo."}'
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        max_bytes = self._MAX_BYTES
        if method == "POST" and self._RUTA_FICHEROS.match(scope.get("path", "")):
            max_bytes = _ADJUNTO_MAX_BYTES
        elif method == "POST" and self._RUTA_HISTORICO.match(scope.get("path", "")):
            max_bytes = _HOJA_MAX_BYTES

        # Fast path: rechazar inmediatamente si Content-Length lo delata
        headers = dict(scope.get("headers") or [])
        cl_raw = headers.get(b"content-length")
        if cl_raw is not None:
            try:
                if int(cl_raw) > max_bytes:
                    await self._send_413(send, max_bytes)
                    return
            except (ValueError, UnicodeDecodeError):
                pass

        # Slow path: para requests con body, envolver receive para contar bytes y tiempo
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            body_size = 0
            espera = self._ESPERA_CUERPO_S
            entero = False
            cortado: Literal[False, 408, 413] = False
            respuesta_empezada = False

            async def limiting_receive() -> Message:
                nonlocal body_size, cortado, entero, espera
                if entero:
                    # Ya solo espera a que el cliente se vaya: un SSE lo hace durante minutos.
                    return dict(await receive())
                desde = current_time()
                try:
                    with fail_after(espera):
                        message = await receive()
                except TimeoutError:
                    cortado = 408
                    raise
                if message.get("type") == "http.request":
                    trozo = len(message.get("body", b""))
                    body_size += trozo
                    if body_size > max_bytes:
                        cortado = 413
                        raise _BodyTooLargeError
                    entero = not message.get("more_body", False)
                    espera += trozo / self._RITMO_MINIMO - (current_time() - desde)
                return dict(message)

            # El error del corte no siempre sale de la app: FastAPI envuelve lo
            # que salte al leer el cuerpo de una ruta con parámetro de cuerpo en
            # HTTPException(400, "There was an error parsing the body"), y su
            # manejador responde ese 400. Por eso, cortado el cuerpo, se descarta
            # lo que la app responda y el cliente recibe el 413 o el 408. Si la app
            # ya había empezado a responder antes del corte, el status no se puede
            # cambiar: su respuesta pasa tal cual y, si el error llega hasta aquí,
            # se relanza en vez de mandar un segundo `http.response.start`. Un
            # TimeoutError sin corte es de la app, y también se relanza.
            async def send_hasta_el_corte(message: Message) -> None:
                nonlocal respuesta_empezada
                if cortado and not respuesta_empezada:
                    return
                if message["type"] == "http.response.start":
                    respuesta_empezada = True
                await send(message)

            try:
                await self.app(scope, limiting_receive, send_hasta_el_corte)
            except (_BodyTooLargeError, TimeoutError):
                if respuesta_empezada or not cortado:
                    raise
            if cortado == 408 and not respuesta_empezada:
                await _enviar_problema(send, 408, self._408_BODY)
            elif cortado and not respuesta_empezada:
                await self._send_413(send, max_bytes)
        else:
            await self.app(scope, receive, send)

    async def _send_413(self, send: Send, max_bytes: int) -> None:
        cuerpo = self._413_BODY.replace(b"1 MB", f"{max_bytes // (1024 * 1024)} MB".encode())
        await _enviar_problema(send, 413, cuerpo)


class _RejectNulMiddleware:
    """Rechaza el byte NUL en la línea de petición (path y query string) y los métodos raros.

    Solo se aceptan los métodos que la API usa: el método es una etiqueta de las
    métricas HTTP, que se registran más adentro, y sus valores son una lista cerrada.

    Postgres no admite ``\\x00`` en columnas de texto y psycopg lanza
    ``DataError`` al adaptar el parámetro, así que cualquier filtro de texto que
    acabe en una query convertía un carácter del cliente en un 500:
    ``GET /api/v1/competitive/bajas?cpv=%00`` reventaba en
    ``services/competitive/bajas.py`` y salía por el handler genérico. Lo
    encontró el fuzzer de contrato en 2026-08; el fallo llevaba semanas vivo.

    El saneo va aquí y no en las ~100 declaraciones ``Query(...)`` de
    ``api/routes/`` por la misma razón por la que ``shared.dto.SafeStr`` vive en
    el contrato y no en cada endpoint: acordarse en cada parámetro nuevo no es
    una defensa, es una lotería. Se comprueban los bytes **crudos** —antes del
    percent-decode— para cazar tanto ``\\x00`` literal como ``%00``.

    Se rechaza en vez de sanear en silencio: un filtro que se modifica solo y
    no lo dice devolvería un 200 con el resultado de una consulta que el cliente
    no pidió.
    """

    _400_BODY = (
        b'{"type":"https://licitaciones-sap/errors/bad-request",'
        b'"title":"Bad Request","status":400,'
        b'"detail":"La petici\\u00f3n no puede contener el byte NUL (\\\\x00)."}'
    )
    _METODOS = ("DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT")
    _405_BODY = (
        b'{"type":"https://licitaciones-sap/errors/method-not-allowed",'
        b'"title":"Method Not Allowed","status":405}'
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def _tiene_nul(scope: Scope) -> bool:
        for campo in ("query_string", "raw_path"):
            valor = bytes(scope.get(campo) or b"")
            if b"\x00" in valor or b"%00" in valor:
                return True
        # `path` ya viene decodificado por el servidor ASGI: un %00 en la URL
        # llega aquí como \x00 aunque `raw_path` no esté disponible.
        return "\x00" in str(scope.get("path") or "")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in self._METODOS:
            permitidos = ", ".join(self._METODOS).encode()
            await _enviar_problema(send, 405, self._405_BODY, (b"allow", permitidos))
            return
        if scope["type"] == "http" and self._tiene_nul(scope):
            await _enviar_problema(send, 400, self._400_BODY)
            return
        await self.app(scope, receive, send)
