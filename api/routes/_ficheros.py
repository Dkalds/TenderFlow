"""Subir y servir ficheros propios: lo común a los adjuntos y a la biblioteca."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from urllib.parse import quote

from fastapi import Header, HTTPException, Request, Response, status

from services.organizations import OrganizationAccessError, OrganizationPermissionError

#: Cabecera con el nombre original, codificado como componente de URI.
NombreDeFichero = Annotated[
    str,
    Header(
        alias="X-Filename",
        # Tres veces los 255 del nombre guardado: codificado como URI, cada
        # carácter no ASCII ocupa hasta tres `%XX`.
        max_length=1024,
        description=(
            "Nombre original del fichero, codificado como componente de URI "
            "(`encodeURIComponent`). Se decodifica y se sanea antes de guardarlo."
        ),
    ),
]


async def leer_fichero(request: Request) -> tuple[str, bytes]:
    """``(content_type, bytes)`` de una subida con el fichero como cuerpo crudo.

    El tamaño se comprueba **dos veces**: aquí, contra `Content-Length` y antes de
    leer —para no traer 500 MB a memoria y rechazarlos después—, y en el servicio
    contra los bytes reales, porque la cabecera la escribe el cliente.
    """
    from services.pursuit_attachments import MAX_BYTES

    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"El fichero declara {declarado} bytes y el tope es {MAX_BYTES}.",
        )
    datos = await request.body()
    return request.headers.get("content-type") or "", datos


@contextmanager
def errores_de_fichero() -> Iterator[None]:
    """Traduce los rechazos del servicio a su código HTTP.

    El 422 general va **después** de los concretos: si no, un fichero grande
    saldría por él.
    """
    from services.pursuit_attachments import (
        AttachmentError,
        AttachmentStoreUnavailable,
        AttachmentTooLarge,
        AttachmentTypeRejected,
    )
    from shared.object_store import ObjectStoreError

    try:
        yield
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AttachmentStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ObjectStoreError as exc:
        # Su mensaje lleva la clave del objeto: al cliente, uno propio.
        raise HTTPException(
            status_code=503,
            detail="El almacén de documentos no responde. Inténtalo otra vez en unos minutos.",
        ) from exc
    except AttachmentTooLarge as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except AttachmentTypeRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc
    except AttachmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def servir_fichero(contenido: bytes, *, content_type: str, filename: str) -> Response:
    """La descarga, siempre como ``attachment``."""
    return Response(
        content=contenido,
        media_type=content_type,
        headers={"Content-Disposition": _content_disposition(filename)},
    )


def _content_disposition(nombre: str) -> str:
    """``attachment`` con el nombre en ASCII y, entero, en ``filename*`` (RFC 5987).

    Las cabeceras de respuesta viajan en Latin-1: un ``filename="Oferta Łódź.pdf"``
    a secas no se puede ni escribir y la descarga respondía 500. El nombre
    saneado admite cualquier letra (``\\w`` Unicode), así que no basta con
    confiar en él. El navegador prefiere ``filename*``; el ``filename`` en ASCII
    queda para quien no lo entienda.
    """
    ascii_ = nombre.encode("ascii", "replace").decode("ascii").replace('"', "_")
    return f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre, safe='')}"
