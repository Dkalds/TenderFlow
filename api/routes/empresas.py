"""Rutas /api/v1/empresas — maestro de empresas (entity resolution).

Expone la dimensión canónica de empresas adjudicatarias: búsqueda, detalle
con aliases/UTEs, cobertura de resolución y la cola de empresas dudosas, que
deciden las reglas y una persona puede consultar, resolver o deshacer.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from api.concurrency import run_db
from api.pagination import PageParams, pagina
from api.routes.dual_auth import id_del_actor, require_any_auth
from db.audit import log_event
from db.empresas import (
    EstadoRevision,
    apply_review,
    contar_reviews,
    list_reviews,
    resolution_stats,
)
from db.repositories.empresas import (
    EmpresasOrderBy,
    EmpresasOrderDir,
    EmpresasReadRepository,
)
from observability.logging import get_logger
from shared.audit_events import EMPRESA_REVIEW_RESOLVED
from shared.cache import invalidate_function
from shared.dto import Pagina
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/empresas", tags=["empresas"])


# ── DTOs del contrato (campos sin default: la query siempre trae la clave) ──


class EmpresaListItem(BaseModel):
    """Fila del buscador del maestro (agregados de adjudicaciones incluidos)."""

    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    es_ute: int
    es_pyme: int | None
    grupo: str | None
    n_adjudicaciones: int
    importe_total: float


class EmpresasListResult(BaseModel):
    items: list[EmpresaListItem]
    limit: int
    offset: int
    #: Empresas que cumplen el filtro, no las que caben en la página. Es lo que
    #: permite al buscador decir «1-12 de 1.284» sin inventarse el denominador
    #: ni tener que traerse el maestro entero para contarlo.
    total: int
    sort: EmpresasOrderBy
    order: EmpresasOrderDir


class EmpresasStats(BaseModel):
    """Cobertura de la resolución de entidades sobre adjudicaciones."""

    adjudicaciones_total: int
    adjudicaciones_enlazadas: int
    pct_filas: float
    importe_total: float
    importe_enlazado: float
    pct_importe: float
    empresas: int
    revisiones_pendientes: int


class EmpresaReviewItem(BaseModel):
    """Entrada de la cola de empresas dudosas, pendiente o decidida por una regla."""

    id: int
    nombre_original: str | None
    alias_normalizado: str | None
    nif: str | None
    score: float | None
    candidato_empresa_id: int | None
    candidato_nombre: str | None
    candidato_nif: str | None
    created_at: str | None
    #: ``pending``, ``accepted`` (unida al candidato) o ``rejected`` (separada).
    status: str
    resolved_at: str | None
    #: Regla de ``services.empresas_dudosas`` que la decidió; nula si está pendiente.
    regla: str | None


class ReviewResolved(BaseModel):
    """Resultado de resolver una revisión (empresa vinculada o creada)."""

    status: str
    review_id: int
    empresa_id: int


class EmpresaAlias(BaseModel):
    alias_normalizado: str
    nif_variante: str | None
    fuente: str | None
    confianza: float | None


class EmpresaRef(BaseModel):
    """Referencia mínima a otra empresa canónica (miembro/UTE contenedora)."""

    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None = None


class EmpresaDetail(BaseModel):
    """Empresa canónica con aliases y relaciones UTE."""

    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    es_ute: int
    es_pyme: int | None
    grupo: str | None
    created_at: str | None
    updated_at: str | None
    aliases: list[EmpresaAlias]
    ute_miembros: list[EmpresaRef]
    participa_en_utes: list[EmpresaRef]


def _require_review_admin(ctx: Principal = Depends(require_any_auth)) -> Principal:
    """Human entity-resolution reviews mutate global canonical data."""
    if not ctx.get("is_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required.")
    return ctx


_repo = EmpresasReadRepository()


@router.get("", summary="Buscar empresas del maestro")
async def list_empresas(
    q: str | None = Query(None, max_length=200, description="Nombre, alias o NIF (parcial)"),
    page: PageParams = Depends(pagina(50)),
    sort: EmpresasOrderBy = Query(
        "importe",
        description=(
            "Columna por la que ordenar. Con `importe` o `contratos` el orden es el "
            "del último precálculo de agregados y las cifras de cada fila las de ahora"
        ),
    ),
    order: EmpresasOrderDir = Query("desc", description="Sentido del orden"),
    _ctx: Principal = Depends(require_any_auth),
) -> EmpresasListResult:
    """Página del maestro, ordenada por la columna pedida, con el total del filtro.

    El orden es del servidor y no del cliente a propósito: ordenar en la
    página traída sólo reordena las 50 filas que ya se tienen, y con 1.284
    empresas eso responde a una pregunta distinta de la que hace quien pulsa
    la cabecera «Importe».
    """
    items, total = await run_db(_repo.list_empresas, q, page.limit, page.offset, sort, order)
    return EmpresasListResult(
        items=[EmpresaListItem.model_validate(item) for item in items],
        limit=page.limit,
        offset=page.offset,
        total=total,
        sort=sort,
        order=order,
    )


@router.get("/stats", summary="Cobertura del maestro de empresas")
async def empresas_stats(_ctx: Principal = Depends(require_any_auth)) -> EmpresasStats:
    """% de adjudicaciones (filas e importe) resueltas a empresa canónica."""
    return EmpresasStats(**await run_db(resolution_stats))


@router.get("/reviews", summary="Cola de empresas dudosas")
async def pending_reviews(
    page: PageParams = Depends(pagina(100)),
    estado: EstadoRevision = Query(
        "pendientes",
        description=(
            "Las que esperan, o las que decidió una regla y nadie ha revisado "
            "(`automaticas`; `unidas` y `separadas` son una parte de ellas)"
        ),
    ),
    _ctx: Principal = Depends(_require_review_admin),
) -> Pagina[EmpresaReviewItem]:
    items = await run_db(list_reviews, page.limit, estado, page.offset)
    return Pagina[EmpresaReviewItem](
        total=await run_db(contar_reviews, estado),
        limit=page.limit,
        offset=page.offset,
        items=[EmpresaReviewItem(**item) for item in items],
    )


class ReviewDecision(BaseModel):
    accept: bool = Field(
        ...,
        description="True: el alias pertenece al candidato. False: es una empresa distinta (se crea nueva).",
    )


@router.post(
    "/reviews/{review_id}",
    summary="Resolver una entrada de la cola de revisión",
    responses={404: {"description": "Revisión inexistente o ya resuelta"}},
)
async def resolve_review(
    review_id: int,
    body: ReviewDecision,
    ctx: Principal = Depends(_require_review_admin),
) -> ReviewResolved:
    """Une o separa una empresa dudosa y vincula sus adjudicaciones.

    Sobre una que ya decidió una regla, la misma decisión la confirma y la
    contraria la deshace. Lo que decidió una persona no se vuelve a abrir (404).
    """
    empresa_id = await run_db(_decidir, review_id, accept=body.accept, ctx=ctx)
    if empresa_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Revisión inexistente o ya resuelta.",
        )
    # Cambia los contratos de esa empresa sin que haya ingesta.
    await run_db(invalidate_function, "analytics", "get_perfil")
    return ReviewResolved(status="ok", review_id=review_id, empresa_id=empresa_id)


def _decidir(review_id: int, *, accept: bool, ctx: Principal) -> int | None:
    """Aplica una decisión y la apunta en el rastro; None si ya no se podía tomar."""
    resolved_by = str(ctx.get("email") or ctx.get("key_hash") or "api")[:64]
    empresa_id = apply_review(review_id, accept=accept, resolved_by=resolved_by)
    if empresa_id is not None:
        log_event(
            event_type=EMPRESA_REVIEW_RESOLVED,
            actor=resolved_by[:8],
            user_id=id_del_actor(ctx),
            resource=f"empresa_review:{review_id}",
            detail={"accept": accept, "empresa_id": empresa_id},
        )
    return empresa_id


class ReviewsDecision(ReviewDecision):
    ids: list[int] = Field(
        min_length=1,
        max_length=100,
        description="Revisiones a las que se aplica la misma decisión: hasta una página de la cola.",
    )


class ReviewsResolved(BaseModel):
    """Qué revisiones del lote se decidieron ahora y cuáles ya no se podían decidir."""

    resueltas: list[int]
    omitidas: list[int] = Field(description="Inexistentes o ya resueltas por una persona.")


@router.post("/reviews", summary="Resolver varias entradas de la cola con la misma decisión")
async def resolve_reviews(
    body: ReviewsDecision,
    ctx: Principal = Depends(_require_review_admin),
) -> ReviewsResolved:
    """Aplica la misma decisión a cada revisión, como `POST /reviews/{review_id}`.

    Cada una se guarda por separado: si alguna falla, la respuesta es un error, las
    demás quedan decididas y ella sigue en la cola. Repetir la petición es seguro.
    """
    resultado = ReviewsResolved(resueltas=[], omitidas=[])
    errores: list[Exception] = []
    for review_id in dict.fromkeys(body.ids):
        try:
            empresa_id = await run_db(_decidir, review_id, accept=body.accept, ctx=ctx)
        except Exception as exc:
            log.warning("empresa_review_fallida", review_id=review_id, error=type(exc).__name__)
            errores.append(exc)
            # Tres ya no son una fila rara: con la BD caída, seguir es esperar a cada timeout.
            if len(errores) == 3:
                break
            continue
        (resultado.omitidas if empresa_id is None else resultado.resueltas).append(review_id)
    await run_db(invalidate_function, "analytics", "get_perfil")
    if errores:
        raise errores[0]
    return resultado


@router.get(
    "/{empresa_id}",
    summary="Detalle de una empresa canónica",
    responses={404: {"description": "Empresa no encontrada"}},
)
async def get_empresa(
    empresa_id: int,
    _ctx: Principal = Depends(require_any_auth),
) -> EmpresaDetail:
    """Empresa con sus aliases, miembros de UTE y UTEs en las que participa."""
    empresa = await run_db(_repo.get_empresa, empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada.")
    return EmpresaDetail.model_validate(empresa)
