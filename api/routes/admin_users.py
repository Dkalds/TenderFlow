"""Admin endpoints — gestión de usuarios (RFC UX Administración).

Requiere autenticación dual (session o API key) + is_admin.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.concurrency import run_cpu
from api.routes.auth.login import pausa_de_la_cuenta, quitar_pausa_de_la_cuenta
from api.routes.dual_auth import administrador_en_persona, id_del_actor, require_admin
from config import settings
from db.audit import log_event
from db.email_supresion import levantar, motivo_de_supresion
from db.mcp_oauth import revocar_de_usuario as revocar_tokens_mcp
from db.rate_limits import clear_mfa_attempts, is_mfa_locked_out
from db.sessions import revoke_all_sessions
from db.totp import delete_totp, has_confirmed_totp
from db.users import (
    UsuarioListado,
    UsuarioPorId,
    deactivate_user,
    get_user_by_id,
    list_users,
    reactivate_user,
    set_admin,
    ultimo_uso,
)
from observability.logging import get_logger
from services import biblioteca
from services.access_grants import acceso_oauth_permitido
from services.aviso_no_recibido import AvisoDeExpediente, explicar_aviso
from services.ficha_usuario import FichaUsuario, componer_ficha
from services.gdpr import (
    anonymize_account,
    organizaciones_con_unico_owner,
    revoke_all_api_keys_for_user,
)
from services.password_reset import avisar_segundo_factor_quitado, enviar_enlace_del_administrador
from shared.audit_events import (
    EMAIL_SUPPRESSION_LIFTED,
    USER_ADMIN_CHANGED,
    USER_ANONYMIZE,
    USER_DEACTIVATE,
    USER_LOGIN_UNLOCKED,
    USER_PASSWORD_LINK_SENT,
    USER_REACTIVATE,
    USER_SESSIONS_REVOKED,
    USER_TOTP_REMOVED,
    USER_VIEWED,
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
    "send_password_link": USER_PASSWORD_LINK_SENT,
    "revoke_sessions": USER_SESSIONS_REVOKED,
    "unlock_login": USER_LOGIN_UNLOCKED,
    "remove_totp": USER_TOTP_REMOVED,
}


class SetAdminBody(BaseModel):
    is_admin: bool


class DeactivateBody(BaseModel):
    action: str  # una clave de `_EVENTO_POR_ACCION`


class AdminUserOut(BaseModel):
    """Vista segura de usuario para administración; excluye credenciales."""

    id: int
    email: str | None = None
    display_name: str | None = None
    oauth_provider: str | None = None
    is_admin: bool = False
    created_at: str | None = None
    deactivated_at: str | None = None
    #: Último inicio de sesión; solo en el listado.
    last_access: str | None = None
    #: Cuenta además las peticiones de una sesión que se renueva sin volver a entrar.
    ultimo_uso: str | None = None
    #: Por qué no se le escribe: su dirección rebotó o marcó un correo como no
    #: deseado.
    correo_suspendido: Literal["rebote", "queja"] | None = None


class AdminUserDetalle(AdminUserOut):
    """Una persona del listado con lo que hace falta para atenderla."""

    ficha: FichaUsuario


class AdminUserAction(BaseModel):
    """Resultado de una acción de moderación sobre un usuario."""

    status: str
    action: str
    #: Si salió el correo de la acción; ``None`` en las que no mandan ninguno.
    correo_enviado: bool | None = None


def _safe_user(
    user: UsuarioPorId | UsuarioListado,
    *,
    last_access: str | None = None,
    ultimo_uso: str | None = None,
    correo_suspendido: Literal["rebote", "queja"] | None = None,
) -> AdminUserOut:
    """Solo las columnas de ``AdminUserOut``: el hash y el ``sub`` no salen nunca."""
    return AdminUserOut(
        id=user["id"],
        email=user["email"],
        display_name=user["display_name"],
        oauth_provider=user["oauth_provider"],
        is_admin=bool(user["is_admin"]),
        created_at=user["created_at"],
        deactivated_at=user["deactivated_at"],
        last_access=last_access,
        ultimo_uso=ultimo_uso,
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
            user,
            last_access=user["last_access"],
            ultimo_uso=user["ultimo_uso"],
            correo_suspendido=user["correo_suspendido"],
        )
        for user in list_users(limit=limit, include_deactivated=include_deactivated)
    ]


@router.get("/{user_id}")
def admin_get_user(
    user_id: int,
    admin: Principal = Depends(require_admin),
) -> AdminUserDetalle:
    """La ficha de una persona (también desactivada). Abrirla queda en la auditoría."""
    user = _persona_consultada(user_id, admin, vista="ficha")
    email = user["email"]
    suspendido = motivo_de_supresion(email) if email else None
    bloqueada, espera = is_mfa_locked_out(
        user_id,
        max_attempts=settings.MFA_MAX_FAILURES,
        window_seconds=float(settings.MFA_FAILURE_WINDOW_SECONDS),
    )
    return AdminUserDetalle(
        **_safe_user(
            user, ultimo_uso=ultimo_uso(user_id), correo_suspendido=suspendido
        ).model_dump(),
        ficha=componer_ficha(
            user,
            pausa_s=pausa_de_la_cuenta(email) if email else 0.0,
            segundo_factor_s=espera if bloqueada else 0.0,
            correo_suspendido=suspendido,
        ),
    )


@router.get("/{user_id}/aviso")
async def admin_aviso_de_expediente(
    user_id: int,
    expediente: str = Query(min_length=1, max_length=1000),
    admin: Principal = Depends(require_admin),
) -> AvisoDeExpediente:
    """Por qué a esa persona se le avisó, o no, de un expediente, regla a regla."""

    def _explicar() -> AvisoDeExpediente:
        _persona_consultada(user_id, admin, vista="aviso")
        return explicar_aviso(user_id, expediente)

    # Una regla con banda mínima puntúa con pandas, y aquí no se sabe si la hay hasta leerlas.
    return await run_cpu(_explicar)


def _persona_consultada(user_id: int, admin: Principal, *, vista: str) -> UsuarioPorId:
    """La persona, dejando dicho quién la miró: la ficha cruza lo que hace en el producto."""
    user = get_user_by_id(user_id, include_deactivated=True)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    log_event(
        event_type=USER_VIEWED,
        actor=str(admin.get("user_id", "")),
        user_id=id_del_actor(admin),
        resource=f"user:{user_id}",
        detail={"vista": vista},
    )
    return user


@router.put("/{user_id}/admin")
def admin_set_admin(
    user_id: int,
    body: SetAdminBody,
    admin: Principal = Depends(administrador_en_persona),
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


async def _admin_de_la_accion(
    body: DeactivateBody, admin: Principal = Depends(require_admin)
) -> Principal:
    """Ayudar a entrar en una cuenta ajena, o anonimizarla, pide haber entrado hace poco."""
    if body.action in (
        "remove_totp",
        "send_password_link",
        "unlock_login",
        "reactivate",
        "anonymize",
    ):
        return await administrador_en_persona(admin)
    return admin


def _exigir_relevo(user_id: int) -> None:
    """Como en ``DELETE /me``: anonimizar no deja un equipo sin quien lo administre.

    La consola no traspasa la propiedad, así que el mensaje dice quién puede y cómo.
    """
    if huerfanas := organizaciones_con_unico_owner(user_id):
        raise HTTPException(
            status_code=409,
            detail=(
                "Es la única persona propietaria de "
                f"{', '.join(f'«{nombre}»' for nombre in huerfanas)}. Antes tiene que "
                "traspasar la propiedad o borrar la organización, desde «Equipo». Si su "
                "cuenta está desactivada, reactívala; si no puede entrar, mándale un "
                "enlace de contraseña desde su ficha."
            ),
        )


def _mandar_enlace_de_contrasena(target: UsuarioPorId) -> bool:
    """La regla de siempre: una contraseña solo para quien podría entrar con ella."""
    email = target["email"]
    if not email or target["deactivated_at"] is not None:
        raise HTTPException(
            status_code=409, detail="La cuenta está desactivada: reactívala antes de escribirle."
        )
    if not target["is_admin"] and not acceso_oauth_permitido(email):
        raise HTTPException(
            status_code=409,
            detail="Su correo no tiene acceso concedido, y sin él la contraseña no le "
            "dejaría entrar. Dáselo en «Dar acceso sin solicitud», en Accesos y claves.",
        )
    return enviar_enlace_del_administrador(target["id"], email)


@router.post("/{user_id}/deactivate")
def admin_deactivate_user(
    user_id: int,
    body: DeactivateBody,
    admin: Principal = Depends(_admin_de_la_accion),
) -> AdminUserAction:
    """Acciones del administrador sobre la cuenta de otra persona (RFC 2026-12-31).

    Dar de baja o anonimizar revoca además sesiones y API keys ya emitidas: el
    soft-delete de ``users`` solo impide autenticaciones nuevas, así que sin
    esto una baja dejaba vivas todas las credenciales que el usuario ya tenía
    en la mano. Es la misma limpieza que hace el borrado GDPR self-service
    (``api.routes.me.delete_my_data``). ``reactivate`` no revoca nada porque no
    hay credencial que invalidar, y no devuelve el rol de administrador, que la
    baja retira.
    """
    if user_id == admin.get("user_id"):
        raise HTTPException(status_code=400, detail="No puedes hacer esto con tu propia cuenta.")
    target = get_user_by_id(user_id, include_deactivated=True)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")

    correo_enviado: bool | None = None
    if body.action == "deactivate":
        deactivate_user(user_id)
    elif body.action == "reactivate":
        reactivate_user(user_id)
    elif body.action == "anonymize":
        _exigir_relevo(user_id)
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
    elif body.action == "send_password_link":
        correo_enviado = _mandar_enlace_de_contrasena(target)
    elif body.action == "unlock_login":
        if target["email"]:
            quitar_pausa_de_la_cuenta(target["email"])
        clear_mfa_attempts(user_id)
    elif body.action == "remove_totp":
        if not has_confirmed_totp(user_id):
            raise HTTPException(
                status_code=409, detail="Esta cuenta no tiene la verificación en dos pasos."
            )
    elif body.action != "revoke_sessions":
        raise HTTPException(
            status_code=400, detail=f"Invalid action. Use: {'|'.join(_EVENTO_POR_ACCION)}."
        )

    detail: dict[str, Any] = {"action": body.action}
    if body.action in ("deactivate", "anonymize", "revoke_sessions", "remove_totp"):
        detail["sessions_revoked"] = revoke_all_sessions(user_id)
        detail["mcp_tokens_revoked"] = revocar_tokens_mcp(user_id)
        if body.action in ("deactivate", "anonymize"):
            detail["api_keys_revoked"] = revoke_all_api_keys_for_user(user_id)
        log.info("admin_user_credentials_revoked", user_id=user_id, **detail)
    if body.action == "remove_totp":
        # Después de cerrar sesiones: si eso falla, el factor sigue puesto y se puede repetir.
        delete_totp(user_id)
        clear_mfa_attempts(user_id)
        correo_enviado = bool(target["email"]) and avisar_segundo_factor_quitado(
            str(target["email"])
        )
    if correo_enviado is not None:
        detail["email_sent"] = correo_enviado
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
    return AdminUserAction(status="ok", action=body.action, correo_enviado=correo_enviado)
