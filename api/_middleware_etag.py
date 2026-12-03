"""Middleware ASGI de caché HTTP (ETag débil y respuestas 304 Not Modified)."""

from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from shared.etag import coincide_if_none_match

# RFC 7232 §4.1: un 304 debe repetir las cabeceras que habrían acompañado al
# 200 y que el cliente necesita para interpretar la respuesta cacheada.
_NOT_MODIFIED_PRESERVED_HEADERS = frozenset(
    {"vary", "x-request-id", "x-correlation-id", "content-language"}
)

# `Vary` no es opcional desde el momento en que el middleware decide el
# `Cache-Control` leyendo cabeceras de la **petición**: sin declararlo, un CDN
# o un proxy intermedio no sabe que la respuesta depende de ellas y puede
# servirle a un visitante anónimo la copia cacheada de uno autenticado. Se
# emite siempre, también en el 304, porque la dependencia existe igualmente en
# ese camino.
_VARY = "Cookie, X-API-Key"


def _cabeceras_etiquetadas(
    crudas: list[tuple[bytes, bytes]], *, etag: str | None, cache_control: str | None
) -> dict[str, str]:
    """Cabeceras del 200 etiquetado, como las componía la versión anterior.

    Parte de ``dict(response.headers)`` —una entrada por nombre, en minúsculas—
    y le añade ``ETag`` (si hay que ponerla), ``Cache-Control`` y ``Vary`` con
    clave capitalizada. Como las del handler quedaron en minúscula, las nuevas
    son claves **aparte**: si el handler fijó su propio ``Cache-Control`` (la
    superficie ``/publico/*`` pone ``public, max-age=300, …``), la respuesta
    sale con los dos y, por RFC 9111 §4.2.1, manda el más restrictivo. La
    versión anterior hacía exactamente eso —su ``headers.get("Cache-Control",
    …)`` nunca encontraba la clave del handler— y aquí se conserva tal cual:
    cambiarlo decide la cacheabilidad de la superficie pública en el CDN, y eso
    no es una optimización de rendimiento.
    """
    cabeceras = dict(Headers(raw=crudas))
    if etag is not None:
        cabeceras["ETag"] = etag
    # Para el JSON que sí lleva ETag, `private` mantiene fuera a los cachés
    # compartidos y `no-cache` obliga a revalidar en cada uso — el 304 sigue
    # siendo válido, y es justo el punto de haber calculado el ETag.
    cabeceras["Cache-Control"] = cache_control or "no-cache"
    cabeceras["Vary"] = _VARY
    return cabeceras


def _a_crudas(cabeceras: dict[str, str]) -> list[tuple[bytes, bytes]]:
    """``dict`` de cabeceras a la lista ASGI, igual que ``Response.init_headers``."""
    return [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in cabeceras.items()]


def _no_modificado(
    crudas: list[tuple[bytes, bytes]], *, etag: str, cache_control: str | None
) -> Response:
    """El 304 que corresponde a una respuesta cuya ETag nombra el cliente."""
    # El 304 conserva las cabeceras de correlación/seguridad de la
    # respuesta original: son las mismas que el cliente habría recibido
    # con un 200, y perderlas rompía el rastro de la petición.
    not_modified = {
        k: v for k, v in Headers(raw=crudas).items() if k.lower() in _NOT_MODIFIED_PRESERVED_HEADERS
    }
    not_modified["ETag"] = etag
    not_modified["Cache-Control"] = cache_control or "no-cache"
    not_modified["Vary"] = _VARY
    return Response(status_code=304, headers=not_modified)


