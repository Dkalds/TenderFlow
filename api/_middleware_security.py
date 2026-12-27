"""Middlewares ASGI de seguridad perimetral: cabeceras OWASP, tope de body y byte NUL."""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.pursuit_attachments import MAX_BYTES as _ADJUNTO_MAX_BYTES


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
    - ``Content-Security-Policy``: configurable, default seguro para JSON API
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        csp: str = "default-src 'none'; frame-ancestors 'none'; report-uri /api/v1/security/csp-report",
        hsts_max_age: int = 31_536_000,  # 1 año
    ) -> None:
        self.app = app
        self._csp = csp
        self._hsts = f"max-age={hsts_max_age}; includeSubDomains"
        # Pre-compute header pairs as bytes for performance
        self._base_headers: list[tuple[bytes, bytes]] = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
            (
                b"permissions-policy",
                b"geolocation=(), microphone=(), camera=(), payment=(), usb=()",
            ),
            (b"content-security-policy", csp.encode()),
        ]
        self._hsts_header: tuple[bytes, bytes] = (
            b"strict-transport-security",
            self._hsts.encode(),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Detectar si es HTTPS (directo o detrás de proxy)
        is_https = scope.get("scheme") == "https"
        if not is_https:
            # Check X-Forwarded-Proto en los headers de la request
            for header_name, header_value in scope.get("headers", []):
                if header_name == b"x-forwarded-proto" and header_value == b"https":
                    is_https = True
                    break

        async def _send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing_names = {h[0].lower() for h in headers}
                for name, value in self._base_headers:
                    if name not in existing_names:
                        headers.append((name, value))
                if is_https and b"strict-transport-security" not in existing_names:
                    headers.append(self._hsts_header)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_with_security_headers)


class _BodyTooLargeError(Exception):
    """Señal interna para abortar el pipeline cuando el body excede el límite."""


class _MaxBodyMiddleware:
    """Rechaza requests con body > 1 MB usando raw ASGI.

    Comprueba Content-Length (fast path) y acumula tamaño en streaming
    (slow path) sin buffering completo del body.

    Las subidas de un adjunto y de un documento de la biblioteca son las únicas
    rutas cuyo cuerpo es un fichero: su tope es el del adjunto. Con el de 1 MB,
    el 413 salía de aquí antes de llegar a la ruta y ningún fichero mayor podía
    subirse.
    """

    _MAX_BYTES = 1 * 1024 * 1024  # 1 MB
    _RUTA_FICHEROS = re.compile(
        r"^/api/v1/(?:pursuits/\d+/adjuntos|organizations/\d+/documentos)/?$"
    )
    # RFC 7807 como el resto de la API. El 413 se emite en ASGI crudo (el body
    # se corta antes de llegar al router, así que no hay exception handler que
    # lo formatee), pero el contrato que ve el cliente es el mismo: un
    # `application/problem+json` con type/title/status.
    _413_BODY = (
        b'{"type":"https://licitaciones-sap/errors/payload-too-large",'
        b'"title":"Payload Too Large","status":413,'
        b'"detail":"Request body demasiado grande (m\\u00e1x. 1 MB)."}'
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

        # Slow path: para requests con body, envolver receive para contar bytes
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            body_size = 0
            cortado = False
            respuesta_empezada = False

            async def limiting_receive() -> Message:
                nonlocal body_size, cortado
                message = await receive()
                if message.get("type") == "http.request":
                    body_size += len(message.get("body", b""))
                    if body_size > max_bytes:
                        cortado = True
                        raise _BodyTooLargeError
                return dict(message)

            # El _BodyTooLargeError no siempre sale de la app: FastAPI envuelve lo
            # que salte al leer el cuerpo de una ruta con parámetro de cuerpo en
            # HTTPException(400, "There was an error parsing the body"), y su
            # manejador responde ese 400. Por eso, cortado el cuerpo, se descarta
            # lo que la app responda y el cliente recibe el 413. Si la app ya había
            # empezado a responder antes del corte, el status no se puede cambiar:
            # su respuesta pasa tal cual y, si el _BodyTooLargeError llega hasta
            # aquí, se relanza en vez de mandar un segundo `http.response.start`.
            async def send_hasta_el_corte(message: Message) -> None:
                nonlocal respuesta_empezada
                if cortado and not respuesta_empezada:
                    return
                if message["type"] == "http.response.start":
                    respuesta_empezada = True
                await send(message)

            try:
                await self.app(scope, limiting_receive, send_hasta_el_corte)
            except _BodyTooLargeError:
                if respuesta_empezada:
                    raise
            if cortado and not respuesta_empezada:
                await self._send_413(send, max_bytes)
        else:
            await self.app(scope, receive, send)

    async def _send_413(self, send: Send, max_bytes: int = _MAX_BYTES) -> None:
        cuerpo = self._413_BODY.replace(b"1 MB", f"{max_bytes // (1024 * 1024)} MB".encode())
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/problem+json"),
                    (b"content-length", str(len(cuerpo)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": cuerpo})


class _RejectNulMiddleware:
    """Rechaza el byte NUL en la línea de petición (path y query string).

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

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def _tiene_nul(scope: Scope) -> bool:
        crudos: list[bytes] = [
            bytes(scope.get("query_string") or b""),
            bytes(scope.get("raw_path") or b""),
        ]
        for valor in crudos:
            if b"\x00" in valor or b"%00" in valor.lower():
                return True
        # `path` ya viene decodificado por el servidor ASGI: un %00 en la URL
        # llega aquí como \x00 aunque `raw_path` no esté disponible.
        return "\x00" in str(scope.get("path") or "")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._tiene_nul(scope):
            await self._send_400(send)
            return
        await self.app(scope, receive, send)

    async def _send_400(self, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 400,
                "headers": [
                    (b"content-type", b"application/problem+json"),
                    (b"content-length", str(len(self._400_BODY)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": self._400_BODY})
