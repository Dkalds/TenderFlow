"""Endpoints GDPR: export y borrado de datos de usuario.

GET  /api/v1/me/data      — exporta todos los datos del usuario (zip JSON)
DELETE /api/v1/me         — anonimiza todos los datos del usuario
POST /api/v1/auth/logout-all — revoca todas las sesiones activas

Autenticación dual (F13·C3.1, plan Pliegos+RAG): ``/me/data`` y ``/me`` aceptan
sesión OAuth o API key (``require_any_auth``) — antes solo funcionaban con API
key, dejando fuera de la exportación/borrado autoservicio a los usuarios que
solo tienen sesión web (la mayoría — ver GDPR UI en mi-perfil, C3.3b).

Identificación de los datos "de usuario" (watchlist/reglas/perfil/notificaciones):
``user_key`` — la misma clave opaca ``sha256(email o key_hash)[:16]`` que usan
``watchlist_rules``/``watchlist_items``/``competitive``/``user_profiles``, NO el
``key_hash`` crudo (ver ``services/gdpr.py`` para el detalle del bug que esto
corrige). La identificación de API keys/audit log sigue siendo específica del
método de autenticación de la request (no se resuelve por nombre/email para
evitar colisiones GDPR).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from api.auth import create_api_key as create_api_key
from api.concurrency import run_db
from api.routes import _me_cuenta, _me_gdpr, _me_keys, _me_profile
from api.routes._me_gdpr import (
    DeleteMyDataRequest as DeleteMyDataRequest,
)
from api.routes._me_gdpr import (
    delete_my_data as delete_my_data,
)
from api.routes._me_gdpr import (
    export_my_data as export_my_data,
)
from api.routes._me_gdpr import (
    logout_all as logout_all,
)
from api.routes._me_keys import (
    _SCOPES_RESERVADOS as _SCOPES_RESERVADOS,
)
from api.routes._me_keys import (
    _SUFIJO_ROTADA as _SUFIJO_ROTADA,
)
from api.routes._me_keys import (
    CreatedKey as CreatedKey,
)
from api.routes._me_keys import (
    CreateKeyBody as CreateKeyBody,
)
from api.routes._me_keys import (
    MyApiKeyOut as MyApiKeyOut,
)
from api.routes._me_keys import (
    MyApiKeysResult as MyApiKeysResult,
)
from api.routes._me_keys import (
    RotatedKey as RotatedKey,
)
from api.routes._me_keys import (
    _validar_scopes as _validar_scopes,
)
from api.routes._me_keys import (
    create_my_key as create_my_key,
)
from api.routes._me_keys import (
    list_my_keys as list_my_keys,
)
from api.routes._me_keys import (
    revoke_my_key as revoke_my_key,
)
from api.routes._me_keys import (
    rotate_my_key as rotate_my_key,
)
from api.routes._me_profile import (
    _CPV_RE as _CPV_RE,
)
from api.routes._me_profile import (
    _MAX_CPVS as _MAX_CPVS,
)
from api.routes._me_profile import (
    UserProfileBody as UserProfileBody,
)
from api.routes._me_profile import (
    _invalidate_profile_scoring as _invalidate_profile_scoring,
)
from api.routes._me_profile import (
    delete_profile as delete_profile,
)
from api.routes._me_profile import (
    preview_profile as preview_profile,
)
from api.routes._me_profile import (
    put_profile as put_profile,
)
from api.routes.dual_auth import require_any_auth, require_recent_session
from api.tenancy import require_organization
from db.audit import log_event as log_event
from db.mcp_oauth import revocar_de_usuario as revocar_de_usuario
from db.repositories.api_keys import ApiKeyRepository as ApiKeyRepository
from db.sessions import (
    list_active_sessions,
    revoke_other_sessions,
    revoke_session_by_public_id,
    session_public_id,
)
from db.sessions import (
    revoke_all_sessions as revoke_all_sessions,
)
from observability.logging import get_logger
from services.gdpr import (
    anonymize_user_data as anonymize_user_data,
)
from services.gdpr import (
    export_account_data as export_account_data,
)
from services.gdpr import (
    export_audit_log as export_audit_log,
)
from services.gdpr import (
    export_collaboration_data as export_collaboration_data,
)
from services.gdpr import (
    export_feedback as export_feedback,
)
from services.gdpr import (
    export_follows as export_follows,
)
from services.gdpr import (
    export_saved_filters as export_saved_filters,
)
from services.gdpr import (
    export_user_notifications as export_user_notifications,
)
from services.gdpr import (
    export_user_profile as export_user_profile,
)
from services.gdpr import (
    export_watchlist as export_watchlist,
)
from services.gdpr import (
    export_watchlist_items as export_watchlist_items,
)
from services.gdpr import (
    export_watchlist_rules as export_watchlist_rules,
)
from services.gdpr import (
    organizaciones_con_unico_owner as organizaciones_con_unico_owner,
)
from services.gdpr import (
    revoke_all_api_keys_for_user as revoke_all_api_keys_for_user,
)
from services.gdpr import (
    set_key_expiry as set_key_expiry,
)
from shared.audit_events import AUTH_SESSION_REVOKED
from shared.dto import SessionsRevoked, StatusOk
from shared.identity import Principal, actor_del_principal, user_key_from_email

log = get_logger(__name__)

router = APIRouter(tags=["me"])

_key_repo = ApiKeyRepository()
# Re-exportado para `api.routes._me_gdpr` y sus parches en tests.
revocar_tokens_mcp = revocar_de_usuario


def _user_key(ctx: Principal) -> str:
    """La clave heredada del usuario, para borrar lo que aún se guarda por ella.

    Solo la usan el borrado RGPD y el del perfil, que alcanzan filas antiguas
    sin ``user_id``. Se deriva aquí con ``shared.identity.user_key_from_email``
    —la única derivación canónica— del correo y el id que todo principal lleva:
    desde 2026-11 el principal ya no la trae, para que ninguna ruta nueva la
    use como identidad (ADR-030).
    """
    return user_key_from_email(ctx["email"], int(ctx["user_id"]))


def _anonimizar_datos_cuenta(ctx: Principal, key_id: int | None, user_id: int) -> None:
    """Puente para ``_me_gdpr`` que mantiene la derivación heredada dentro de este módulo."""
    anonymize_user_data(_user_key(ctx), key_id, user_id=user_id)


def _eliminar_perfil_usuario(ctx: Principal, user_id: int) -> None:
    """Puente para ``_me_profile`` que mantiene la clave heredada dentro de este módulo."""
    from db.repositories.user_profiles import delete_user_profile

    delete_user_profile(_user_key(ctx), user_id=user_id)


def _actor_key(ctx: Principal) -> str:
    """Quién actúa, para el audit log: la convención única de ``shared.identity``.

    Hasta 2026-10 recortaba ``key_hash`` o el **correo** a ocho caracteres;
    ADR-030 §D no admite correos en ``audit_log``.
    """
    return actor_del_principal(ctx)


router.include_router(_me_gdpr.router)
router.include_router(_me_cuenta.router)


class SessionOut(BaseModel):
    """Una sesión activa del usuario (C2.1).

    **No lleva el token ni el hash completo.** El token abre la sesión; el hash
    no abre nada pero tampoco hay razón para publicarlo. `id` es un prefijo del
    hash: estable, no reversible, y suficiente para revocar.
    """

    id: str
    created_at: str | None = None
    #: Última petición de esa sesión; se escribe como mucho cada pocos minutos.
    last_seen_at: str | None = None
    expires_at: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    #: `True` en la sesión desde la que se hace la petición. Sin esta marca, el
    #: usuario no sabe cuál de la lista cerraría su propia sesión.
    actual: bool = False


class SessionsResult(BaseModel):
    items: list[SessionOut] = Field(default_factory=list)


@router.get(
    "/me/sessions",
    summary="Listar mis sesiones activas",
    responses={401: {"description": "No autenticado"}},
)
async def list_my_sessions(
    request: Request,
    ctx: Principal = Depends(require_any_auth),
) -> SessionsResult:
    """Sesiones abiertas del usuario, con la actual marcada.

    `db/sessions.py::list_active_sessions` existía desde siempre y **nadie la
    llamaba** (hecho 7 del plan complementario): el usuario solo tenía
    `POST /auth/logout-all`, o sea cerrar todas o ninguna.
    """
    user_id = int(ctx.get("user_id") or 0)
    if not user_id:
        return SessionsResult()

    filas = await run_db(list_active_sessions, user_id)
    hash_actual = _hash_de_la_sesion_actual(request)

    return SessionsResult(
        items=[
            SessionOut(
                id=session_public_id(str(fila["token_hash"])),
                created_at=fila.get("created_at"),
                last_seen_at=fila.get("last_seen_at"),
                expires_at=fila.get("expires_at"),
                ip=fila.get("ip"),
                user_agent=fila.get("user_agent"),
                actual=bool(hash_actual and fila["token_hash"] == hash_actual),
            )
            for fila in filas
        ]
    )


@router.delete(
    "/me/sessions",
    summary="Cerrar todas mis sesiones menos esta",
    responses={403: {"description": "Requiere una sesión de navegador reciente"}},
)
async def delete_my_other_sessions(
    request: Request,
    ctx: Principal = Depends(require_recent_session()),
) -> SessionsRevoked:
    """Cierra las demás sesiones y deja abierta la que lo pide.

    ``POST /auth/logout-all`` cierra también la propia: quien quería echar a los
    demás dispositivos tenía que salir y volver a entrar.
    """
    user_id = int(ctx["user_id"])
    # `require_recent_session` ya exige cookie: el hash siempre está.
    n = await run_db(revoke_other_sessions, user_id, _hash_de_la_sesion_actual(request) or "")
    await run_db(
        log_event,
        event_type=AUTH_SESSION_REVOKED,
        actor=_actor_key(ctx),
        resource=f"user:{user_id}",
        detail={"menos_la_actual": True, "revoked": n},
    )
    log.info("other_sessions_revoked", user_id=user_id, n=n)
    return SessionsRevoked(status="ok", sessions_revoked=n)


@router.delete(
    "/me/sessions/{session_id}",
    summary="Revocar UNA sesión propia",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "La sesión no existe o no es tuya"}},
)
async def delete_my_session(
    session_id: str,
    ctx: Principal = Depends(require_recent_session()),
) -> None:
    """Cierra una sesión concreta sin tocar las demás.

    Exige sesión reciente (`require_recent_session`), igual que el borrado de
    cuenta: cerrar la sesión de otro dispositivo es la acción que alguien con
    una cookie robada usaría para expulsar al dueño.
    """
    user_id = int(ctx.get("user_id") or 0)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sesión no encontrada.")

    ok = await run_db(revoke_session_by_public_id, user_id, session_id)
    if not ok:
        # 404 y no 403: distinguirlos diría si el id existe, que es justo lo que
        # un enumerador quiere saber.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sesión no encontrada.")

    await run_db(
        log_event,
        event_type=AUTH_SESSION_REVOKED,
        actor=_actor_key(ctx),
        resource=f"user:{user_id}",
        detail={"session_id": session_id},
    )
    log.info("session_revoked", user_id=user_id)


def _hash_de_la_sesion_actual(request: Request) -> str | None:
    """Hash de la cookie de sesión de ESTA petición, si la hay.

    Se calcula aquí y no se pide a `db/sessions` porque la única entrada es la
    cookie, que es de la capa HTTP. Una petición con API key no tiene sesión y
    devuelve `None`: entonces ninguna fila sale marcada como actual, que es
    correcto.
    """
    from api.routes.auth import SESSION_COOKIE

    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    from db.sessions import _hash_token

    return _hash_token(token)


#: Vocabulario de canal y frecuencia que acepta el contrato; el mismo que
#: `CANALES` y `FRECUENCIAS` de `db/repositories/notification_preferences.py`.
CanalNotificacion = Literal["email", "in_app", "webhook"]
FrecuenciaNotificacion = Literal["immediate", "daily", "off"]


class NotificationPreference(BaseModel):
    """Una preferencia de notificación (C2.7).

    `organization_id` `None` = la preferencia del usuario **en todas partes**.
    Con organización, solo en ese equipo: alguien que quiere el digest diario de
    su consultora y nada de su cooperativa no puede expresarlo con una fila.
    """

    tipo: str
    canal: CanalNotificacion
    frecuencia: FrecuenciaNotificacion
    organization_id: int | None = None


class _CanalYFrecuencia(BaseModel):
    """`canal` y `frecuencia` de una fila de `prefs.listar`, ya con su `Literal`.

    Existe para que `get_notification_preferences` construya
    `NotificationPreference` con valores tipados. Las filas son
    `dict[str, Any]` y un `Any` cabe en cualquier `Literal`: pasado tal cual,
    mypy no lo compara con el tipo del campo, y con el `str()` que llevaba la
    ruta hacía falta un `type: ignore`. Con los dos valores validados aquí, mypy
    comprueba los nombres y los obligatorios del constructor, el atributo que se
    lee y que a `canal` no llegue una frecuencia ni a `frecuencia` un canal.

    No cambia qué se acepta. Las dos columnas son `TEXT NOT NULL` y psycopg las
    entrega como `str`, así que ese `str()` no convertía nada; y los `Literal`
    son los de `NotificationPreference`, con la misma configuración por defecto,
    que los vuelve a validar al construirse. Una fila fuera del vocabulario sigue
    dando `ValidationError`, con los errores de los dos campos juntos y los
    mismos `loc`, tipo y mensaje; solo el título del error nombra esta clase en
    vez de `NotificationPreference`.
    """

    canal: CanalNotificacion
    frecuencia: FrecuenciaNotificacion


class NotificationChannelOut(BaseModel):
    """Un canal por el que sale un aviso y lo que se puede elegir en él.

    `frecuencias` solo trae las que cambian algo, y `defecto` es lo que pasa
    hoy con quien no ha tocado nada: Ajustes no puede ofrecer un valor sin efecto.
    """

    canal: CanalNotificacion
    frecuencias: list[FrecuenciaNotificacion]
    defecto: FrecuenciaNotificacion


class NotificationTypeOut(BaseModel):
    """Un tipo de aviso configurable, con su etiqueta, su grupo y sus canales."""

    tipo: str
    label: str
    grupo: str
    canales: list[NotificationChannelOut]


class NotificationPreferencesResult(BaseModel):
    """Preferencias explícitas, los defectos que aplican y el catálogo de tipos.

    `defaults` no es decorativo: la lista de `items` solo trae lo que el usuario
    fijó, y sin conocer el defecto de cada canal el frontend no puede pintar el
    estado real de un ajuste que nadie ha tocado.

    `tipos` tampoco: sin él, la pantalla tendría que llevar su propia lista de
    avisos, y esa lista se queda atrás en cuanto nace uno nuevo — el usuario
    deja de poder configurarlo y nada falla (ADR-014).
    """

    items: list[NotificationPreference] = Field(default_factory=list)
    defaults: dict[str, str] = Field(default_factory=dict)
    tipos: list[NotificationTypeOut] = Field(default_factory=list)


def _tipos_configurables() -> list[NotificationTypeOut]:
    from db.repositories.notification_preferences import AVISOS

    return [
        NotificationTypeOut(
            tipo=aviso.tipo,
            label=aviso.etiqueta,
            grupo=aviso.grupo,
            canales=[
                NotificationChannelOut.model_validate(canal, from_attributes=True)
                for canal in aviso.canales
            ],
        )
        for aviso in AVISOS
    ]


@router.get(
    "/me/notification-preferences",
    summary="Mis preferencias de notificación",
)
async def get_notification_preferences(
    organization_id: int | None = Query(None, description="Acota a una organización"),
    ctx: Principal = Depends(require_any_auth),
) -> NotificationPreferencesResult:
    """Qué avisos quiere recibir el usuario, y por dónde.

    Ninguna tabla las modelaba (hecho 13 del plan complementario) y el
    despachador de eventos de v2 S4.6 las necesita.
    """
    from db.repositories import notification_preferences as prefs

    user_id = int(ctx.get("user_id") or 0)
    if not user_id:
        return NotificationPreferencesResult(
            defaults=dict(prefs.DEFECTOS),
            tipos=_tipos_configurables(),
        )

    filas = await run_db(prefs.listar, user_id, organization_id=organization_id)
    items: list[NotificationPreference] = []
    for f in filas:
        vocabulario = _CanalYFrecuencia.model_validate(f)
        items.append(
            NotificationPreference(
                tipo=str(f["tipo"]),
                canal=vocabulario.canal,
                frecuencia=vocabulario.frecuencia,
                organization_id=f.get("organization_id"),
            )
        )
    return NotificationPreferencesResult(
        items=items,
        defaults=dict(prefs.DEFECTOS),
        tipos=_tipos_configurables(),
    )


@router.put(
    "/me/notification-preferences",
    summary="Fijar mis preferencias de notificación",
)
async def put_notification_preferences(
    body: list[NotificationPreference],
    ctx: Principal = Depends(require_any_auth),
) -> StatusOk:
    """Guarda las preferencias enviadas. Idempotente por `(org, tipo, canal)`.

    Un `PUT` que solo **añade o pisa** lo enviado, sin borrar lo que no viene:
    el frontend manda lo que el usuario tocó, y una semántica de reemplazo total
    haría que abrir Ajustes en una pantalla estrecha —donde no caben todos los
    tipos— borrase los ajustes que no se llegaron a renderizar.
    """
    from db.repositories import notification_preferences as prefs

    user_id = int(ctx.get("user_id") or 0)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado.")

    def _guardar() -> None:
        # Todas en una transacción: una inválida no deja guardadas las demás.
        prefs.guardar_varias(
            user_id,
            [(p.tipo, p.canal, p.frecuencia, p.organization_id) for p in body],
        )

    try:
        await run_db(_guardar)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    log.info("notification_preferences_updated", user_id=user_id, n=len(body))
    return StatusOk(status="ok")


class ConsultasRecientes(BaseModel):
    """Las consultas recientes del Investigador, la más reciente primero."""

    consultas: list[str] = Field(default_factory=list)


class NuevaConsultaReciente(BaseModel):
    """Una consulta que se acaba de buscar."""

    consulta: str = Field(min_length=1, description="Lo que se escribió en la caja.")

    @field_validator("consulta")
    @classmethod
    def _limpia(cls, valor: str) -> str:
        from db.repositories.consultas_recientes import MAX_LARGO

        limpia = " ".join(valor.split())
        if not limpia:
            raise ValueError("La consulta está vacía.")
        if len(limpia) > MAX_LARGO:
            raise ValueError(f"La consulta no puede pasar de {MAX_LARGO} caracteres.")
        return limpia


@router.get(
    "/me/consultas-recientes",
    summary="Mis consultas recientes del Investigador",
)
async def get_consultas_recientes(
    ctx: Principal = Depends(require_any_auth),
) -> ConsultasRecientes:
    """Las últimas consultas que buscó el usuario, en cualquier navegador.

    Hasta 2026-11 vivían en el ``localStorage`` de cada navegador; ahora ese
    almacén es solo la caché de esta lista.
    """
    from db.repositories import consultas_recientes

    return ConsultasRecientes(
        consultas=await run_db(consultas_recientes.listar, int(ctx["user_id"]))
    )


@router.post(
    "/me/consultas-recientes",
    summary="Apuntar una consulta reciente del Investigador",
)
async def post_consulta_reciente(
    body: NuevaConsultaReciente,
    ctx: Principal = Depends(require_any_auth),
) -> ConsultasRecientes:
    """La sube al principio de la lista (o la añade) y devuelve la lista nueva.

    La frase es la estrategia comercial de quien la escribe: no se registra en
    el log, como en ``/search/semantic``.
    """
    from db.repositories import consultas_recientes

    return ConsultasRecientes(
        consultas=await run_db(consultas_recientes.registrar, int(ctx["user_id"]), body.consulta)
    )


router.include_router(_me_keys.router)


class UserProfileOut(BaseModel):
    """Perfil devuelto al cliente."""

    user_key: str | None = None
    weights: dict[str, int] | None = None
    afinidad_keywords: list[str] | None = None
    cpvs: list[str] | None = None
    importe_min: float | None = None
    importe_max: float | None = None
    updated_at: str | None = None
    organization_id: int | None = None
    visibility: Literal["private", "organization"] = "private"
    inherited: bool = False


@router.get("/me/profile", summary="Obtener el perfil de scoring del usuario")
async def get_profile(
    ctx: Principal = Depends(require_organization()),
) -> UserProfileOut:
    """Devuelve el perfil de scoring personalizado del usuario.

    Si no tiene perfil configurado, devuelve un objeto vacio.
    """
    from db.repositories.user_profiles import get_user_profile

    user_id = int(ctx["user_id"])
    raw = await run_db(get_user_profile, ctx["organization_id"], user_id=user_id)
    if raw is None:
        return UserProfileOut()
    # «Heredado» = de otra persona. Por id, que es la PK desde v135: tras un
    # cambio de correo el perfil propio lleva la clave antigua.
    propio = raw.get("user_id") == user_id
    return UserProfileOut(
        user_key=raw.get("user_key"),
        weights=raw.get("weights"),
        afinidad_keywords=raw.get("afinidad_keywords"),
        cpvs=raw.get("cpvs"),
        importe_min=raw.get("importe_min"),
        importe_max=raw.get("importe_max"),
        updated_at=raw.get("updated_at"),
        organization_id=raw.get("organization_id"),
        visibility=raw.get("visibility") or "private",
        inherited=not propio,
    )


router.include_router(_me_profile.router)
