"""Lo que comparten las rutas de ``api/routes/exports.py`` y sus submódulos."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from fastapi import HTTPException, status
from fastapi.responses import Response

from api.scopes import has_scope


def _exigir_lectura_del_tablero(user: Mapping[str, object]) -> None:
    """Una API key que exporta el tablero necesita además `pursuits:read`.

    `/exports` solo pide `exports:read` (`api/scopes.py`), pero
    `?recurso=pursuits` y `/exports/crm` devuelven el pipeline entero que
    `/pursuits` protege con `pursuits:read`: sin esto, `exports:read` saltaba
    esa protección. Las sesiones no pasan por aquí: no llevan scopes.
    """
    scopes = user.get("scopes")
    if user.get("auth_method") == "api_key" and not (
        isinstance(scopes, Iterable) and has_scope(scopes, "pursuits:read")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado. Exportar el tablero requiere también el scope pursuits:read.",
        )


def _adjunto(contenido: bytes, media_type: str, filename: str) -> Response:
    """El fichero ya generado, como adjunto y en un único cuerpo.

    Hasta 2026-10 se servía con ``StreamingResponse(io.BytesIO(...))``: iterar
    un ``BytesIO`` da líneas, y Starlette despacha cada una a un hilo, así que
    un CSV de 50 000 filas eran 50 000 saltos al threadpool y otros tantos
    envíos ASGI por toda la pila de middlewares. Los bytes ya están en memoria;
    con ``Response`` sale entero y con ``Content-Length``.
    """
    return Response(
        content=contenido,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
