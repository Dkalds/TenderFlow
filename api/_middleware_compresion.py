"""Compresión de respuestas, salvo las que ya vienen comprimidas."""

from __future__ import annotations

from collections.abc import Callable

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: Prefijos de ``Content-Type`` que ya son un formato comprimido: lo que sirven
#: los exports, los adjuntos y la biblioteca (``services.pursuit_attachments.TIPOS_PERMITIDOS``).
#: DOCX, XLSX, PPTX y OpenDocument son ZIP por dentro. Los de Office antiguo
#: (``application/msword``…) no lo son y se comprimen.
_YA_COMPRIMIDOS = (
    "application/octet-stream",
    "application/pdf",
    "application/vnd.oasis.opendocument.",
    "application/vnd.openxmlformats-officedocument.",
    "application/zip",
    "image/jpeg",
    "image/png",
)


class CompresionMiddleware:
    """Pone ``compresor`` (Brotli o GZip) solo a lo que se puede reducir.

    ``brotli_asgi`` comprime en el event loop, que es uno para toda la API: un
    adjunto de 25 MB la dejaba parada unos 200 ms para salir igual de grande. Su
    ``excluded_handlers`` filtra por ruta, y la misma ruta sirve CSV y XLSX, así
    que se decide al ver el ``Content-Type`` de la respuesta: si ya viene
    comprimida, sus mensajes van directos al ``send`` de fuera del compresor.
    """

    def __init__(self, app: ASGIApp, *, compresor: Callable[[ASGIApp], ASGIApp]) -> None:
        self.app = app
        self._compresor = compresor

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def app_que_elige(scope: Scope, receive: Receive, comprimir: Send) -> None:
            destino = comprimir

            async def enviar(message: Message) -> None:
                nonlocal destino
                if message["type"] == "http.response.start":
                    tipo = Headers(raw=message.get("headers", [])).get("content-type", "")
                    if tipo.lower().startswith(_YA_COMPRIMIDOS):
                        destino = send
                await destino(message)

            await self.app(scope, receive, enviar)

        await self._compresor(app_que_elige)(scope, receive, send)
