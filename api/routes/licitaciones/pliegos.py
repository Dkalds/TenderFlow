"""Familia **pliegos**: extracción de la ficha técnica y lo que cuesta dinero.

Leer la ficha es barato; extraerla llama al proveedor LLM, descarga PDF y
sobrescribe lo vigente. Por eso estas rutas comparten tope de peticiones con
``/ask`` y son las únicas de la casa que atribuyen gasto
(``shared.identity.sujeto_del_principal``). El guion de oferta entra aquí por lo
mismo: trabajo caro sobre el pliego.

``/condiciones-oficiales`` vive aquí por vecindad, no por coste: es la lectura
barata de lo que la publicación oficial dice de las mismas familias que la
ficha (criterios, garantías, solvencia), y la pestaña Encaje pide las dos.
"""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
    status,
)
from pydantic import BaseModel

from api.concurrency import run_db, run_io
from api.identidad import resolver_id_externo
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import (
    _lic_repo,
)
from api.scopes import organizacion_para_citas
from api.tenancy import require_organization
from observability.logging import get_logger
from services.rag.guion_oferta import (
    GuionOferta,
    con_citas_de_organizacion,
    generar_guion,
    guion_pdf,
)
from services.rag.memoria_docx import CONTENT_TYPE_DOCX, memoria_docx
from shared.dto import CondicionesOficiales
from shared.identity import Principal, sujeto_del_principal
from shared.tender_facts import TenderFactSheetRecord

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