class ETagMiddleware:
    """Añade ``ETag`` a respuestas GET 200 y responde 304 si ``If-None-Match`` coincide.

    Sólo actúa sobre respuestas ``Content-Type: application/json``. La etiqueta
    es débil (``W/"…"``) y la calcula :func:`shared.etag.etag_debil`.

    **Respuestas que ya traen ``ETag``** (contrato con ``shared/cache.py``): la
    caché de respuestas adjunta la etiqueta calculada al guardar la entrada. Se
    respeta tal cual: el cuerpo no se retiene ni se hashea; si ``If-None-Match``
    la nombra se responde 304 (mismas cabeceras que el 304 de siempre) y, si no,
    la respuesta pasa con las cabeceras de caché de este middleware.

    **Respuestas sin ``ETag``**: se hashea el cuerpo, igual que antes. Solo si
    llega en **un único mensaje** —lo que emite un ``JSONResponse``— y no pasa de
    ``max_bytes``; un cuerpo mayor pasa intacto, sin ETag.

    **Streams:** nunca se retienen. Lo que no es JSON (SSE, exports CSV/XLSX/PDF,
    zip) pasa en cuanto llega, y un JSON troceado (``more_body=True`` en el
    primer mensaje) se trata como stream, sin ETag. La versión con
    ``BaseHTTPMiddleware`` acumulaba hasta 512 KB de cualquier GET JSON antes de
    soltar un byte; ahora lo único que se retiene es el ``http.response.start``
    hasta que llega el primer trozo del cuerpo, que en un ``JSONResponse`` es el
    mensaje siguiente.

    **Tráfico autenticado.** Hasta 2026-08 una petición con cookie o API key
    salía por un atajo que ponía ``private, no-store`` y devolvía la respuesta
    *sin* ETag. Como prácticamente todos los endpoints exigen autenticación, el
    middleware no emitía un solo ETag en producción: se pagaba el coste de
    bufferizar el cuerpo de cada GET JSON a cambio de nada. Ahora esas
    respuestas llevan ``private, no-cache``, que sigue impidiendo que un caché
    compartido las guarde y además permite la revalidación con 304 — que es
    justo donde está el ahorro de ancho de banda para un SPA que repregunta.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int = 512 * 1024,  # 512 KB
    ) -> None:
        self.app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return

        peticion = Headers(scope=scope)
        # Una respuesta solicitada con cookie o API key puede contener estado
        # personalizado; ningún cache compartido debe conservarla.
        autenticada = bool(peticion.get("cookie") or peticion.get("x-api-key"))
        cache_control = "private, no-cache" if autenticada else None
        if_none_match = peticion.get("if-none-match", "")

        # Estado de la respuesta que sale de la app:
        retenido: Message | None = None  # `http.response.start` a la espera del cuerpo
        paso = False  # decidido: lo que llegue se reenvía tal cual
        descartar = False  # sustituida por un 304: el cuerpo de la app no sale

        async def enviar(message: Message) -> None:
            nonlocal retenido, paso, descartar
            if paso:
                await send(message)
                return
            if descartar:
                return
            tipo = message["type"]

            if tipo == "http.response.start":
                crudas = list(message.get("headers", []))
                cabeceras = Headers(raw=crudas)
                es_json = "application/json" in cabeceras.get("content-type", "")
                if message["status"] != 200 or not es_json:
                    paso = True
                    await send(self._sin_etiqueta(message, crudas, autenticada))
                    return
                etag_previa = cabeceras.get("etag")
                if etag_previa is not None:
                    if coincide_if_none_match(etag_previa, if_none_match):
                        descartar = True
                        await _no_modificado(crudas, etag=etag_previa, cache_control=cache_control)(
                            scope, receive, send
                        )
                        return
                    paso = True
                    etiquetadas = _cabeceras_etiquetadas(
                        crudas, etag=None, cache_control=cache_control
                    )
                    await send({**message, "headers": _a_crudas(etiquetadas)})
                    return
                retenido = message
                return

            if tipo == "http.response.body" and retenido is not None:
                inicio, retenido = retenido, None
                await self._responder_con_cuerpo(
                    inicio, message, autenticada, cache_control, if_none_match, scope, receive, send
                )
                # Tras un cuerpo completo la app no debería mandar nada más; si
                # era un stream, el resto se reenvía sin tocar.
                paso = True
                return

            await send(message)

        await self.app(scope, receive, enviar)

    async def _responder_con_cuerpo(
        self,
        inicio: Message,
        primero: Message,
        autenticada: bool,
        cache_control: str | None,
        if_none_match: str,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Decide qué sale para un GET 200 JSON sin ETag previa, ya con su primer trozo."""
        crudas = list(inicio.get("headers", []))
        cuerpo: bytes = primero.get("body", b"")

        if primero.get("more_body", False):
            # Un stream: se suelta ya y no se etiqueta.
            await send(self._sin_etiqueta(inicio, crudas, autenticada))
            await send(primero)
            return

        if len(cuerpo) > self._max_bytes:
            # Demasiado grande: pasa sin ETag, pero conserva las cabeceras de
            # caché privada y Vary que impiden guardar una respuesta autenticada
            # en un caché compartido.
            await send(self._sin_etiqueta(inicio, crudas, autenticada))
            await send(primero)
            return

        import api.middleware as _mw

        etag = _mw.etag_debil(cuerpo)
        if coincide_if_none_match(etag, if_none_match):
            await _no_modificado(crudas, etag=etag, cache_control=cache_control)(
                scope, receive, send
            )
            return

        etiquetada = Response(
            content=cuerpo,
            status_code=200,
            headers=_cabeceras_etiquetadas(crudas, etag=etag, cache_control=cache_control),
        )
        await etiquetada(scope, receive, send)

    @staticmethod
    def _sin_etiqueta(
        inicio: Message, crudas: list[tuple[bytes, bytes]], autenticada: bool
    ) -> Message:
        """``http.response.start`` de lo que no lleva ETag (no-200, no-JSON, streams).

        Conserva el ``private, no-store`` de siempre: sin revalidación posible,
        lo correcto es no guardarlo en ningún sitio.
        """
        cabeceras = MutableHeaders(raw=crudas)
        if autenticada:
            cabeceras["Cache-Control"] = "private, no-store"
        cabeceras["Vary"] = _VARY
        return {**inicio, "headers": cabeceras.raw}
