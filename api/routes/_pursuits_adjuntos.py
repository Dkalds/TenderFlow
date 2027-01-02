"""Sub-rutas de adjuntos propios de oportunidad (C6.3) bajo ``/pursuits``."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from api.concurrency import run_db
from api.routes._ficheros import (
    NombreDeFichero,
    errores_de_fichero,
    leer_fichero,
    servir_fichero,
)
from api.routes._pursuits_schemas import (
    PursuitAttachmentFromLibraryIn,
    PursuitAttachmentIndexableIn,
    PursuitAttachmentLink,
    PursuitAttachmentOut,
    PursuitAttachmentPolicy,
    TipoAdjuntoOut,
)
from api.routes.dual_auth import require_any_auth
from shared.dto import RevisarDocumentoIn, RevisionDocumento
from shared.identity import Principal, sujeto_del_principal

#: Rutas bajo ``/pursuits/adjuntos/*`` (deben declararse antes de ``/pursuits/{pursuit_id}``).
static_router = APIRouter()
router = APIRouter()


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

    fila = await run_db(
        obtener,
        int(ctx["user_id"]),
        attachment_id,
        organization_id=organization_id,
    )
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

    resultado = await run_db(
        descargar,
        int(ctx["user_id"]),
        attachment_id,
        organization_id=organization_id,
    )
    if resultado is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")

    fila, contenido = resultado
    return servir_fichero(contenido, content_type=fila["content_type"], filename=fila["filename"])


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
    except IndexadoRechazado as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IndexadoNoDisponible as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if fila is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")
    return PursuitAttachmentOut.model_validate(fila)


@static_router.post(
    "/pursuits/adjuntos/{attachment_id}/revision",
    response_model=RevisionDocumento,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {"description": "Sin acceso a la organización, o rol de solo lectura"},
        404: {"description": "No existe, o no es de tu organización"},
        429: {"description": "La organización ya tiene demasiado trabajo en cola"},
        503: {"description": "La cola no está disponible; no se pidió nada"},
    },
)
async def post_adjunto_revision(
    attachment_id: int,
    body: RevisarDocumentoIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> RevisionDocumento:
    """Pide revisar el documento contra su pliego antes de presentarlo.

    Responde `estado: "pendiente"`: lo lee el worker. El resultado queda en el
    adjunto y sale en `GET /pursuits/{id}/kit/control`.
    """
    from services.revision_oferta import RevisionNoDisponible, pedir

    try:
        revision = await run_db(
            pedir,
            int(ctx["user_id"]),
            attachment_id,
            body,
            organization_id=organization_id,
            budget_subject=sujeto_del_principal(ctx),
        )
    except RevisionNoDisponible as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if revision is None:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado.")
    return revision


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

    borrado = await run_db(
        borrar, int(ctx["user_id"]), attachment_id, organization_id=organization_id
    )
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

    filas = await run_db(listar, int(ctx["user_id"]), pursuit_id, organization_id=organization_id)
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
    x_filename: NombreDeFichero,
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
    """
    from services.pursuit_attachments import subir

    content_type, datos = await leer_fichero(request)
    with _errores_de_adjunto():
        fila = await run_db(
            subir,
            int(ctx["user_id"]),
            pursuit_id,
            filename=unquote(x_filename, errors="replace"),
            content_type=content_type,
            data=datos,
            organization_id=organization_id,
        )
    if fila is None:
        raise HTTPException(status_code=404, detail="Oportunidad no encontrada.")
    return PursuitAttachmentOut.model_validate(fila)


@router.post(
    "/pursuits/{pursuit_id}/adjuntos/desde-biblioteca",
    response_model=PursuitAttachmentOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"description": "No perteneces a esa organización, o eres viewer"},
        404: {"description": "La oportunidad o el documento no son de tu organización"},
        409: {"description": "Ese mismo fichero ya está adjunto aquí"},
        413: {"description": "Supera el tope de la organización"},
        503: {"description": "El almacén de documentos no está disponible"},
    },
)
async def post_pursuit_adjunto_desde_biblioteca(
    pursuit_id: int,
    body: PursuitAttachmentFromLibraryIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitAttachmentOut:
    """Copia un documento de la biblioteca de la organización como adjunto.

    Es una copia: borrar después el original no toca la oferta. El fichero no
    vuelve a pasar por el navegador.
    """
    from services.biblioteca import adjuntar

    with _errores_de_adjunto():
        fila = await run_db(
            adjuntar,
            int(ctx["user_id"]),
            pursuit_id,
            body.documento_id,
            organization_id=organization_id,
        )
    if fila is None:
        raise HTTPException(status_code=404, detail="Ese documento ya no está en la biblioteca.")
    return PursuitAttachmentOut.model_validate(fila)


@contextmanager
def _errores_de_adjunto() -> Iterator[None]:
    """Los rechazos de :func:`errores_de_fichero` y los de colgarlo de una oportunidad."""
    from db.repositories.pursuit_attachments import PursuitAttachmentExists

    try:
        with errores_de_fichero():
            yield
    except PursuitAttachmentExists as exc:
        raise HTTPException(
            status_code=409,
            detail="Ese mismo fichero ya está adjunto a esta oportunidad.",
        ) from exc
