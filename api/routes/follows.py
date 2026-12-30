"""Rutas `/api/v1/follows` — seguir cualquier cosa desde un solo sitio (ADR-031).

Qué añade sobre lo que ya había
-------------------------------
Seguir estaba implementado tres veces —`/watchlist/items` (expedientes),
`/empresas/.../seguir` (empresas) y los descartes del radar—, y dos objetivos
que el producto pide desde hace meses no existían **porque habrían necesitado
una cuarta y una quinta tabla**: seguir un órgano de contratación y seguir un
CPV. Aquí son una fila.

Órganos: la interfaz no escribe aquí
------------------------------------
El «seguir un órgano» con efectos es la **cuenta objetivo** de la organización
(`/cuentas`, F1.5): avisa a todo el equipo de publicaciones nuevas y de
vencimientos, y entra en el cruce de las alertas de competidores. Una fila
`organo` de esta tabla es personal y ningún productor de avisos la lee, así que
el botón «Seguir» del panel de órgano de Mercado va a `/cuentas` (ver
`web/src/hooks/use-seguimiento.ts`). Este endpoint sigue aceptando `organo`
porque el tipo está en la enumeración de ADR-031 §A y en el contrato público,
pero hasta que `follows` sepa guardar un seguimiento de organización —que es lo
que T1 necesita para absorber `cuentas_objetivo`— seguir un órgano por aquí no
avisa de nada.

Qué NO hace todavía
-------------------
No sustituye a los tres juegos de endpoints antiguos. Está en la fase aditiva
de ADR-031 §B: `follows` se mantiene al día por escritura doble desde las tres
tablas de origen, y las pantallas de favoritos, empresas y radar leen de la suya
hasta que la paridad lleva 14 días en cero (`scheduler/jobs/cambios_solos.py`).
La retirada de los endpoints viejos va por RFC con fecha. Retirar antes de medir
convierte un bug de backfill en pérdida de datos del usuario.

Consecuencia práctica mientras dura la fase: seguir un expediente por
`POST /watchlist/items` aparece aquí, y seguir un **órgano** por este endpoint
no aparece en `/watchlist/items` — porque allí no cabe. No es una
inconsistencia, es el orden de la migración.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from api.concurrency import run_db
from api.identidad import id_vigente
from api.routes.dual_auth import require_any_auth
from api.tenancy import require_organization, resolve_organization_ctx
from db.repositories import follows as repo
from observability.logging import get_logger
from shared.cache import ainvalidate_organization_scoped, ainvalidate_user_scoped
from shared.dto import FollowItem, FollowsResult, SafeStr
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/follows", tags=["follows"])

#: Patrón del tipo de objetivo, para que un valor inválido sea un 422 del DTO y
#: no un 500 del `CHECK` de la base. La lista canónica está en
#: `db/repositories/follows.py` y en la migración v130.
_TARGET_TYPE_RE = "^(licitacion|lote|empresa|organo|cpv)$"
_KIND_RE = "^(seguir|descartar)$"


def _user_id(ctx: Principal) -> int:
    return int(ctx["user_id"])


async def _invalidar(target_type: str, kind: str, ctx: Principal) -> None:
    """Lo que se recalcula al cambiar un seguimiento."""
    organization_id = ctx.get("organization_id")
    if target_type == "licitacion" and kind == "descartar":
        await ainvalidate_user_scoped("analytics", "scoring", _user_id(ctx))
    elif target_type == "empresa" and organization_id is not None:
        await ainvalidate_organization_scoped(
            "analytics", "get_watchlist_movimientos", organization_id
        )


class FollowBody(BaseModel):
    """Alta de un seguimiento."""

    target_type: str = Field(pattern=_TARGET_TYPE_RE)
    # 200 caracteres porque un `id_externo` de PLACSP es largo y lleva barras
    # (`PA-S 2026/000058`); una empresa o un órgano caben de sobra.
    target_id: SafeStr = Field(min_length=1, max_length=200)
    kind: str = Field(default="seguir", pattern=_KIND_RE)
    visibility: str = Field(default="private", pattern="^(private|organization)$")
    organization_id: int | None = Field(default=None, ge=1)
    # Caducidad del descarte pospuesto. Sólo tiene sentido con
    # `kind='descartar'`; con `seguir` el handler lo ignora en vez de
    # rechazarlo, porque un cliente que mande el campo de más no está pidiendo
    # nada incoherente — está pidiendo un seguimiento, que no caduca.
    hasta: str | None = Field(
        default=None,
        max_length=40,
        description="Fecha ISO 8601 en que caduca el descarte; sin zona horaria, UTC.",
    )

    @field_validator("hasta")
    @classmethod
    def _hasta_es_fecha(cls, valor: str | None, info: ValidationInfo) -> str | None:
        # `str` y no `datetime`: Pydantic leería «20261227» como segundos desde
        # 1970. En UTC porque Postgres no admite todos los desfases de ISO 8601.
        if valor is None or info.data.get("kind") != "descartar":
            return valor
        try:
            fecha = datetime.fromisoformat(valor)
            return (
                (fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
            )
        except (ValueError, OverflowError) as exc:
            raise ValueError("tiene que ser una fecha ISO 8601, p. ej. 2027-01-31") from exc


@router.get("", summary="Listar lo que sigue el usuario")
async def get_follows(
    target_type: str | None = Query(default=None, pattern=_TARGET_TYPE_RE),
    kind: str = Query(default="seguir", pattern=_KIND_RE),
    vigentes: bool = Query(
        default=True,
        description=(
            "Excluir los seguimientos ya caducados (un descarte pospuesto que "
            "venció). La fila se conserva; sólo deja de contar."
        ),
    ),
    limit: int = Query(default=1000, ge=1, le=5000),
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_organization()),
) -> FollowsResult:
    # `offset` vive ya en `repo.listar_con_total`, pero no se
    # expone aquí todavía porque `scripts/check_api_convencion.py` exige migrar
    # `FollowsResult` a `Pagina[FollowItem]` (y sus fixtures) en cuanto aparece
    # `offset` en la query. Mientras tanto `total` ya es el recuento real sin
    # truncar por `limit`.
    items, total = await run_db(
        repo.listar_con_total,
        user_id=_user_id(ctx),
        organization_id=ctx.get("organization_id"),
        target_type=target_type,
        kind=kind,
        vigentes=vigentes,
        limit=limit,
    )
    return FollowsResult(items=[FollowItem.model_validate(i) for i in items], total=total)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Seguir algo")
async def post_follow(
    body: FollowBody,
    response: Response,
    ctx: Principal = Depends(require_any_auth),
) -> FollowItem:
    """Idempotente: seguir dos veces lo mismo devuelve la misma fila.

    Con otra organización o visibilidad la mueve, y ``visibility`` es ``private`` si
    no se manda: repetirlo sin ella deja de compartir lo que era del equipo.

    No lleva `X-Idempotency-Key` como `/watchlist/items` y no es un olvido: el
    `ON CONFLICT` de `follows` ya hace que repetir la llamada sea inofensivo, y
    una clave de idempotencia sobre una operación que ya lo es sólo añade una
    tabla que mantener.
    """
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    if body.target_type == "licitacion":
        if body.kind == "descartar" and body.visibility == "organization":
            raise HTTPException(422, "Justifica el descarte de equipo en Radar.")
        # Un id anterior a una re-key se sigue con el id vigente.
        body = body.model_copy(update={"target_id": await id_vigente(body.target_id, response)})
    fila = await run_db(
        repo.registrar,
        user_id=_user_id(ctx),
        organization_id=ctx.get("organization_id"),
        target_type=body.target_type,
        target_id=body.target_id,
        kind=body.kind,
        visibility=body.visibility,
        hasta=body.hasta if body.kind == "descartar" else None,
    )
    if fila is None:
        # `registrar` traga sus errores porque también es escritura doble de
        # las tablas viejas (ver su docstring). Aquí es la operación principal,
        # así que un None sí tiene que verse.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo guardar el seguimiento. Volvé a intentarlo.",
        )
    log.info("follow_creado", target_type=body.target_type, kind=body.kind)
    await _invalidar(body.target_type, body.kind, ctx)
    return FollowItem.model_validate(fila)


@router.delete(
    # `:path` por lo mismo que en `/watchlist/items`: hay `id_externo` de PLACSP
    # con barras, y sin esto el DELETE devolvía 404 antes de llegar al handler.
    "/{target_type}/{target_id:path}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Dejar de seguir",
)
async def delete_follow(
    target_type: str,
    target_id: str,
    kind: str = Query(default="seguir", pattern=_KIND_RE),
    ctx: Principal = Depends(require_organization(write=True)),
) -> None:
    ok = await run_db(
        repo.olvidar,
        user_id=_user_id(ctx),
        organization_id=int(ctx["organization_id"]),
        target_type=target_type,
        target_id=target_id,
        kind=kind,
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No seguías eso.")
    await _invalidar(target_type, kind, ctx)