@router.post(
    "/licitaciones/{id_externo:path}/guion",
    summary="Guion de la oferta técnica: esquema de puntos con citas al pliego",
    responses={
        401: {"description": "Autenticación inválida"},
        429: {"description": "Presupuesto LLM agotado o IA apagada"},
    },
)
async def post_guion_oferta(
    ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> GuionOferta:
    """F2.6 — sólo esquema, nunca prosa (D33).

    `POST` y no `GET` porque genera: cuesta una llamada al LLM y consume
    presupuesto. Devuelve 200 con `sin_guion` cuando no hay criterios
    extraídos o no hay texto de pliegos — que no es un error del usuario.

    El presupuesto se ata al mismo sujeto opaco que el resto de superficies
    LLM (`sujeto_del_principal`), nunca el email.

    Cada criterio trae además `citas_organizacion`: extractos literales de los
    documentos que la organización activa marcó indexables (ADR-040). Se buscan
    en cada petición y no se guardan con el guion, que es común a todas.
    """
    from llm.budget import bind_budget_org, bind_budget_subject

    def _trabajo() -> GuionOferta:
        bind_budget_subject(sujeto_del_principal(ctx))
        bind_budget_org(str(ctx["organization_id"]))
        guion = generar_guion(id_externo)
        # Mismo criterio que `/ask`: una clave de API sin `pursuits:read` recibe
        # el guion, que es del pliego, pero no extractos de los adjuntos.
        organizacion = organizacion_para_citas(ctx)
        return guion if organizacion is None else con_citas_de_organizacion(guion, organizacion)

    return await run_db(_trabajo)


@router.get(
    "/licitaciones/{id_externo:path}/guion.pdf",
    # `response_class`: la respuesta es el fichero. Mismo patrón que
    # `GET /pursuits/{id}/ficha.pdf` y `api/routes/exports.py`.
    response_class=Response,
    summary="Guion de la oferta técnica en PDF (el ya generado; no llama al LLM)",
    responses={
        200: {"content": {"application/pdf": {}}, "description": "El PDF"},
        401: {"description": "Autenticación inválida"},
        404: {"description": "No hay guion generado para el estado vigente del pliego"},
    },
)
async def get_guion_oferta_pdf(
    ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> Response:
    """F2.6 — descarga en PDF del guion **ya generado**.

    Nunca genera: descargar no puede ser una forma de gastar presupuesto de
    LLM sin que se vea. Si el pliego cambió desde la última generación, la
    firma no coincide y la respuesta es 404 — el guion guardado sería de otro
    pliego.

    Lleva las citas de los documentos de la organización activa con el mismo
    criterio que el `POST` (ADR-040); se buscan al descargar, no se guardan.
    """
    pdf = await run_db(guion_pdf, id_externo, organizacion_para_citas(ctx))
    return _descarga_del_guion(pdf, "application/pdf", "guion-oferta", id_externo, "pdf")


def _descarga_del_guion(
    contenido: bytes | None, tipo: str, prefijo: str, id_externo: str, extension: str
) -> Response:
    """El fichero como adjunto, o el 404 de «no hay guion para el pliego vigente»."""
    if contenido is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No hay guion generado para el pliego vigente. Genéralo antes de descargarlo.",
        )
    nombre = "".join(c if c.isalnum() or c in "-_" else "_" for c in id_externo)
    return Response(
        content=contenido,
        media_type=tipo,
        headers={"Content-Disposition": f'attachment; filename="{prefijo}-{nombre}.{extension}"'},
    )


@router.get(
    "/licitaciones/{id_externo:path}/memoria.docx",
    response_class=Response,
    summary="Plantilla de la memoria técnica en Word (del guion ya generado; no llama al LLM)",
    responses={
        200: {"content": {CONTENT_TYPE_DOCX: {}}, "description": "El documento de Word"},
        401: {"description": "Autenticación inválida"},
        404: {"description": "No hay guion generado para el estado vigente del pliego"},
    },
)
async def get_memoria_docx(
    ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> Response:
    """Un apartado por criterio con la guía y el hueco para redactar (D33: sin prosa).

    Mismas reglas que ``guion.pdf``: sale del guion ya generado, nunca genera, y
    lleva las citas de los documentos de la organización activa.
    """
    docx = await run_db(memoria_docx, id_externo, organizacion_para_citas(ctx))
    return _descarga_del_guion(docx, CONTENT_TYPE_DOCX, "memoria-tecnica", id_externo, "docx")


@router.get(
    "/licitaciones/{id_externo:path}/ficha-pliego",
    response_model=TenderFactSheetRecord,
    summary="Ficha estructurada y citable de los pliegos",
    responses={
        401: {"description": "Autenticación inválida"},
        404: {"description": "Ficha todavía no disponible"},
    },
)
async def get_tender_fact_sheet(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> TenderFactSheetRecord:
    """Lee la extracción vigente sin invocar al proveedor LLM."""
    from services.rag.fact_sheet import abrir_fact_sheet

    # Si es de las que esperan otra lectura, abrirla la pone en la cola de esta noche.
    record = await run_db(abrir_fact_sheet, id_externo)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La ficha del pliego todavía no está disponible.",
        )
    return record


@router.get(
    "/licitaciones/{id_externo:path}/condiciones-oficiales",
    response_model=CondicionesOficiales,
    summary="Criterios, garantías y solvencia tal como los publica el anuncio oficial",
    responses={
        401: {"description": "Autenticación inválida"},
        404: {"description": "Licitación no encontrada"},
    },
)
async def get_condiciones_oficiales(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> CondicionesOficiales:
    """Lo que publica el anuncio CODICE de PLACSP o, sin él, el aviso TED (v148).

    ``fuente`` dice cuál de los dos es. Es la fuente primaria de criterios, garantías y solvencia; la ficha del
    pliego (``/ficha-pliego``) es la extracción LLM que la complementa, y por
    eso se sirven por separado. Sin condiciones publicadas responde 200 con
    ``ambitos`` vacío: «no lo publica» es un estado, no un error.
    """
    from services.condiciones_oficiales import condiciones_oficiales

    resultado = await run_db(condiciones_oficiales, id_externo)
    if resultado is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Licitación no encontrada.",
        )
    return resultado


class FactSheetExtractionState(BaseModel):
    """Estado del proceso de extracción de la ficha (no del dato persistido)."""

    licitacion_id: str
    running: bool
    #: Job de la cola que hace el trabajo, **si es de la organización de quien
    #: pregunta**. ``null`` cuando no hay ninguno en curso o cuando la
    #: extracción la lanzó otra organización: en ese caso ``running`` sigue
    #: siendo ``true`` —la ficha es dato compartido y se está extrayendo— pero
    #: el id no se publica, porque ``GET /jobs/{id}`` responde 404 a quien no es
    #: su dueño y devolverlo aquí sería prometer una consulta que no funciona.
    job_id: int | None = None
    #: Etapa real en curso cuando el job está ejecutándose (``en_cola``,
    #: ``descargando``, ``seleccionando``, ``extrayendo_hechos``,
    #: ``extrayendo_documentos``).
    etapa: str | None = None
    etapa_detalle: str | None = None


@router.post(
    "/licitaciones/{id_externo:path}/ficha-pliego/extract-async",
    response_model=FactSheetExtractionState,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Encolar la extracción de la ficha",
    responses={
        202: {"description": "Extracción encolada (o ya en cola)"},
        401: {"description": "Autenticación inválida"},
        404: {"description": "Licitación no encontrada"},
        429: {"description": "Presupuesto LLM agotado o IA apagada"},
    },
)
async def extract_tender_fact_sheet_async(
    # ``write=True``: extraer sobrescribe la ficha vigente y gasta presupuesto
    # del equipo, y un viewer es de solo lectura.
    ctx: Principal = Depends(require_organization(write=True)),
    id_externo: str = Depends(resolver_id_externo),
) -> FactSheetExtractionState:
    """Encola la extracción o reextracción de la ficha.

    Extraer descarga hasta 8 PDFs y llama al LLM: dentro de la request serían
    minutos de spinner con la conexión abierta. Aquí la request
    devuelve 202 al instante con el ``job_id`` del trabajo encolado; el cliente
    sondea ``…/ficha-pliego/estado`` (o ``GET /jobs/{job_id}`` para el detalle)
    y relee la ficha al terminar. Idempotente: con una extracción ya en marcha,
    la haya pedido quien la haya pedido, responde 202 con su estado y no encola
    otra.
    """
    from config import settings
    from llm.budget import get_budget_guard
    from services.jobs import TIPO_FICHA_PLIEGO, enqueue

    # 404 ANTES de encolar: con un id inexistente el trabajo acabaría
    # intentando persistir el estado `failed` y violando la FK de
    # ``tender_fact_sheets`` — exactamente el 5xx que cazó Schemathesis.
    if not await run_db(_lic_repo.exists, id_externo):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Licitación '{id_externo}' no encontrada.",
        )
    # Aquí y no solo en el worker: quien la pide se entera ya, no tras sondear.
    await run_io(get_budget_guard().check, sujeto_del_principal(ctx), str(ctx["organization_id"]))

    # ``enqueue`` solo mira los trabajos de su organización, y la ficha es de todas.
    en_marcha = await get_tender_fact_sheet_state(ctx=ctx, id_externo=id_externo)
    if en_marcha.running:
        return en_marcha

    # Hasta S5 esto era un ``BackgroundTask`` del propio proceso de la API con
    # 30 s de drenado al apagar: un despliegue en mitad de la extracción la
    # mataba y el polling se quedaba esperando para siempre. Ahora la petición
    # es una fila que sobrevive al proceso.
    job_id = await run_db(
        enqueue,
        TIPO_FICHA_PLIEGO,
        {
            "licitacion_id": id_externo,
            "model": settings.PLIEGO_FACTS_MODEL,
            "budget_subject": sujeto_del_principal(ctx),
        },
        organization_id=int(ctx["organization_id"]),
    )
    log.info("tender_fact_sheet_extract_async_encolada", id_externo=id_externo, job_id=job_id)
    return FactSheetExtractionState(licitacion_id=id_externo, running=True, job_id=job_id)


@router.get(
    "/licitaciones/{id_externo:path}/ficha-pliego/estado",
    response_model=FactSheetExtractionState,
    summary="¿Hay una extracción de ficha en curso?",
    responses={401: {"description": "Autenticación inválida"}},
)
async def get_tender_fact_sheet_state(
    ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> FactSheetExtractionState:
    """Estado de la extracción para el polling de la UI. El resultado en sí se
    lee de ``…/ficha-pliego``.

    Consulta la cola, no una bandera en la caché del proceso: aquella era
    invisible desde cualquier otra instancia de la API y desaparecía con el
    reinicio, así que decía «no hay extracción» mientras la había.

    ``running`` mira la cola entera y ``job_id`` solo la organización de quien
    pregunta: la ficha del pliego es dato compartido, así que una extracción
    ajena en curso es una respuesta correcta a «¿hay algo en marcha?» (y evita
    lanzar una segunda contra el mismo expediente), pero el identificador de
    ese trabajo no es suyo y su ``GET /jobs/{id}`` daría 404.

    Una anticipada que espera turno no cuenta: bloquearía «Extraer ficha», que la
    adelanta.
    """
    from services.jobs import TIPO_FICHA_PLIEGO, job_activo

    job = await run_db(
        job_activo,
        TIPO_FICHA_PLIEGO,
        campo="licitacion_id",
        valor=id_externo,
        anticipadas=False,
    )
    propio = job is not None and job.organization_id == int(ctx["organization_id"])
    etapa: str | None = None
    etapa_detalle: str | None = None
    if job is not None:
        if job.estado == "pending":
            etapa = "en_cola"
            etapa_detalle = "En cola esperando turno de extracción…"
        elif isinstance(job.resultado, dict) and isinstance(job.resultado.get("etapa"), str):
            etapa = job.resultado["etapa"]
            raw_detalle = job.resultado.get("detalle")
            etapa_detalle = raw_detalle if isinstance(raw_detalle, str) else None
    return FactSheetExtractionState(
        licitacion_id=id_externo,
        running=job is not None,
        job_id=job.id if (job is not None and propio) else None,
        etapa=etapa,
        etapa_detalle=etapa_detalle,
    )
