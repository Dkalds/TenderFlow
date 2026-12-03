"""Sub-rutas de adjuntos propios de oportunidad (C6.3) bajo ``/pursuits``."""

from __future__ import annotations

from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from api.concurrency import run_db
from api.routes._pursuits_schemas import (
    PursuitAttachmentIndexableIn,
    PursuitAttachmentLink,
    PursuitAttachmentOut,
    PursuitAttachmentPolicy,
    TipoAdjuntoOut,
)
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuits import PursuitNotFoundError
from shared.identity import Principal

#: Rutas bajo ``/pursuits/adjuntos/*`` (deben declararse antes de ``/pursuits/{pursuit_id}``).
static_router = APIRouter()
router = APIRouter()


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


@static_router.get("/pursuits/adjuntos/politica", response_model=PursuitAttachmentPolicy)
async def get_adjuntos_politica(
    _ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentPolicy:
    """Si este entorno acepta adjuntos, el tope por fichero y los tipos admitidos.

    Sin organización: la lista blanca y el tope son del producto y el almacén es
    del despliegue, iguales para todos. Lo que sí depende de la organización —si
    quien mira puede subir— lo decide su rol, y la subida lo vuelve a comprobar.
    """
    from services.pursuit_attachments import politica

    # Al threadpool: resolver el almacén la primera vez construye el cliente de
    # boto3, y eso no puede correr sobre el event loop del único proceso.
    vigente = await run_db(politica)
    return PursuitAttachmentPolicy(
        almacen_disponible=vigente.almacen_disponible,
        max_bytes=vigente.max_bytes,
        tipos=[
            TipoAdjuntoOut(content_type=tipo, extensiones=list(extensiones))
            for tipo, extensiones in vigente.tipos
        ],
        indexado_max_documentos=vigente.indexado.max_documentos,
        indexado_max_bytes=vigente.indexado.max_bytes,
        indexado_tipos=list(vigente.indexado.tipos),
    )


@static_router.get(
    "/pursuits/adjuntos/{attachment_id}/enlace", response_model=PursuitAttachmentLink
)
async def get_adjunto_enlace(
    attachment_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentLink:
    """Emite un enlace de descarga **firmado y con caducidad**.

    La autorización se comprueba **aquí**, con la sesión delante; el enlace que
    sale ya no la necesita, y por eso dura diez minutos y no un día.
    """
    from services.pursuit_attachments import firmar_descarga, obtener

    try:
        fila = await run_db(
            obtener,
            int(ctx["user_id"]),
            attachment_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if fila is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")

    enlace = firmar_descarga(attachment_id)
    return PursuitAttachmentLink(path=enlace.path, expira_en=enlace.expira_en)


@static_router.get(
    "/pursuits/adjuntos/{attachment_id}/descargar",
    response_class=Response,
    responses={
        200: {"content": {"application/octet-stream": {}}, "description": "El fichero"},
        403: {"description": "Enlace caducado o firma inválida"},
        404: {"description": "No existe, o no es de tu organización"},
    },
)
async def get_adjunto_descarga(
    attachment_id: int,
    exp: int = Query(description="Caducidad del enlace (epoch); es parte de lo firmado"),
    t: str = Query(description="Firma HMAC emitida por `/enlace`"),
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> Response:
    """Sirve el binario si la firma vale y no ha caducado.

    **403 y no 410** para el enlace caducado: 410 diría que el recurso existió y
    ya no está, y el fichero sigue ahí — lo que caducó es el permiso.

    Sigue exigiendo sesión: la firma acota *qué* adjunto y *hasta cuándo*, no
    sustituye a la autenticación. Un enlace reenviado por correo no abre nada a
    quien no pertenezca ya a la organización.
    """
    from services.pursuit_attachments import descargar, verificar_descarga

    if not verificar_descarga(attachment_id, exp=exp, token=t):
        raise HTTPException(
            status_code=403,
            detail="El enlace de descarga ha caducado o su firma no es válida.",
        )

    try:
        resultado = await run_db(
            descargar,
            int(ctx["user_id"]),
            attachment_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if resultado is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")

    fila, contenido = resultado
    return Response(
        content=contenido,
        media_type=str(fila["content_type"]),
        headers={"Content-Disposition": _content_disposition(str(fila["filename"]))},
    )


@static_router.put(
    "/pursuits/adjuntos/{attachment_id}/indexable",
    response_model=PursuitAttachmentOut,
    responses={
        403: {"description": "Sin acceso a la organización, o rol de solo lectura"},
        404: {"description": "No existe, o no es de tu organización"},
        422: {"description": "Ese fichero no se puede indexar: tipo, tamaño o tope alcanzado"},
        503: {"description": "La cola de indexado no está disponible; el permiso no cambió"},
    },
)
async def put_adjunto_indexable(
    attachment_id: int,
    body: PursuitAttachmentIndexableIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentOut:
    """Levanta o baja el opt-in del RAG **para un adjunto concreto**.

    Por adjunto y no por organización: una propuesta puede llevar el CV de
    alguien y el pliego técnico en el mismo expediente, y un permiso global
    obligaría a decidir por el conjunto.

    Levantarlo encola el indexado y responde con `index_status: "pending"`;
    bajarlo borra el texto y los embeddings antes de responder. Los dos quedan
    en el rastro de auditoría de la organización.
    """
    from services.pursuit_attachments import (
        IndexadoNoDisponible,
        IndexadoRechazado,
        marcar_indexable,
    )

    try:
        fila = await run_db(
            marcar_indexable,
            int(ctx["user_id"]),
            attachment_id,
            indexable=body.indexable,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except IndexadoRechazado as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IndexadoNoDisponible as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if fila is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")
    return PursuitAttachmentOut.model_validate(fila)


@static_router.delete(
    "/pursuits/adjuntos/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_adjunto(
    attachment_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> None:
    """Retira el adjunto: deja de listarse y se borra su texto indexado.

    El binario se conserva (borrado lógico, v131).
    """
    from services.pursuit_attachments import borrar

    try:
        borrado = await run_db(
            borrar, int(ctx["user_id"]), attachment_id, organization_id=organization_id
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not borrado:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")


@router.get(
    "/pursuits/{pursuit_id}/adjuntos",
    response_model=list[PursuitAttachmentOut],
)
async def get_pursuit_adjuntos(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> list[PursuitAttachmentOut]:
    """Adjuntos propios de la oportunidad, recientes primero."""
    from services.pursuit_attachments import listar

    try:
        filas = await run_db(
            listar, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [PursuitAttachmentOut.model_validate(f) for f in filas]


@router.post(
    "/pursuits/{pursuit_id}/adjuntos",
    response_model=PursuitAttachmentOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"description": "Adjunto registrado"},
        403: {"description": "No perteneces a esa organización, o eres viewer"},
        404: {"description": "La oportunidad no existe en tu organización"},
        409: {"description": "Ese mismo fichero ya está subido aquí"},
        413: {"description": "Supera el tope por fichero o el de la organización"},
        415: {"description": "Tipo de fichero no admitido"},
        503: {"description": "No hay almacén de objetos configurado"},
    },
)
async def post_pursuit_adjunto(
    request: Request,
    pursuit_id: int,
    x_filename: str = Header(
        alias="X-Filename",
        # Tres veces los 255 del nombre guardado: codificado como URI, cada
        # carácter no ASCII ocupa hasta tres `%XX`.
        max_length=1024,
        description=(
            "Nombre original del fichero, codificado como componente de URI "
            "(`encodeURIComponent`). Se decodifica y se sanea antes de guardarlo."
        ),
    ),
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentOut:
    """Sube un adjunto: **cuerpo crudo**, no `multipart/form-data`.

    El fichero viaja como cuerpo de la petición y su nombre en `X-Filename`. Es
    una decisión, no una limitación: `multipart` obligaría a añadir
    `python-multipart` —una dependencia que este plan no pre-autoriza (D31)— para
    parsear un formato que aquí solo transportaría un campo. El cliente hace
    `fetch(url, {method: 'POST', body: file, headers: {'Content-Type': file.type,
    'X-Filename': encodeURIComponent(file.name)}})`, y el servidor recibe
    exactamente los bytes.

    El nombre va **codificado como URI** porque una cabecera HTTP solo lleva
    Latin-1: `fetch` lanza `TypeError` ante «Oferta — v2.pdf» (la raya,
    U+2014), y un nombre con tilde llegaba según cómo lo serializara cada
    cliente. Un nombre sin `%` se decodifica a sí mismo, así que el cliente que
    lo mande en claro sigue funcionando.

    El tamaño se comprueba **dos veces**: contra `Content-Length` antes de leer
    —para no traer 500 MB a memoria y rechazarlos después— y contra los bytes
    reales, porque la cabecera la escribe el cliente.
    """
    from db.repositories.pursuit_attachments import PursuitAttachmentExists
    from services.pursuit_attachments import (
        MAX_BYTES,
        AttachmentError,
        AttachmentStoreUnavailable,
        AttachmentTooLarge,
        AttachmentTypeRejected,
        subir,
    )

    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"El fichero declara {declarado} bytes y el tope es {MAX_BYTES}.",
        )

    datos = await request.body()
    content_type = request.headers.get("content-type") or ""

    try:
        fila = await run_db(
            subir,
            int(ctx["user_id"]),
            pursuit_id,
            filename=unquote(x_filename, errors="replace"),
            content_type=content_type,
            data=datos,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PursuitAttachmentExists as exc:
        raise HTTPException(
            status_code=409,
            detail="Ese mismo fichero ya está adjunto a esta oportunidad.",
        ) from exc
    except AttachmentStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AttachmentTooLarge as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except AttachmentTypeRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc
    except AttachmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if fila is None:
        raise HTTPException(status_code=404, detail="Oportunidad no encontrada.")
    return PursuitAttachmentOut.model_validate(fila)
