"""Familia **documentos**: los adjuntos del expediente y su paginación.

Listado de documentos, la página concreta de un pliego con la cita localizada,
y el reporte de un dato erróneo —que vive aquí porque lo que se reporta casi
siempre viene de un documento—.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Response,
    status,
)
from pydantic import BaseModel, Field

from api.concurrency import run_cpu, run_db
from api.identidad import id_vigente, resolver_id_externo
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import _doc_repo
from observability.logging import get_logger
from services.cambios_pliego import CambiosPliego, comparar_material, leer_material
from services.rag.paginas import PaginaDocumento, get_pagina
from services.reportes_dato import COLA_POR_TIPO, TipoReporte, registrar_reporte
from shared.dto import (
    SafeStr,
)
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


# ── /licitaciones/{id_externo}/documentos ─────────────────────────────────


class DocumentoSummary(BaseModel):
    id: int
    tipo: str
    uri: str
    filename: str | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    status: str
    created_at: str | None = None
    #: Última descarga comprobada contra el origen, no una reextracción local.
    comprobado_at: str | None = None
    #: PLACSP ha anunciado el documento pero todavía no lo sirve: lo referencia
    #: desde el anuncio de licitación y su enlace contesta 500 hasta que publica
    #: el pliego. No es un enlace caducado, y la ficha no debe ofrecerlo como
    #: si abriera (``DocumentosRepository.list_by_licitacion``).
    sin_publicar: bool = False
    #: Cuándo la plataforma de origen dejó de listarlo (ISO UTC): lo retiró o lo
    #: sustituyó. ``None`` mientras sigue vigente. Un retirado no alimenta la
    #: ficha, el asistente ni la búsqueda; sale aquí, detrás de los vigentes,
    #: para enseñarlo aparte y para resolver la cita de una ficha anterior.
    retirado_at: str | None = None


# `PaginatedResponse` y `CursorPaginatedResponse` viven en `shared/dto/`
# (contrato de paginación común del API). Se importan arriba: la forma que
# estas rutas ya usaban es la que ahora comparten las demás.


class DocumentosResult(BaseModel):
    """Adjuntos (pliegos) de una licitación, sin el texto extraído."""

    id_externo: str
    items: list[DocumentoSummary]
    #: Última comprobación del listado de adjuntos en el portal de origen.
    comprobado_at: str | None = None


@router.get(
    "/licitaciones/{id_externo:path}/documentos",
    summary="Documentos (pliegos) referenciados por una licitación",
    responses={401: {"description": "API key inválida"}},
)
async def get_documentos(
    # Techo en HTTP sin `offset` en la query: `DocumentosResult` lleva
    # `id_externo` (no es `Pagina[T]`) y `check_api_convencion.py` exige
    # `Pagina[T]` cuando la query expone `offset`. El repositorio sí soporta
    # `limit` y `offset`.
    limit: int = Query(default=200, ge=1, le=500),
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> DocumentosResult:
    """Metadatos de los adjuntos (pliegos) parseados del CODICE/UBL para esta
    licitación — sin el texto extraído, que solo usa internamente el pipeline
    RAG ("Preguntar al copilot"). Lista vacía si aún no se procesó ningún
    documento (no todas las fuentes/licitaciones tienen adjuntos parseados).

    Los de una republicación confirmada (un anuncio TED del mismo contrato) son
    los de su canónica: TED no trae adjuntos, y son los que cita su ficha.

    Los que la plataforma retiró o sustituyó salen al final con ``retirado_at``.
    """
    from services.dedupe import expediente_del_pliego

    pliego = await run_db(expediente_del_pliego, id_externo)
    items = await run_db(
        _doc_repo.list_by_licitacion,
        pliego,
        incluir_retirados=True,
        limit=limit,
    )
    return DocumentosResult(
        id_externo=id_externo,
        items=[DocumentoSummary.model_validate(d) for d in items],
        comprobado_at=items[0].get("listado_comprobado_at") if items else None,
    )


@router.get(
    "/licitaciones/{id_externo:path}/cambios-pliego",
    summary="Qué cambió en el pliego y en el anuncio desde que se publicó",
    responses={401: {"description": "Autenticación inválida"}},
)
async def get_cambios_pliego(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> CambiosPliego:
    """CU-47: cada documento rectificado frente a la versión que sustituyó.

    Cláusulas añadidas, quitadas y modificadas con la página de cada versión,
    los documentos que llegaron después sin sustituir a ninguno y los cambios de
    fecha límite e importe del anuncio. Lo que no se puede emparejar o comparar
    sale dicho, no omitido.
    """
    material = await run_db(leer_material, id_externo)
    # `difflib` sobre pliegos de cientos de páginas: fuera del pool de lecturas.
    return await run_cpu(comparar_material, material)


class ReporteDatoBody(BaseModel):
    """Un aviso de que algo del expediente está mal."""

    tipo: TipoReporte
    #: Texto libre y opcional. Va a la nota del reporte y **no** a la
    #: telemetría: es del usuario y habla de un expediente concreto.
    comentario: SafeStr | None = Field(default=None, max_length=2000)


class ReporteDatoResult(BaseModel):
    """Acuse del reporte, con la cola que lo va a revisar."""

    id_externo: str
    tipo: str
    #: A qué revisión llega (`ml_feedback`, `dedupe`, `empresas`). Se devuelve
    #: para que la consola pueda decir «lo revisa el equipo de datos» en vez de
    #: un «gracias» sin contenido.
    cola: str
    created_at: str


async def _id_reportable(
    id_externo: Annotated[str, Path(max_length=120)], response: Response
) -> str:
    """Como ``resolver_id_externo``, con el largo que admiten favoritos y descartes."""
    return await id_vigente(id_externo, response)


@router.post(
    "/licitaciones/{id_externo:path}/reportes",
    status_code=status.HTTP_201_CREATED,
    summary="Reportar un dato incorrecto de un expediente",
    responses={
        401: {"description": "Autenticación inválida"},
        409: {"description": "Ya tienes abiertos todos los reportes que caben"},
    },
)
async def post_reporte_dato(
    body: ReporteDatoBody,
    ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(_id_reportable),
) -> ReporteDatoResult:
    """F6.2 — «este dato está mal», desde la ficha.

    No comprueba que el expediente exista: la corrección más valiosa es
    justamente la de una fila que no debería estar, y un 404 aquí convertiría
    un reporte legítimo en un error del usuario.

    Repetir uno que sigue abierto devuelve el que ya había.
    """
    user_id = ctx.get("user_id")
    creado = await run_db(
        registrar_reporte,
        id_externo=id_externo,
        tipo=body.tipo,
        comentario=body.comentario,
        user_id=int(user_id) if user_id is not None else None,
    )
    return ReporteDatoResult(
        id_externo=id_externo,
        tipo=body.tipo,
        cola=COLA_POR_TIPO[body.tipo],
        created_at=creado,
    )


@router.get(
    "/licitaciones/{id_externo:path}/documentos/{documento_id}/paginas/{page_number}",
    summary="Página de un pliego o de un acta de la mesa, con el fragmento de la cita localizado",
    responses={
        401: {"description": "Autenticación inválida"},
        404: {"description": "La página no existe para ese documento y licitación"},
    },
)
async def get_pagina_documento(
    id_externo: str,
    documento_id: int,
    page_number: int,
    response: Response,
    inicio: int | None = Query(
        default=None, ge=0, description="Offset absoluto de inicio de la cita"
    ),
    fin: int | None = Query(default=None, ge=0, description="Offset absoluto de fin de la cita"),
    _ctx: Principal = Depends(require_any_auth),
) -> PaginaDocumento:
    """F2.5 — el texto de una página del pliego o del acta de la mesa, y dónde cae la cita.

    Con `inicio` y `fin` (los `EvidenceRef.start_offset`/`end_offset` de la
    ficha) la respuesta trae los índices **ya relativos a esta página**. Unos
    offsets incoherentes no son un error del usuario: la página se devuelve
    entera y sin resaltar, y `resaltado_omitido` dice por qué.
    """
    # Aquí y no como dependencia: el orden de los parámetros de ruta es
    # contrato (OpenAPI → SDK) y el id va el primero.
    id_externo = await id_vigente(id_externo, response)
    pagina = await run_db(
        get_pagina,
        id_externo,
        documento_id,
        page_number,
        inicio=inicio,
        fin=fin,
    )
    if pagina is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No hay texto extraído para esa página de ese documento.",
        )
    return pagina
