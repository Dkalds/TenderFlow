"""API colaborativa de oportunidades.

Las rutas de organizaciones viven en :mod:`api.routes.organizations`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)

from api.concurrency import run_cpu as run_cpu
from api.concurrency import run_db as run_db
from api.identidad import id_vigente
from api.pagination import PageParams, pagina
from api.routes import (
    _pursuits_adjuntos,
    _pursuits_cartera,
    _pursuits_compartido,
    _pursuits_costes,
    _pursuits_direccion,
    _pursuits_documentos,
    _pursuits_preguntas,
    _pursuits_tasks,
)
from api.routes._pursuits_adjuntos import (
    get_adjunto_descarga as get_adjunto_descarga,
)
from api.routes._pursuits_adjuntos import (
    post_pursuit_adjunto as post_pursuit_adjunto,
)
from api.routes._pursuits_schemas import (
    GoNoGoScoreIn as GoNoGoScoreIn,
)
from api.routes._pursuits_schemas import (
    GoNoGoScoreOut as GoNoGoScoreOut,
)
from api.routes._pursuits_schemas import (
    GoNoGoWeightsIn as GoNoGoWeightsIn,
)
from api.routes._pursuits_schemas import (
    GoNoGoWeightsOut as GoNoGoWeightsOut,
)
from api.routes._pursuits_schemas import (
    KitItemBody as KitItemBody,
)
from api.routes._pursuits_schemas import (
    KitResponsableBody as KitResponsableBody,
)
from api.routes._pursuits_schemas import (
    MiBajaOut as MiBajaOut,
)
from api.routes._pursuits_schemas import (
    PursuitAttachmentOut as PursuitAttachmentOut,
)
from api.routes.dual_auth import require_any_auth
from observability.logging import get_logger
from services.carga_equipo import carga_del_equipo as carga_del_equipo
from services.cartera import (
    cartera_de_usuario as cartera_de_usuario,
)
from services.cartera import (
    eventos_de_contrato as eventos_de_contrato,
)
from services.cartera import (
    fijar_fecha_fin as fijar_fecha_fin,
)
from services.cartera import (
    preparar_renovacion as preparar_renovacion,
)
from services.cartera import (
    resumen_de_usuario as resumen_de_usuario,
)
from services.control_oferta import ControlOferta, GuardarRevision, control_de_oferta
from services.direccion import (
    actividad_de_organizacion as actividad_de_organizacion,
)
from services.direccion import (
    cuadro_de_direccion as cuadro_de_direccion,
)
from services.go_no_go import ChecklistNotFoundError
from services.kit_presentacion import KitPresentacion
from services.obligaciones_contrato import (
    anadir_obligacion as anadir_obligacion,
)
from services.obligaciones_contrato import (
    cambiar_obligacion as cambiar_obligacion,
)
from services.obligaciones_contrato import (
    obligaciones_de_contrato as obligaciones_de_contrato,
)
from services.obligaciones_contrato import (
    registrar_revision as registrar_revision,
)
from services.organizations import (
    OrganizationAccessError,
    OrganizationPermissionError,
)
from services.pursuit_comments import (
    PursuitCommentNotFoundError,
    add_comment,
    delete_comment,
    list_comments,
)
from services.pursuits import (
    PursuitConflictError,
    PursuitNotFoundError,
    PursuitTransitionError,
    PursuitValidationError,
    create_pursuit,
    get_pursuit,
    list_pursuits,
    update_pursuit,
)
from services.pursuits_agenda_montaje import get_agenda
from services.pursuits_ficha import (
    asignar_kit_de_pursuit,
    ficha_pdf,
    kit_de_pursuit,
    marcar_kit_de_pursuit,
)
from services.pursuits_metricas import get_metrics
from services.pursuits_pesos import (
    PesosPropuestos,
    PesosPropuestosAplicados,
    apply_weights_proposal,
    get_weights_proposal,
)
from shared.cache import ainvalidate_organization_scoped
from shared.dto import (
    PipelineAgendaResponse,
    PursuitCommentCreate,
    PursuitCommentListResponse,
    PursuitCommentOut,
    PursuitCreate,
    PursuitDetail,
    PursuitFiltroAccion,
    PursuitListResponse,
    PursuitMetrics,
    PursuitPlazo,
    PursuitStatus,
    PursuitSummary,
    PursuitUpdate,
)
from shared.identity import Principal, sujeto_del_principal

log = get_logger(__name__)
router = APIRouter(tags=["pursuits"])


@router.post(
    "/pursuits",
    response_model=PursuitSummary,
    status_code=status.HTTP_201_CREATED,
)
async def post_pursuit(
    body: PursuitCreate,
    response: Response,
    idempotency_key: str | None = Header(
        default=None,
        alias="X-Idempotency-Key",
        max_length=200,
    ),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitSummary:
    """Abre una oportunidad; reintentar la misma licitación no duplica.

    Abrirla es la señal de demanda más fuerte que existe, así que si el
    expediente no tiene ficha del pliego se encola su extracción
    (``PLIEGO_FACTS_ON_PURSUIT``): quien acaba de comprometerse abrirá la
    pestaña Pliego hoy, no cuando el lote nocturno llegue a ese expediente.
    """
    # Un `licitacion_id` anterior a una re-key se guarda con el id vigente y
    # la respuesta lleva `Deprecation` (comentario y no docstring: el docstring
    # es parte del contrato OpenAPI).
    body = body.model_copy(update={"licitacion_id": await id_vigente(body.licitacion_id, response)})
    # Sin la puntuación del cliente, el alta puntúa el expediente (pandas): carril
    # de CPU, para no ocupar hilos del pool general.
    en_hilo = run_db if body.score_al_abrir is not None else run_cpu
    try:
        pursuit, created = await en_hilo(
            create_pursuit,
            int(ctx["user_id"]),
            body,
            idempotency_key=idempotency_key,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if created:
        # Ya está decidida: sale de la bandeja «De mis alertas» de todo el equipo.
        await ainvalidate_organization_scoped("analytics", "scoring", pursuit.organization_id)
        await _lanzar_ficha_si_falta(pursuit.licitacion_id, pursuit.organization_id, ctx)
    return pursuit


async def _lanzar_ficha_si_falta(licitacion_id: str, organization_id: int, ctx: Principal) -> None:
    """Encola la extracción de la ficha si no existe. Nunca falla la creación.

    Va por la cola (ADR-028) y no por ``BackgroundTasks``, por tres motivos que
    se veían en producción: la tarea en el proceso de la API moría con cada
    despliegue; ``…/ficha-pliego/estado`` mira la cola, así que la pestaña
    Pliego ofrecía «Extraer ficha» mientras la extracción corría, y un clic la
    encolaba otra vez; y un fallo que no fuera «sin páginas» no dejaba fila, ni
    reintento, ni rastro fuera del log (``No module named 'pybreaker'``, el
    2026-09-28, fue exactamente eso). Encolar es idempotente por expediente.
    """
    from config import settings

    if not settings.PLIEGO_FACTS_ON_PURSUIT:
        return
    try:
        from services.jobs import TIPO_FICHA_PLIEGO, enqueue
        from services.rag.fact_sheet import get_fact_sheet

        if await run_db(get_fact_sheet, licitacion_id) is not None:
            return
        job_id = await run_db(
            enqueue,
            TIPO_FICHA_PLIEGO,
            {
                "licitacion_id": licitacion_id,
                "model": settings.PLIEGO_FACTS_MODEL,
                "budget_subject": sujeto_del_principal(ctx),
            },
            organization_id=organization_id,
        )
        log.info(
            "pursuit_fact_sheet_extraction_encolada", licitacion_id=licitacion_id, job_id=job_id
        )
    except Exception as exc:
        log.warning(
            "pursuit_fact_sheet_extraction_skipped",
            licitacion_id=licitacion_id,
            error=str(exc)[:200],
        )


@router.get("/pursuits", response_model=PursuitListResponse)
async def get_pursuits(
    organization_id: int | None = Query(default=None, ge=1),
    pursuit_status: PursuitStatus | None = Query(default=None, alias="status"),
    responsible_user_id: int | None = Query(default=None, ge=1),
    q: str | None = Query(
        default=None,
        max_length=200,
        description=(
            "Texto en el título del expediente, su referencia o el nombre del "
            "responsable; sin distinguir acentos ni mayúsculas."
        ),
    ),
    etiqueta: int | None = Query(
        default=None, ge=1, description="Sólo oportunidades con esta etiqueta de la organización."
    ),
    plazo: PursuitPlazo | None = Query(
        default=None,
        description=(
            "Plazo de presentación del expediente, sobre oportunidades abiertas y "
            "sin presentar: `vencido` (el día ya pasó), `7d`, `14d` o `30d` (vence "
            "de hoy a dentro de N días, inclusive)."
        ),
    ),
    accion: PursuitFiltroAccion | None = Query(
        default=None,
        description=(
            "Próxima acción, sobre oportunidades abiertas y sin presentar: "
            "`sin_accion` (nadie la ha puesto) o `vencida` (su fecha ya pasó)."
        ),
    ),
    sin_responsable: bool = Query(
        default=False, description="Sólo oportunidades sin responsable asignado."
    ),
    licitacion_id: str | None = Query(
        default=None,
        max_length=300,
        description="Sólo las oportunidades de este expediente (igualdad exacta del `id_externo`).",
    ),
    page: PageParams = Depends(pagina(50)),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitListResponse:
    """Lista únicamente opportunities de una organización autorizada.

    Los filtros van en el `WHERE` y el `total` es el del conjunto filtrado: el
    tablero los usa en vez de filtrar la página que ya tiene, que con más de una
    página escondía lo que no había llegado.
    """
    try:
        return await run_db(
            list_pursuits,
            int(ctx["user_id"]),
            organization_id=organization_id,
            status=pursuit_status,
            responsible_user_id=responsible_user_id,
            q=q,
            etiqueta_id=etiqueta,
            plazo=plazo,
            accion=accion,
            sin_responsable=sin_responsable,
            licitacion_id=licitacion_id,
            limit=page.limit,
            offset=page.offset,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/pursuits/metrics", response_model=PursuitMetrics)
async def get_pursuit_metrics(
    organization_id: int | None = Query(default=None, ge=1),
    period_from: datetime | None = Query(default=None),
    period_to: datetime | None = Query(default=None),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitMetrics:
    """Calcula funnel, win-rate, importe y tiempo de decisión."""
    try:
        return await run_db(
            get_metrics,
            int(ctx["user_id"]),
            organization_id=organization_id,
            period_from=period_from,
            period_to=period_to,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/pursuits/agenda", response_model=PipelineAgendaResponse)
async def get_pursuits_agenda(
    organization_id: int | None = Query(default=None, ge=1),
    solo_mios: bool = Query(
        default=False,
        description="Limita pursuits y tareas a los que el usuario es responsable",
    ),
    tecnologia: str | None = Query(
        default=None,
        max_length=500,
        description="Uno o varios códigos separados por comas (OR): `SAP,Oracle`",
    ),
    ccaa: str | None = Query(
        default=None,
        max_length=500,
        description="Una o varias CCAA separadas por comas (OR)",
    ),
    incluir_mercado: bool = Query(
        default=False,
        description=(
            "Fusiona también las renovaciones del mercado (`kind=renovacion`): "
            "contratos ajenos que vencen en el horizonte. No son compromisos de "
            "la organización y por eso no entran por defecto."
        ),
    ),
    ctx: Principal = Depends(require_any_auth),
) -> PipelineAgendaResponse:
    """Agenda de compromisos: fusión, orden y bandas calculados en backend.

    Cada fila lleva una sola fecha y dice de qué clase es (`due_kind`): plazo
    de presentación (`pursuit`, `senal`), vencimiento de una tarea (`tarea`),
    inicio de la ventana de relicitación o fin efectivo de un contrato propio
    (`contrato`). Las renovaciones del mercado sólo entran con
    `incluir_mercado=true`.

    `banda` es el tramo en el que va la fila: su `urgencia`, salvo cuando el
    plazo ya no obliga (`plazo_pasado`: pasó sin oferta; `en_resolucion`: la
    oferta está presentada). `contadores` son los de la franja, y cada fila
    declara en `cuenta_en` en cuáles cuenta.

    Sin caché compartida: la respuesta es por usuario/organización (incluye el
    triaje de señales del propio usuario).
    """
    try:
        return await run_db(
            get_agenda,
            int(ctx["user_id"]),
            organization_id=organization_id,
            solo_mios=solo_mios,
            tecnologia=tecnologia,
            ccaa=ccaa,
            incluir_mercado=incluir_mercado,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/pursuits/weights-proposal", response_model=PesosPropuestos)
async def get_pursuits_weights_proposal(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PesosPropuestos:
    """Propone un ajuste de los pesos del Radar a partir de lo ganado y perdido.

    Compara, dimensión a dimensión, el desglose del score que tenían las
    oportunidades ganadas frente al de las perdidas: la dimensión que valía más
    en las ganadas sube y la que valía más en las perdidas baja, en una
    redistribución que sigue sumando 100.

    Sólo cuentan las oportunidades cerradas cuyo desglose quedó sellado al
    abrirlas. Por debajo del mínimo devuelve `estado: "insuficiente"` con su
    base, y ninguna propuesta: un ajuste sobre cuatro cierres no es evidencia.

    Es una propuesta. No se aplica sola.
    """
    try:
        return await run_db(
            get_weights_proposal,
            int(ctx["user_id"]),
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


router.include_router(_pursuits_cartera.router)


@router.post("/pursuits/weights-proposal/apply", response_model=PesosPropuestosAplicados)
async def post_pursuits_weights_proposal_apply(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PesosPropuestosAplicados:
    """Aplica la propuesta vigente al perfil de scoring. Queda en el audit log.

    No admite pesos en el cuerpo: recalcula la propuesta y escribe exactamente
    esa, de modo que lo aplicado y lo que se enseñó no puedan divergir. El resto
    del perfil (keywords de afinidad, CPV, rango de importe) se conserva.

    Responde 422 mientras la propuesta sea insuficiente.
    """
    try:
        return await run_db(
            apply_weights_proposal,
            int(ctx["user_id"]),
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ── Rutas estáticas bajo /pursuits ───────────────────────────────────────────
#
# Van **antes** de `/pursuits/{pursuit_id}` a propósito: FastAPI resuelve por
# orden de declaración, así que declaradas después, `GET /pursuits/mi-baja`
# entraría por el detalle con `pursuit_id="mi-baja"` y devolvería un 422 que no
# dice nada. `tests/test_c6_captura.py` fija el orden para que un añadido
# futuro no lo rompa en silencio.
router.include_router(_pursuits_direccion.router)
router.include_router(_pursuits_tasks.static_router)
router.include_router(_pursuits_adjuntos.static_router)
router.include_router(_pursuits_compartido.static_router)


@router.get("/pursuits/mi-baja", response_model=MiBajaOut)
async def get_mi_baja(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> MiBajaOut:
    """Mi baja media por CPV4 y por órgano, frente a la del mercado.

    `suficiente` dice si el segmento llega a las cinco ofertas que el ítem
    exige; los que no llegan salen igual **con su `n`**, porque saber que solo
    hay dos es información y no saberlo es lo que engaña.
    """
    from services.mi_baja import mi_baja

    try:
        return MiBajaOut.model_validate(
            await run_db(mi_baja, int(ctx["user_id"]), organization_id=organization_id)
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/pursuits/{pursuit_id}", response_model=PursuitDetail)
async def get_pursuit_detail(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitDetail:
    try:
        return await run_db(
            get_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/pursuits/{pursuit_id}/ficha.pdf",
    # `response_class`: la respuesta es el fichero, no un 200 JSON que
    # documentar. Mismo patrón que `api/routes/exports.py`.
    response_class=Response,
    summary="Ficha de la oportunidad en PDF (one-pager para dirección)",
    responses={
        200: {"content": {"application/pdf": {}}, "description": "El PDF"},
        403: {"description": "La oportunidad es de otra organización"},
        404: {"description": "No existe"},
    },
)
async def get_pursuit_ficha_pdf(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> Response:
    """F2.7 — el one-pager que se lleva a un comité.

    Va por la misma lectura con ámbito que `GET /pursuits/{id}`: un 403 aquí y
    un 403 allí son el mismo control, no dos.
    """
    try:
        pdf = await run_db(
            ficha_pdf,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            # `inline`: el usuario quiere verla antes de decidir si la guarda.
            "Content-Disposition": f'inline; filename="oportunidad-{pursuit_id}.pdf"',
        },
    )


@router.get(
    "/pursuits/{pursuit_id}/kit",
    summary="Kit de presentación: documentos que exige el pliego y cuáles están listos",
    responses={403: {"description": "La oportunidad es de otra organización"}},
)
async def get_pursuit_kit(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> KitPresentacion:
    """F2.3 — qué hay que entregar, en qué sobre, y qué falta."""
    try:
        return await run_db(
            kit_de_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/pursuits/{pursuit_id}/kit/control", summary="Revisar la oferta y su entrega")
async def get_pursuit_control(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ControlOferta:
    try:
        return await run_db(
            control_de_oferta, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PursuitNotFoundError, ChecklistNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put(
    "/pursuits/{pursuit_id}/kit/control", summary="Registrar revisión y esfuerzo de la oferta"
)
async def put_pursuit_control(
    pursuit_id: int,
    body: GuardarRevision,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ControlOferta:
    try:
        return await run_db(
            control_de_oferta,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
            datos=body,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PursuitNotFoundError, ChecklistNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PursuitConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/pursuits/{pursuit_id}/kit",
    status_code=status.HTTP_200_OK,
    summary="Marcar un documento del kit como listo (o desmarcarlo)",
    responses={403: {"description": "La oportunidad es de otra organización"}},
)
async def post_pursuit_kit_item(
    pursuit_id: int,
    body: KitItemBody,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> KitPresentacion:
    """Anota el marcado en el ledger y devuelve el kit ya actualizado.

    Devuelve el kit entero y no un `204`: el checklist es colaborativo, así que
    la respuesta es la ocasión de traer también lo que han marcado otros desde
    que el cliente lo cargó.
    """
    try:
        return await run_db(
            marcar_kit_de_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            clave=body.clave,
            listo=body.listo,
            huella=body.huella,
            organization_id=organization_id,
        )
    except PursuitConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/pursuits/{pursuit_id}/kit/responsable",
    status_code=status.HTTP_200_OK,
    summary="Asignar un documento del kit a una persona (crea o reasigna su tarea)",
    responses={
        403: {
            "description": (
                "La oportunidad es de otra organización, tu rol es de lectura "
                "o el responsable no es miembro activo"
            )
        },
        422: {"description": "El documento no está en el kit de esta oportunidad"},
    },
)
async def post_pursuit_kit_responsable(
    pursuit_id: int,
    body: KitResponsableBody,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> KitPresentacion:
    """F2.3 + C6.1 — el responsable de un documento es el de su tarea.

    Devuelve el kit entero por lo mismo que el marcado: la respuesta trae
    también lo que otros han asignado desde que el cliente lo cargó.
    """
    try:
        return await run_db(
            asignar_kit_de_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            clave=body.clave,
            responsable_user_id=body.responsable_user_id,
            vence=body.vence,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PursuitValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/pursuits/{pursuit_id}", response_model=PursuitDetail)
async def patch_pursuit(
    pursuit_id: int,
    body: PursuitUpdate,
    organization_id: int | None = Query(default=None, ge=1),
    idempotency_key: str | None = Header(
        default=None,
        alias="X-Idempotency-Key",
        max_length=200,
    ),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitDetail:
    """Aplica una transición validada y añade un único evento.

    `fila_acta` es la excepción que no toca columnas: anota en el ledger el
    evento `fila_acta_confirmada` con la fila del acta de la mesa que la
    persona confirma como la de su empresa.
    """
    try:
        return await run_db(
            update_pursuit,
            int(ctx["user_id"]),
            pursuit_id,
            body,
            organization_id=organization_id,
            idempotency_key=idempotency_key,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PursuitTransitionError, PursuitConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PursuitValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ── Hilo de comentarios ─────────────────────────────────────────────────────


@router.get("/pursuits/{pursuit_id}/comments", response_model=PursuitCommentListResponse)
async def get_pursuit_comments(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    page: PageParams = Depends(pagina(200)),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitCommentListResponse:
    """Conversación del equipo sobre la oportunidad.

    Paginada desde el más reciente (``offset=0`` = los últimos ``limit``), y
    cada página se devuelve en orden cronológico.
    """
    try:
        return await run_db(
            list_comments,
            int(ctx["user_id"]),
            pursuit_id,
            organization_id=organization_id,
            limit=page.limit,
            offset=page.offset,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/pursuits/{pursuit_id}/comments",
    response_model=PursuitCommentOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_pursuit_comment(
    pursuit_id: int,
    body: PursuitCommentCreate,
    organization_id: int | None = Query(default=None, ge=1),
    idempotency_key: str | None = Header(
        default=None,
        alias="X-Idempotency-Key",
        max_length=200,
    ),
    ctx: Principal = Depends(require_any_auth),
) -> PursuitCommentOut:
    """Publica un comentario; reintentar con la misma clave no lo duplica."""
    try:
        return await run_db(
            add_comment,
            int(ctx["user_id"]),
            pursuit_id,
            body,
            organization_id=organization_id,
            idempotency_key=idempotency_key,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete(
    "/pursuits/{pursuit_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Borrar un comentario",
)
async def delete_pursuit_comment(
    pursuit_id: int,
    comment_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> None:
    """Borra un comentario propio; owner y admin pueden borrar cualquiera."""
    try:
        await run_db(
            delete_comment,
            int(ctx["user_id"]),
            pursuit_id,
            comment_id,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PursuitNotFoundError, PursuitCommentNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ── Tareas, adjuntos, costes y documentos (C6.1, C6.3, CU-44, CU-46) ─────────

router.include_router(_pursuits_tasks.router)
router.include_router(_pursuits_preguntas.router)
router.include_router(_pursuits_adjuntos.router)
router.include_router(_pursuits_costes.router)
router.include_router(_pursuits_documentos.router)
router.include_router(_pursuits_compartido.router)


@router.get("/organizations/go-no-go/weights", response_model=GoNoGoWeightsOut)
async def get_go_no_go_weights(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> GoNoGoWeightsOut:
    from services.go_no_go_puntuacion import get_weights

    try:
        return GoNoGoWeightsOut.model_validate(
            await run_db(get_weights, int(ctx["user_id"]), organization_id=organization_id)
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.put("/organizations/go-no-go/weights", response_model=GoNoGoWeightsOut)
async def put_go_no_go_weights(
    body: GoNoGoWeightsIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> GoNoGoWeightsOut:
    """Cambia los pesos de la plantilla. Solo owner/admin; queda auditado."""
    from services.go_no_go_puntuacion import set_weights

    try:
        return GoNoGoWeightsOut.model_validate(
            await run_db(
                set_weights, int(ctx["user_id"]), body.pesos, organization_id=organization_id
            )
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/pursuits/{pursuit_id}/go-no-go", response_model=GoNoGoScoreOut)
async def get_pursuit_go_no_go(
    pursuit_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> GoNoGoScoreOut:
    """Puntuación ponderada de la oportunidad y si contradice la decisión tomada."""
    from services.go_no_go_puntuacion import get_score

    try:
        return GoNoGoScoreOut.model_validate(
            await run_db(
                get_score, int(ctx["user_id"]), pursuit_id, organization_id=organization_id
            )
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/pursuits/{pursuit_id}/go-no-go", response_model=GoNoGoScoreOut)
async def put_pursuit_go_no_go(
    pursuit_id: int,
    body: GoNoGoScoreIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> GoNoGoScoreOut:
    from services.go_no_go_puntuacion import set_score

    try:
        return GoNoGoScoreOut.model_validate(
            await run_db(
                set_score,
                int(ctx["user_id"]),
                pursuit_id,
                criterio=body.criterio,
                puntuacion=body.puntuacion,
                motivo=body.motivo,
                organization_id=organization_id,
            )
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PursuitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ── Mi baja frente al mercado (C6.5) ─────────────────────────────────────────
