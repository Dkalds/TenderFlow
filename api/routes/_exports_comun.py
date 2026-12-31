"""Lo que comparten las rutas de ``api/routes/exports.py`` y sus submódulos."""

from __future__ import annotations

from fastapi.responses import Response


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
