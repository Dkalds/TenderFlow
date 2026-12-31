"""Biblioteca de documentos de la organización (v218).

Cuelga de ``/organizations/{id}`` y no de ``/pursuits``: el documento es del
equipo y sobrevive a la oferta. Usarlo en una es copiarlo como adjunto, y eso sí
vive en ``/pursuits/{id}/adjuntos/desde-biblioteca``.

La organización llega en la ruta y la resuelve el servicio con
``alcance_resuelto``, como los adjuntos: quien no es miembro recibe 403 antes de
que se lea nada, y ``viewer`` lee y descarga pero no escribe.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from api.concurrency import run_db, run_pdf
from api.routes._ficheros import (
    NombreDeFichero,
    errores_de_fichero,
    leer_fichero,
    servir_fichero,
)
from api.routes._pursuits_schemas import PursuitAttachmentLink
from api.routes.dual_auth import require_any_auth
from api.tenancy import resolve_organization_ctx
from services import biblioteca
from services.lectura_certificado import LecturaCertificado, leer_pdf
from services.pursuit_attachments import validar
from shared.dto import DocumentoBibliotecaIn, DocumentoBibliotecaOut, TipoDocumentoBiblioteca
from shared.identity import Principal

router = APIRouter(prefix="/organizations/{organization_id}/documentos", tags=["organizations"])

_NO_ESTA = "Ese documento ya no está en la biblioteca."


@router.get("", response_model=list[DocumentoBibliotecaOut])
async def get_documentos(
    organization_id: int,
    tipo: TipoDocumentoBiblioteca | None = Query(default=None),
    ctx: Principal = Depends(require_any_auth),
) -> list[DocumentoBibliotecaOut]:
    """Los documentos de la organización, por la próxima caducidad."""
    with errores_de_fichero():
        return await run_db(biblioteca.listar, int(ctx["user_id"]), organization_id, tipo=tipo)


@router.post(
    "",
    response_model=DocumentoBibliotecaOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"description": "No perteneces a esa organización o eres viewer"},
        409: {"description": "Ese mismo fichero ya está en la biblioteca"},
        413: {"description": "Supera el tope por fichero o el de la organización"},
        415: {"description": "Tipo de fichero no admitido"},
        503: {"description": "El almacén de documentos no está disponible"},
    },
)
async def post_documento(
    request: Request,
    organization_id: int,
    x_filename: NombreDeFichero,
    x_titulo: str | None = Header(
        default=None,
        alias="X-Titulo",
        max_length=3600,
        description=(
            "Título, codificado como componente de URI; sin él, el nombre del fichero. En una "
            "cabecera y no en la query porque el de un currículo suele ser el nombre de alguien "
            "y las URL acaban en los registros de acceso."
        ),
    ),
    tipo: TipoDocumentoBiblioteca = Query(),
    vigente_hasta: date | None = Query(default=None),
    ctx: Principal = Depends(require_any_auth),
) -> DocumentoBibliotecaOut:
    """Guarda un documento: **cuerpo crudo**, igual que la subida de un adjunto."""
    content_type, datos = await leer_fichero(request)
    with errores_de_fichero():
        try:
            documento = await run_db(
                biblioteca.subir,
                int(ctx["user_id"]),
                organization_id,
                tipo=tipo,
                titulo=unquote(x_titulo, errors="replace") if x_titulo else None,
                vigente_hasta=vigente_hasta,
                filename=unquote(x_filename, errors="replace"),
                content_type=content_type,
                data=datos,
            )
        except biblioteca.DocumentoRepetido as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    if documento is None:  # pragma: no cover — borrado entre la escritura y la lectura
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    return documento


@router.post(
    "/lectura",
    response_model=LecturaCertificado,
    responses={
        403: {"description": "No perteneces a esa organización o eres viewer"},
        413: {"description": "Supera el tope por fichero"},
        415: {"description": "No es un PDF"},
    },
)
async def post_lectura_de_documento(
    request: Request,
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> LecturaCertificado:
    """Lee de un PDF qué certificado es y hasta cuándo vale. **No guarda nada.**

    Es lo que rellena el formulario antes de confirmar. Si el PDF no se deja leer
    (escaneado, con contraseña), responde con todo en ``null``.
    """
    await resolve_organization_ctx(ctx, organization_id, write=True)
    content_type, datos = await leer_fichero(request)

    def _leer() -> LecturaCertificado:
        validar(filename="certificado.pdf", content_type=content_type, size_bytes=len(datos))
        return leer_pdf(datos)

    with errores_de_fichero():
        return await run_pdf(_leer)


@router.patch("/{documento_id}", response_model=DocumentoBibliotecaOut)
async def patch_documento(
    organization_id: int,
    documento_id: int,
    body: DocumentoBibliotecaIn,
    ctx: Principal = Depends(require_any_auth),
) -> DocumentoBibliotecaOut:
    """Corrige título, tipo y vigencia. El fichero no cambia: para eso se sube otro."""
    with errores_de_fichero():
        documento = await run_db(
            biblioteca.corregir, int(ctx["user_id"]), organization_id, documento_id, body
        )
    if documento is None:
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    return documento


@router.delete("/{documento_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_documento(
    organization_id: int,
    documento_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> None:
    """Borra el fichero y su ficha, sin vuelta atrás. Lo ya adjuntado a una oferta se queda."""
    with errores_de_fichero():
        borrado = await run_db(
            biblioteca.borrar, int(ctx["user_id"]), organization_id, documento_id
        )
    if not borrado:
        raise HTTPException(status_code=404, detail=_NO_ESTA)


@router.get("/{documento_id}/enlace", response_model=PursuitAttachmentLink)
async def get_documento_enlace(
    organization_id: int,
    documento_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentLink:
    """Emite un enlace de descarga firmado, que caduca a los diez minutos."""
    with errores_de_fichero():
        enlace = await run_db(biblioteca.enlace, int(ctx["user_id"]), organization_id, documento_id)
    if enlace is None:
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    return PursuitAttachmentLink(path=enlace.path, expira_en=enlace.expira_en)


@router.get(
    "/{documento_id}/descargar",
    response_class=Response,
    responses={
        200: {"content": {"application/octet-stream": {}}, "description": "El fichero"},
        403: {"description": "Enlace caducado, firma inválida o sin acceso"},
        404: {"description": "No existe, o no es de tu organización"},
    },
)
async def get_documento_descarga(
    organization_id: int,
    documento_id: int,
    exp: int = Query(description="Caducidad del enlace (epoch); es parte de lo firmado"),
    t: str = Query(description="Firma HMAC emitida por `/enlace`"),
    ctx: Principal = Depends(require_any_auth),
) -> Response:
    """Sirve el binario si la firma vale, no ha caducado y quien pide es miembro."""
    if not biblioteca.verificar_descarga(documento_id, exp=exp, token=t):
        raise HTTPException(
            status_code=403,
            detail="El enlace de descarga ha caducado o su firma no es válida.",
        )
    with errores_de_fichero():
        resultado = await run_db(
            biblioteca.descargar, int(ctx["user_id"]), organization_id, documento_id
        )
    if resultado is None:
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    fila, contenido = resultado
    return servir_fichero(contenido, content_type=fila["content_type"], filename=fila["filename"])
