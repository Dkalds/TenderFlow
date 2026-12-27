"""Admin endpoints — gestión de usuarios (RFC UX Administración).

Requiere autenticación dual (session o API key) + is_admin.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.routes.dual_auth import id_del_actor, require_admin
from db.audit import log_event
from db.email_supresion import levantar
from db.mcp_oauth import revocar_de_usuario as revocar_tokens_mcp
from db.sessions import revoke_all_sessions
from db.users import (
    UsuarioListado,
    UsuarioPorId,
    deactivate_user,
    get_user_by_id,
    list_users,
    reactivate_user,
    set_admin,
)
from observability.logging import get_logger
from services import biblioteca
from services.gdpr import anonymize_account, revoke_all_api_keys_for_user
from shared.audit_events import (
    EMAIL_SUPPRESSION_LIFTED,
    USER_ADMIN_CHANGED,
    USER_ANONYMIZE,
    USER_DEACTIVATE,
    USER_REACTIVATE,
)
from shared.dto import MAX_PAGE_LIMIT, StatusOk
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/admin/users", tags=["admin"])

#: Acción del cuerpo → tipo de evento del catálogo. Antes se componía
#: ``f"user.{action}"``, que es justo lo que un catálogo cerrado no puede
#: validar.
_EVENTO_POR_ACCION: dict[str, str] = {
    "deactivate": USER_DEACTIVATE,
    "reactivate": USER_REACTIVATE,
    "anonymize": USER_ANONYMIZE,
    "restore_email": EMAIL_SUPPRESSION_LIFTED,
}


class SetAdminBody(BaseModel):
    is_admin: bool


class DeactivateBody(BaseModel):
    action: str  # "deactivate" | "reactivate" | "anonymize" | "restore_email"


class AdminUserOut(BaseModel):
    """Vista segura de usuario para administración; excluye credenciales."""

    id: int
    email: str | None = None
    display_name: str | None = None
    oauth_provider: str | None = None
    is_admin: bool = False
    created_at: str | None = None
    deactivated_at: str | None = None
    last_access: str | None = None
    #: Por qué no se le escribe: su dirección rebotó o marcó un correo como no
    #: deseado. Solo lo rellena el listado.
    correo_suspendido: Literal["rebote", "queja"] | None = None


class AdminUserAction(BaseModel):
    """Resultado de una acción de moderación sobre un usuario."""

    status: str
    action: str


def _safe_user(
    user: UsuarioPorId | UsuarioListado,
    *,
    last_access: str | None = None,
    correo_suspendido: Literal["rebote", "queja"] | None = None,
) -> AdminUserOut:
    """Solo las columnas de ``AdminUserOut``: el hash y el ``sub`` no salen nunca.

    ``last_access`` y ``correo_suspendido`` los trae solo el listado, que cruza
    ``access_log`` y ``email_supresiones``.
    """
    return AdminUserOut(
        id=user["id"],
        email=user["email"],
        display_name=user["display_name"],
        oauth_provider=user["oauth_provider"],
        is_admin=bool(user["is_admin"]),
        created_at=user["created_at"],
        deactivated_at=user["deactivated_at"],
        last_access=last_access,
        correo_suspendido=correo_suspendido,
    )


@router.get("")
def admin_list_users(
    include_deactivated: bool = False,
    # Sin cota, un `limit` negativo llegaba tal cual al `LIMIT` de la query y
    # Postgres respondía con InvalidRowCountInLimitClause -> 500. Acotarlo aquí
    # lo convierte en el 422 que corresponde a un parámetro inválido.
    # C8.5: un solo tope de página en toda la API (`MAX_PAGE_LIMIT`). Esta ruta
    # es de administración, así que el estrechamiento no afecta a ningún
    # consumidor externo, pero un tope propio aquí es exactamente cómo vuelve a
    # dispersarse el contrato.
    limit: int = Query(200, ge=1, le=MAX_PAGE_LIMIT),
    admin: Principal = Depends(require_admin),
) -> list[AdminUserOut]:
    """Lista todos los usuarios (solo admin)."""
    return [
        _safe_user(
            user, last_access=user["last_access"], correo_suspendido=user["correo_suspendido"]
        )
        for user in list_users(limit=limit, include_deactivated=include_deactivated)
    ]


@router.get("/{user_id}")
def admin_get_user(
    user_id: int,
    admin: Principal = Depends(require_admin),
) -> AdminUserOut:
    """Detalle de un usuario (incluye desactivados)."""
    user = get_user_by_id(user_id, include_deactivated=True)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return _safe_user(user)


@router.put("/{user_id}/admin")
def admin_set_admin(
    user_id: int,
    body: SetAdminBody,
    admin: Principal = Depends(require_admin),
) -> StatusOk:
    """Promover/degradar admin de un usuario."""
    if user_id == admin.get("user_id"):
        raise HTTPException(status_code=400, detail="Cannot change own admin status.")
    target = get_user_by_id(user_id, include_deactivated=True)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")
    # `granted_by="panel"`: la procedencia decide quién puede retirar el
    # flag. `_sync_oauth_admin` solo degrada lo que concedió OAuth, así que
    # una promoción desde aquí sobrevive al siguiente login con Google.
    set_admin(user_id, body.is_admin, granted_by="panel")
    detalle = f"is_admin={body.is_admin}"
    if not body.is_admin:
        # Corta de inmediato las sesiones MCP (sin esperar los 60 s del caché
        # ni dejar refresh tokens vivos si se vuelve a promocionar después).
        mcp_revoked = revocar_tokens_mcp(user_id)
        detalle = f"is_admin=False mcp_tokens_revoked={mcp_revoked}"
    log_event(
        event_type=USER_ADMIN_CHANGED,
        actor=str(admin.get("user_id", "")),
        user_id=id_del_actor(admin),
        resource=f"user:{user_id}",
        detail=detalle,
    )
    return StatusOk(status="ok")


@router.post("/{user_id}/deactivate")
def admin_deactivate_user(
    user_id: int,
    body: DeactivateBody,
    admin: Principal = Depends(require_admin),
) -> AdminUserAction:
    """Desactivar, reactivar o anonimizar un usuario, o volver a escribirle.

    Dar de baja o anonimizar revoca además sesiones y API keys ya emitidas: el
    soft-delete de ``users`` solo impide autenticaciones nuevas, así que sin
    esto una baja dejaba vivas todas las credenciales que el usuario ya tenía
    en la mano. Es la misma limpieza que hace el borrado GDPR self-service
    (``api.routes.me.delete_my_data``). ``reactivate`` no revoca nada porque no
    hay credencial que invalidar.
    """
    if user_id == admin.get("user_id"):
        raise HTTPException(status_code=400, detail="Cannot deactivate yourself.")
    target = get_user_by_id(user_id, include_deactivated=True)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")

    if body.action == "deactivate":
        deactivate_user(user_id)
    elif body.action == "reactivate":
        reactivate_user(user_id)
    elif body.action == "anonymize":
        # La cadena completa del derecho al olvido (la de `DELETE /me`), no solo
        # `users` y `access_log`: watchlist, reglas, perfil, vistas, alertas,
        # seguimientos, membresías, invitaciones, TOTP y contraseña.
        anonymize_account(user_id, target.get("email"))
    elif body.action == "restore_email":
        # Saca su dirección de la lista de supresión. No reactiva sus reglas:
        # volver a pedir avisos es cosa suya, desde Mi Watchlist.
        if not target["email"] or not levantar(target["email"]):
            raise HTTPException(
                status_code=409, detail="El correo de esta cuenta no está suspendido."
            )
    else:
        raise HTTPException(
            status_code=400,
            detail="Invalid action. Use: deactivate|reactivate|anonymize|restore_email.",
        )

    detail: dict[str, Any] = {"action": body.action}
    if body.action in ("deactivate", "anonymize"):
        detail["sessions_revoked"] = revoke_all_sessions(user_id)
        detail["api_keys_revoked"] = revoke_all_api_keys_for_user(user_id)
        detail["mcp_tokens_revoked"] = revocar_tokens_mcp(user_id)
        log.info(
            "admin_user_credentials_revoked",
            user_id=user_id,
            action=body.action,
            sessions_revoked=detail["sessions_revoked"],
            api_keys_revoked=detail["api_keys_revoked"],
            mcp_tokens_revoked=detail["mcp_tokens_revoked"],
        )
    if body.action == "anonymize" and (sin_borrar := biblioteca.purgar_personal(user_id)):
        # Lo que el almacén no dejó borrar; repetir esta misma acción lo reintenta.
        detail["documentos_sin_borrar"] = sin_borrar

    log_event(
        event_type=_EVENTO_POR_ACCION[body.action],
        actor=str(admin.get("user_id", "")),
        user_id=id_del_actor(admin),
        resource=f"user:{user_id}",
        detail=detail,
    )
    return AdminUserAction(status="ok", action=body.action)
