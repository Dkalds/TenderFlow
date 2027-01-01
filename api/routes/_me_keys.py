"""Sub-rutas de gestión de API keys personales bajo ``/me/keys``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth, require_recent_session
from api.routes.metrics import SCOPE_METRICAS
from config import settings
from db.repositories.api_keys import ClaveActiva, ClaveRotable
from observability.logging import get_logger
from shared.audit_events import API_KEY_CREATED, API_KEY_REVOKED, API_KEY_ROTATED
from shared.dates import instante_utc
from shared.identity import Principal

log = get_logger(__name__)
router = APIRouter()


class RotatedKey(BaseModel):
    """Rotación de API key: el token nuevo solo viaja en esta respuesta."""

    new_token: str
    message: str
    old_key_expires_at: str


class MyApiKeyOut(BaseModel):
    """Una API key del usuario, sin secreto.

    La ruta devolvía `list[dict[str, Any]]`, así que el esquema generado la
    describía como una lista de objetos opacos y el frontend tenía que suponer
    su forma. Tipada, un campo que el backend deja de enviar deja de compilar
    en la UI en vez de aparecer vacío en pantalla.

    Los campos son la proyección exacta de
    ``ApiKeyRepository.get_all_for_user``: ``id`` es lo único con lo que el
    dueño puede señalar qué key rotar en ``POST /me/keys/rotate``, y por eso
    ese repositorio lo devuelve.

    ``is_active`` llega como ``0``/``1`` de la columna —herencia de SQLite— y
    aquí se declara ``bool`` porque eso es la representación en disco, no el
    contrato; Pydantic hace la coerción. Mismo criterio que ``WebhookOut`` en
    ``api/routes/webhooks.py``.
    """

    id: int
    name: str | None = None
    tier: str = Field(default="standard", description="Tier de rate limit aplicado (C2.3)")
    is_active: bool = True
    created_at: str | None = None
    expires_at: str | None = None
    last_used: str | None = Field(
        default=None, description="Última petición autenticada con ella; `null` si nunca se usó"
    )


class MyApiKeysResult(BaseModel):
    items: list[MyApiKeyOut] = Field(default_factory=list)


class CreateKeyBody(BaseModel):
    """Petición de creación de API key (C2.3, D25)."""

    name: str = Field(min_length=1, max_length=100)
    #: Scopes separados por coma. Se **acotan a los del rol** del usuario: pedir
    #: `admin` desde una cuenta que no lo es devuelve 403, no una clave capada
    #: en silencio.
    scopes: str | None = None
    #: TTL en días. El tope es `API_KEY_MAX_TTL_DAYS`; sin valor, el default.
    expires_days: int | None = Field(default=None, ge=1)


class CreatedKey(BaseModel):
    """Clave recién creada. **El secreto viaja una sola vez.**"""

    id: int | None = None
    name: str
    #: El token en bruto. No se puede recuperar: la BD guarda su hash.
    api_key: str
    expires_at: str | None = None
    organization_id: int | None = None


#: Scopes que solo puede pedir un administrador de la plataforma.
#:
#: Una clave se crea desde el producto (C2.3) y por tanto la pide el usuario:
#: sin esta lista, cualquiera acuñaría una credencial `admin` desde su propia
#: cuenta, que es una escalada de privilegios servida por el propio formulario.
#: `metrics:read` abre `/metrics` de toda la plataforma: tampoco es del usuario.
_SCOPES_RESERVADOS = frozenset({"admin", "*", SCOPE_METRICAS})

#: Lo que se añade al nombre de la clave que sale de una rotación: el listado
#: tiene que distinguir la nueva de la que sigue viva durante la gracia.
_SUFIJO_ROTADA = " (rotada)"


def _validar_scopes(pedidos: str | None, ctx: Principal) -> str | None:
    """Rechaza los scopes que el rol del usuario no puede conceder."""
    if not pedidos:
        return None
    solicitados = {s.strip() for s in pedidos.split(",") if s.strip()}
    reservados = solicitados & _SCOPES_RESERVADOS
    if reservados and not ctx.get("is_admin"):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Scopes reservados a administración: {', '.join(sorted(reservados))}. "
                "Una clave no puede conceder más permiso del que tiene quien la crea."
            ),
        )
    return ",".join(sorted(solicitados)) or None


def rotar_clave(
    key_id: int, clave: ClaveRotable, *, scopes: str | None, user_id: int, grace_days: int
) -> RotatedKey:
    """Emite la sustituta de ``clave`` y acorta la vida de la actual.

    Lo comparten la rotación personal y la de una organización: quien llama ya
    comprobó que la clave es suya. La sustituta conserva tier y organización.
    """
    from api.routes import me as _me

    # La gracia acorta la vida de la key actual, nunca la alarga: una que
    # caducaba mañana no gana `grace_days` más (ni otros tantos en cada rotación).
    grace = datetime.now(UTC) + timedelta(days=grace_days)
    actual = instante_utc(clave.get("expires_at"))
    grace_expires = (min(grace, actual) if actual else grace).isoformat()

    # La nueva se crea antes de acortar la vieja: si la creación falla, la
    # integración sigue con la que tenía. El sufijo se pone una vez: rotar una ya
    # rotada no la llama «X (rotada) (rotada)». «(rotated)» es el que ponía antes,
    # en inglés, y se reconoce para no arrastrarlo.
    base = clave["name"].removesuffix(_SUFIJO_ROTADA).removesuffix(" (rotated)")
    # Dura lo que la que sustituye: una de un año no puede volver con 90 días sin
    # que nadie lo diga. Nunca menos del valor por defecto, porque la de una clave
    # ya en gracia está acortada.
    creada = instante_utc(clave.get("created_at"))
    dias = round((actual - creada) / timedelta(days=1)) if actual and creada else 0
    new_raw = _me.create_api_key(
        name=f"{base}{_SUFIJO_ROTADA}",
        scopes=scopes,
        user_id=user_id,
        expires_days=min(
            max(dias, settings.API_KEY_DEFAULT_TTL_DAYS), settings.API_KEY_MAX_TTL_DAYS
        ),
        tier=clave.get("tier"),
        organization_id=clave.get("organization_id"),
    )
    _me.set_key_expiry(key_id, grace_expires)
    return RotatedKey(
        new_token=new_raw,
        message=(
            f"Guarda el token — no es recuperable. La key anterior expira el {grace_expires[:10]}."
        ),
        old_key_expires_at=grace_expires,
    )


@router.get(
    "/me/keys",
    summary="Listar mis API keys (sin el secret — solo metadatos y tier)",
    responses={401: {"description": "API key inválida"}},
)
def list_my_keys(ctx: Principal = Depends(require_any_auth)) -> MyApiKeysResult:
    """Devuelve las API keys vinculadas al usuario autenticado.

    Para API key auth: usa ``key_id``. For session auth: usa ``user_id``.
    Nunca incluye el hash ni el token: el secreto se enseña una sola vez, al
    crearla.
    """
    from api.routes import me as _me

    return MyApiKeysResult(
        items=[
            MyApiKeyOut(
                id=int(fila["id"]),
                name=(str(fila["name"]) if fila.get("name") else None),
                tier=str(fila.get("tier") or "standard"),
                is_active=bool(fila.get("is_active", True)),
                created_at=(str(fila["created_at"]) if fila.get("created_at") else None),
                expires_at=(str(fila["expires_at"]) if fila.get("expires_at") else None),
                last_used=(str(fila["last_used"]) if fila.get("last_used") else None),
            )
            for fila in _me._key_repo.get_all_for_user(ctx["user_id"])
        ]
    )


@router.post(
    "/me/keys",
    summary="Crear una API key personal",
    status_code=201,
    responses={
        201: {"description": "Clave creada. El secreto solo se muestra aquí."},
        403: {"description": "Sesión no reciente, o scopes por encima del rol"},
        409: {"description": "Ya tienes el máximo de claves activas"},
        422: {"description": "TTL fuera del rango permitido"},
    },
)
async def create_my_key(
    body: CreateKeyBody,
    ctx: Principal = Depends(require_recent_session()),
) -> CreatedKey:
    """Acuña una API key personal (C2.3, D25).

    Hasta 2026-09 `create_api_key` existía y **solo la usaba un script**:
    `/me/keys` listaba y rotaba, pero no creaba. Para tener una clave había que
    pedírsela al mantenedor.

    Exige sesión reciente, igual que la rotación y el borrado de cuenta: acuñar
    una credencial es la primera cosa que haría alguien con una cookie robada,
    porque sobrevive al cierre de sesión.
    """
    from api.routes import me as _me

    user_id = int(ctx.get("user_id") or 0)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado.")

    scopes = _validar_scopes(body.scopes, ctx)

    def _crear() -> tuple[str, ClaveActiva | None]:
        raw = _me.create_api_key(
            body.name,
            scopes=scopes,
            user_id=user_id,
            expires_days=body.expires_days,
        )
        # `get_by_hash` y no un `get_by_raw`: el repositorio nunca recibe el
        # token en bruto, que es la razón por la que existe `_hash`.
        from api.auth import hash_api_key

        fila = _me.ApiKeyRepository().get_by_hash(hash_api_key(raw))
        return raw, fila

    try:
        raw, fila = await run_db(_crear)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await run_db(
        _me.log_event,
        event_type=API_KEY_CREATED,
        actor=_me._actor_key(ctx),
        resource=f"user:{user_id}",
        detail={"name": body.name, "scopes": scopes},
    )
    log.info("api_key_created", user_id=user_id, scoped=bool(scopes))
    return CreatedKey(
        id=fila["id"] if fila else None,
        name=body.name,
        api_key=raw,
        expires_at=fila["expires_at"] if fila else None,
    )


@router.delete(
    "/me/keys/{key_id}",
    summary="Revocar UNA API key propia",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Requiere una sesión de navegador reciente"},
        404: {"description": "La key no existe o no es tuya"},
    },
)
async def revoke_my_key(
    key_id: int,
    ctx: Principal = Depends(require_recent_session()),
) -> None:
    """Apaga una clave al momento, sin esperar a que caduque.

    Hasta ahora no había forma de retirar una clave desde el producto: borrar
    la cuenta las revocaba todas, y rotar dejaba la vieja viva durante la
    gracia. Revocar una ya revocada responde 204: el estado pedido es el que
    hay.

    Exige sesión reciente, como la creación, la rotación y cerrar una sesión
    ajena: con una clave filtrada no se puede tumbar la integración buena, y
    con una cookie robada tampoco sin volver a entrar.
    """
    from api.routes import me as _me

    user_id = int(ctx.get("user_id") or 0)
    ok = bool(user_id) and await run_db(_me._key_repo.revoke_for_user, key_id, user_id)
    if not ok:
        # 404 y no 403: distinguirlos diría si el id existe.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clave no encontrada.")

    await run_db(
        _me.log_event,
        event_type=API_KEY_REVOKED,
        actor=_me._actor_key(ctx),
        resource=f"api_key:{key_id}",
        detail={"origen": "ajustes"},
    )
    log.info("api_key_revoked", key_id=key_id, user_id=user_id)


@router.post(
    "/me/keys/rotate",
    summary="Rotar API key — genera una nueva con grace period",
    status_code=201,
    responses={
        201: {
            "description": (
                "Nueva key generada. La key anterior sigue activa `grace_days` días, "
                "o hasta su caducidad si llega antes."
            )
        },
        400: {"description": "Falta key_id — la sesión no identifica qué key rotar"},
        403: {"description": "Requiere una sesión de navegador reciente"},
        404: {"description": "La key no existe o no pertenece al usuario"},
        409: {"description": "Ya tienes el máximo de claves activas"},
    },
)
def rotate_my_key(
    ctx: Principal = Depends(require_recent_session()),
    key_id: int | None = Query(None, description="ID de la API key a rotar."),
    grace_days: int = Query(7, ge=0, le=30),
) -> RotatedKey:
    """Genera una nueva API key con los mismos scopes que la indicada.

    Exige step-up (misma política que ``DELETE /me``): antes bastaba con el
    scope ``api_keys:rotate``, así que una key filtrada podía acuñar otra y
    revocar la original no mataba a la rotada. Con sesión de navegador no hay
    key "actual" implícita, de modo que ``key_id`` es obligatorio y se
    comprueba que pertenezca al usuario autenticado.

    La key anterior permanece activa durante ``grace_days`` (default 7 días),
    o hasta su caducidad si llega antes, para permitir migración gradual.
    Después de ese período, se desactiva
    automáticamente (requiere que el scheduler ejecute el job de cleanup).

    El token nuevo solo se devuelve en esta respuesta — guárdalo de forma segura.
    """
    from api.routes import me as _me

    if key_id is None:
        raise HTTPException(
            status_code=400,
            detail="Indicá key_id: la sesión no identifica qué API key rotar.",
        )

    user_id = int(ctx["user_id"])
    # `get_rotatable` exige que la key exista, siga activa y no haya caducado.
    # Consultar solo por id resucitaba credenciales revocadas: el step-up prueba
    # *quién* pide la rotación, no que la key siga siendo legítima ni que sea
    # suya. Ambas cosas se comprueban aquí.
    rotatable = _me._key_repo.get_rotatable(key_id)
    # Una clave de organización lleva el id de su responsable pero se rota en
    # `/organizations/{id}/api-keys`.
    if (
        rotatable is None
        or rotatable["user_id"] != user_id
        or rotatable.get("organization_id") is not None
    ):
        raise HTTPException(status_code=404, detail="API key no encontrada.")

    rotada = rotar_clave(
        key_id,
        rotatable,
        scopes=_validar_scopes(rotatable["scopes"], ctx),
        user_id=user_id,
        grace_days=grace_days,
    )

    _me.log_event(
        event_type=API_KEY_ROTATED,
        actor=_me._actor_key(ctx),
        user_id=user_id,
        resource=f"api_key:{key_id}",
        detail={"grace_days": grace_days, "old_expires_at": rotada.old_key_expires_at},
    )
    log.info("api_key_rotated", key_id=key_id, grace_days=grace_days)
    return rotada
