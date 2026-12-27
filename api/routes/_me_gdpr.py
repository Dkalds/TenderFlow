"""Sub-rutas GDPR y revocación global de sesiones bajo ``/me`` y ``/auth/logout-all``."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from api.routes.dual_auth import require_any_auth, require_recent_session
from db.database import now_utc_iso
from observability.logging import get_logger
from services import biblioteca
from services.gdpr import secciones_truncadas
from shared.audit_events import AUTH_LOGOUT_ALL, GDPR_DELETE, GDPR_EXPORT
from shared.dto import SessionsRevoked, StatusMessage
from shared.identity import Principal

log = get_logger(__name__)
router = APIRouter()


class DeleteMyDataRequest(BaseModel):
    """Explicit confirmation prevents a forged or accidental destructive call."""

    confirmation: Literal["DELETE"]


class CuentaEliminada(StatusMessage):
    """La cuenta ya no existe; ``message`` dice qué quedó pendiente, si algo quedó."""

    #: Documentos de su biblioteca personal que el almacén no dejó borrar.
    documentos_sin_borrar: int


# response_class evita el content application/json {} por defecto: la
# respuesta es un ZIP y su contrato lo declara `responses`.
@router.get(
    "/me/data",
    summary="GDPR — exportar todos mis datos",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
def export_my_data(ctx: Principal = Depends(require_any_auth)) -> Response:
    """Exporta watchlist, seguimientos, reglas, perfil, notificaciones, feedback, API keys y
    audit log en un ZIP JSON. Funciona con sesión OAuth o API key.
    """
    from api.routes import me as _me

    uid = int(ctx["user_id"])
    key_name = str(ctx.get("email") or uid)

    # Recolectar TODAS las secciones antes de empaquetar el ZIP: un fallo de BD
    # en cualquiera de ellas aborta con 503 en lugar de entregar un archivo
    # silenciosamente incompleto (RGPD Art. 15/20).
    try:
        api_keys_data = _me._key_repo.get_all_for_user(uid)
        # ``user_id`` (v129): el export cubre lo guardado bajo cualquier correo
        # anterior de la persona, no sólo la clave del actual.
        watchlist = _me.export_watchlist(uid)
        watchlist_items = _me.export_watchlist_items(uid)
        seguimientos = _me.export_follows(uid)
        watchlist_rules = _me.export_watchlist_rules(uid)
        perfiles = _me.export_user_profiles(uid)
        vistas = _me.export_saved_filters(uid)
        notifications = _me.export_user_notifications(uid)
        feedback = _me.export_feedback(uid)
        audit = _me.export_audit_log(_me._actor_key(ctx), user_id=uid, strict=True)
        collaboration = _me.export_collaboration_data(uid)
        # Lo que el borrado ya alcanza y antes el export omitía (cuenta, accesos,
        # sesiones, preferencias, descartes, votos del asistente, tareas).
        cuenta = _me.export_account_data(uid)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("gdpr_export_section_failed", user_id=uid)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo completar la exportación de datos; inténtalo de nuevo.",
        ) from exc

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("api_keys.json", json.dumps(api_keys_data, ensure_ascii=False, indent=2))
        zf.writestr("watchlist.json", json.dumps(watchlist, ensure_ascii=False, indent=2))
        zf.writestr(
            "watchlist_items.json", json.dumps(watchlist_items, ensure_ascii=False, indent=2)
        )
        zf.writestr("follows.json", json.dumps(seguimientos, ensure_ascii=False, indent=2))
        zf.writestr(
            "watchlist_rules.json", json.dumps(watchlist_rules, ensure_ascii=False, indent=2)
        )
        zf.writestr("perfiles_scoring.json", json.dumps(perfiles, ensure_ascii=False, indent=2))
        zf.writestr("vistas_guardadas.json", json.dumps(vistas, ensure_ascii=False, indent=2))
        zf.writestr("notificaciones.json", json.dumps(notifications, ensure_ascii=False, indent=2))
        zf.writestr("feedback.json", json.dumps(feedback, ensure_ascii=False, indent=2))
        zf.writestr("audit.json", json.dumps(audit, ensure_ascii=False, indent=2))

        for filename, rows in collaboration.items():
            zf.writestr(
                f"{filename}.json",
                json.dumps(rows, ensure_ascii=False, indent=2),
            )

        for filename, rows in cuenta.items():
            zf.writestr(
                f"{filename}.json",
                json.dumps(rows, ensure_ascii=False, indent=2, default=str),
            )

        meta = {
            "exported_at": now_utc_iso(),
            "key_name": key_name,
            "auth_method": ctx.get("auth_method"),
            # Secciones que llegaron a su tope de filas: pueden estar truncadas.
            "truncated_sections": secciones_truncadas(
                {
                    "watchlist": watchlist,
                    "watchlist_items": watchlist_items,
                    "feedback": feedback,
                    "audit": audit,
                    "follows": seguimientos,
                    "notificaciones": notifications,
                    **collaboration,
                    **cuenta,
                }
            ),
        }
        zf.writestr("metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))

    buf.seek(0)
    _me.log_event(
        event_type=GDPR_EXPORT,
        actor=_me._actor_key(ctx),
        outcome="success",
    )
    log.info("gdpr_export_generated", key_name=key_name)
    # Cuerpo único: el ZIP ya está entero en memoria, e iterarlo como stream lo
    # partía por cada byte `\n` en un salto al threadpool por trozo.
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=my_data_{now_utc_iso()[:10]}.zip"},
    )


@router.delete(
    "/me",
    summary="GDPR — anonimizar y eliminar mis datos",
    status_code=200,
)
def delete_my_data(
    body: DeleteMyDataRequest,
    ctx: Principal = Depends(require_recent_session()),
) -> CuentaEliminada:
    """Anonimiza watchlist/reglas/perfil/notificaciones y revoca credenciales.

    Requiere una sesión de navegador autenticada recientemente; una API key
    no puede ejecutar la operación.  Anonimiza la cuenta (RGPD Art.17 —
    ``db.users.anonymize_user``), revoca todas las sesiones activas y
    desactiva todas las API keys que el usuario tuviera creadas.
    """
    from api.routes import me as _me

    key_id = ctx.get("api_key_id")
    user_id = int(ctx["user_id"])
    # Sin esto, borrar la cuenta del único owner deja el espacio compartido sin
    # quien lo administre; antes de irse traspasa la propiedad o lo elimina.
    huerfanas = _me.organizaciones_con_unico_owner(user_id)
    if huerfanas:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Eres la única persona propietaria de {', '.join(f'«{n}»' for n in huerfanas)}. "
                "Traspasa la propiedad o borra la organización antes de eliminar tu cuenta."
            ),
        )
    _me._anonimizar_datos_cuenta(ctx, key_id, user_id)

    from db.users import anonymize_user

    resource = f"user:{user_id}"
    anonymize_user(user_id)
    _me.revoke_all_sessions(user_id)
    _me.revoke_all_api_keys_for_user(user_id)
    _me.revocar_tokens_mcp(user_id)
    # Lo último: espera al almacén, y para entonces la cuenta ya está cerrada.
    sin_borrar = biblioteca.purgar_personal(user_id)

    _me.log_event(
        event_type=GDPR_DELETE,
        actor=_me._actor_key(ctx),
        outcome="success",
        resource=resource,
        detail={"documentos_sin_borrar": sin_borrar} if sin_borrar else "",
    )
    log.info(
        "gdpr_delete_executed",
        auth_method=ctx.get("auth_method"),
        documentos_sin_borrar=sin_borrar,
    )
    mensaje = "Datos anonimizados y credenciales revocadas."
    if sin_borrar:
        mensaje += (
            f" Quedan documentos de tu biblioteca personal sin borrar ({sin_borrar}) por un "
            "fallo del almacén: ha quedado registrado para repetir el borrado."
        )
    return CuentaEliminada(status="ok", message=mensaje, documentos_sin_borrar=sin_borrar)


@router.post(
    "/auth/logout-all",
    summary="Revocar todas las sesiones activas",
    status_code=200,
)
def logout_all(ctx: Principal = Depends(require_any_auth)) -> SessionsRevoked:
    """Revoca todas las sesiones server-side del usuario, también las de clientes MCP."""
    from api.routes import me as _me

    user_id = int(ctx["user_id"])
    if user_id:
        n = _me.revoke_all_sessions(user_id)
        mcp = _me.revocar_tokens_mcp(user_id)
        _me.log_event(
            event_type=AUTH_LOGOUT_ALL,
            actor=_me._actor_key(ctx),
            user_id=user_id,
            resource=f"user:{user_id}",
            detail={"sessions_revoked": n, "mcp_tokens_revoked": mcp},
        )
        log.info("logout_all", user_id=user_id, revoked=n, mcp_revoked=mcp)
        return SessionsRevoked(status="ok", sessions_revoked=n)
    return SessionsRevoked(status="ok", sessions_revoked=0)
