"""Claves de API de una organización (``/organizations/{id}/api-keys``).

RFC ``docs/rfc/2026-12-26-rfc-claves-de-organizacion.md``. Una integración del
equipo (el CRM, un cuadro de mando) no puede depender de la cuenta de quien la
montó: con una clave personal, el día que esa persona sale el volcado se para.
ADR-030 §D ya decía que estas claves son dato corporativo; faltaba poder crearlas.

Lo que las distingue de las de ``/me/keys``:

- Solo alcanzan su organización, con rol de miembro, y nunca lo personal de su
  responsable (``services.organizations.resolve_organization``, ``api/scopes.py``).
- Sobreviven a quien las crea: al salir, pasan a otro owner o admin
  (``db.repositories.api_keys.traspasar_claves_de_organizacion``).
- Las gestionan todos los owner y admin, no solo quien las creó.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from api.auth import create_api_key, hash_api_key
from api.concurrency import run_db
from api.routes._me_keys import CreatedKey, MyApiKeyOut, RotatedKey, rotar_clave
from api.routes.dual_auth import id_del_actor, require_any_auth, require_recent_session
from api.scopes import ScopeDeOrganizacion
from api.tenancy import resolve_organization_ctx
from db.audit import log_event
from db.repositories.api_keys import ApiKeyRepository
from db.repositories.organizations import OrganizationRepository
from observability.logging import get_logger
from shared.audit_events import API_KEY_CREATED, API_KEY_REVOKED, API_KEY_ROTATED
from shared.identity import Principal, actor_del_principal

log = get_logger(__name__)
router = APIRouter(prefix="/organizations/{organization_id}/api-keys", tags=["organizations"])

_repo = ApiKeyRepository()
_organizaciones = OrganizationRepository()

_GESTORES = frozenset({"owner", "admin"})
_NO_ENCONTRADA = "Clave no encontrada."


class OrganizationApiKeyOut(MyApiKeyOut):
    """Una clave de la organización, sin secreto."""

    scopes: list[str] = Field(default_factory=list)
    created_by_name: str | None = Field(
        default=None, description="Quien la creó; `null` si su cuenta ya no existe"
    )
    creator_left: bool = Field(
        default=False,
        description="Quien la creó ya no gestiona la organización: conviene rotarla",
    )


class OrganizationApiKeysResult(BaseModel):
    items: list[OrganizationApiKeyOut] = Field(default_factory=list)


class OrganizationApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[ScopeDeOrganizacion] = Field(min_length=1)
    expires_days: int | None = Field(default=None, ge=1)


async def _gestor(ctx: Principal, organization_id: int) -> None:
    """403 si quien pide no es owner o admin de la organización."""
    await resolve_organization_ctx(ctx, organization_id, roles=_GESTORES)


async def _auditar(
    evento: str, ctx: Principal, organization_id: int, detail: dict[str, object]
) -> None:
    # `org:<id>` y no `api_key:<id>`: así sale en el rastro de la organización.
    await run_db(
        log_event,
        event_type=evento,
        actor=actor_del_principal(ctx),
        user_id=id_del_actor(ctx),
        resource=f"org:{organization_id}",
        detail=detail,
    )


@router.get(
    "",
    summary="Claves de API de la organización (owner/admin)",
    responses={403: {"description": "No sos miembro, o no sos owner/admin"}},
)
async def list_organization_api_keys(
    organization_id: int,
    ctx: Principal = Depends(require_any_auth),
) -> OrganizationApiKeysResult:
    """Todas, también las revocadas y caducadas. Nunca el secreto."""
    await _gestor(ctx, organization_id)
    filas = await run_db(_repo.list_for_organization, organization_id)
    return OrganizationApiKeysResult(
        items=[
            OrganizationApiKeyOut.model_validate(
                {
                    **fila,
                    "scopes": sorted(s for s in str(fila["scopes"] or "").split(",") if s),
                    "created_by_name": fila["creada_por"],
                    "creator_left": fila["autor_fuera"],
                }
            )
            for fila in filas
        ]
    )


@router.post(
    "",
    summary="Crear una clave de API de la organización",
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"description": "Clave creada. El secreto solo se muestra aquí."},
        403: {"description": "Sesión no reciente, sin rol owner/admin u organización personal"},
        409: {"description": "La organización ya tiene el máximo de claves activas"},
        422: {"description": "Permiso desconocido o caducidad fuera del rango permitido"},
    },
)
async def create_organization_api_key(
    organization_id: int,
    body: OrganizationApiKeyCreate,
    ctx: Principal = Depends(require_recent_session()),
) -> CreatedKey:
    """Acuña una clave que es del equipo: no se apaga cuando su autor se va."""
    await _gestor(ctx, organization_id)
    if await run_db(_organizaciones.es_personal, organization_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tu organización personal usa claves personales: créalas en Mi perfil.",
        )
    scopes = sorted(set(body.scopes))
    try:
        raw = await run_db(
            create_api_key,
            body.name,
            user_id=int(ctx["user_id"]),
            scopes=",".join(scopes),
            expires_days=body.expires_days,
            organization_id=organization_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    fila = await run_db(_repo.get_by_hash, hash_api_key(raw))
    key_id = fila["id"] if fila else None
    await _auditar(
        API_KEY_CREATED,
        ctx,
        organization_id,
        {"key_id": key_id, "name": body.name, "scopes": ",".join(scopes)},
    )
    log.info("organization_api_key_created", organization_id=organization_id, key_id=key_id)
    return CreatedKey(
        id=key_id,
        name=body.name,
        api_key=raw,
        expires_at=fila["expires_at"] if fila else None,
        organization_id=organization_id,
    )


@router.delete(
    "/{key_id}",
    summary="Revocar una clave de API de la organización",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Sesión no reciente, o sin rol owner/admin"},
        404: {"description": "La clave no existe o no es de esta organización"},
    },
)
async def revoke_organization_api_key(
    organization_id: int,
    key_id: int,
    ctx: Principal = Depends(require_recent_session()),
) -> None:
    """Apaga la clave al momento, la creara quien la creara."""
    await _gestor(ctx, organization_id)
    if not await run_db(_repo.revoke_for_organization, key_id, organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NO_ENCONTRADA)
    await _auditar(API_KEY_REVOKED, ctx, organization_id, {"key_id": key_id})
    log.info("organization_api_key_revoked", organization_id=organization_id, key_id=key_id)


@router.post(
    "/{key_id}/rotate",
    summary="Rotar una clave de API de la organización",
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"description": "Sesión no reciente, o sin rol owner/admin"},
        404: {"description": "La clave no existe, no está viva o no es de esta organización"},
        409: {"description": "La organización ya tiene el máximo de claves activas"},
    },
)
async def rotate_organization_api_key(
    organization_id: int,
    key_id: int,
    grace_days: int = Query(7, ge=0, le=30),
    ctx: Principal = Depends(require_recent_session()),
) -> RotatedKey:
    """Emite otra con los mismos permisos; la anterior sigue viva `grace_days` días."""
    await _gestor(ctx, organization_id)
    clave = await run_db(_repo.get_rotatable, key_id)
    if clave is None or clave["organization_id"] != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NO_ENCONTRADA)
    rotada = await run_db(
        rotar_clave,
        key_id,
        clave,
        scopes=clave["scopes"],
        user_id=int(ctx["user_id"]),
        grace_days=grace_days,
    )
    await _auditar(
        API_KEY_ROTATED,
        ctx,
        organization_id,
        {
            "key_id": key_id,
            "grace_days": grace_days,
            "old_expires_at": rotada.old_key_expires_at,
        },
    )
    log.info("organization_api_key_rotated", organization_id=organization_id, key_id=key_id)
    return rotada
