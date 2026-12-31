"""Autenticación dual con una única identidad y CSRF centralizado.

Una API key es una credencial ligada a un usuario; jamás sustituye su identidad
ni convierte por sí misma a alguien en administrador.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

from fastapi import (
    BackgroundTasks,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Request,
    Security,
    status,
)
from fastapi.security import APIKeyHeader

from api.concurrency import run_db
from api.errors import ReautenticacionRequerida
from config import settings
from observability.logging import get_logger
from shared.dates import instante_utc
from shared.identity import Principal

log = get_logger(__name__)

_API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _texto(valor: object) -> str | None:
    """Columna de texto del dueño de la clave (``users.email``, ``display_name``)."""
    return None if valor is None else str(valor)


async def require_any_auth(
    request: Request,
    api_key_raw: str | None = Security(_API_KEY_HEADER),
    session: str | None = Cookie(default=None, alias="session"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> Principal:
    """Acepta sesión o API key, devolviendo un principal coherente.

    Las mutaciones autenticadas con cookie exigen CSRF. Las API keys sin un
    usuario propietario se rechazan en producción para impedir que una misma
    persona se fragmente en identidades por credencial.

    La validación de la API key delega en
    ``api.auth.validate_api_key_credential`` — el mismo núcleo (comparación en
    tiempo constante, defensa anti-timing, 503 ante error de BD, expiración,
    scopes y ``last_used``) que usa ``require_api_key``.
    """
    if session:
        from api.routes.auth.comun import _reject_bad_csrf, get_current_session_user

        session_user = await get_current_session_user(session)
        if session_user.get("mfa_required") and not session_user.get("mfa_verified_at"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="MFA verification required for this session.",
            )
        # La misma validación que `require_csrf`, vida del token incluida. Esta
        # rama tuvo primero su propia copia de la comparación y después su
        # propio `max_age` de 24 h: cuando la sesión se hizo deslizante (#311)
        # solo se acordó el otro sitio, y pasado un día del login toda mutación
        # por aquí daba 403 con la sesión viva.
        if request.method.upper() in _UNSAFE_METHODS:
            _reject_bad_csrf(session_user, x_csrf_token)
        session_user["auth_method"] = "session"
        return session_user

    if api_key_raw:
        from api.auth import validate_api_key_credential

        ctx = await validate_api_key_credential(
            api_key_raw,
            method=request.method,
            path=request.url.path,
            background_tasks=background_tasks,
        )
        user_id = ctx.user_id
        if user_id is None:
            # El núcleo ya rechazó keys sin propietario en prod/staging.
            # Compatibilidad temporal exclusiva de desarrollo/tests.
            user_id = ctx.key_id
            owner: Mapping[str, object] | None = None
        else:
            # La validación ya leyó al propietario (y rechazó la clave si la
            # cuenta está dada de baja); volver a pedirlo era otra consulta por
            # cada petición autenticada con API key.
            owner = ctx.owner
            if owner is None:
                from db.users import get_user_by_id

                owner = await run_db(get_user_by_id, user_id)
            if owner is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED, detail="API key owner inactive"
                )

        scopes = ctx.scopes
        email = _texto(owner.get("email")) if owner is not None else None
        return {
            "user_id": user_id,
            "api_key_id": ctx.key_id,
            "email": email,
            "display_name": _texto(owner.get("display_name")) if owner is not None else None,
            "is_admin": bool(owner and owner.get("is_admin"))
            and ("*" in scopes or "admin" in scopes),
            # El rol del dueño *hoy*, sin mirar los scopes de la clave: para las
            # rutas que exigen un administrador pero que un script legítimo
            # alcanza con una clave de scope estrecho (`feedback:write`).
            "owner_is_admin": bool(owner and owner.get("is_admin")),
            "auth_method": "api_key",
            "key_hash": ctx.key_hash,
            "scopes": scopes,
        }

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide session cookie or X-API-Key header.",
    )


async def require_admin(user: Principal = Depends(require_any_auth)) -> Principal:
    """Exige que el principal autenticado (sesión o API key) sea admin.

    Antes triplicado idénticamente en admin_users.py/feature_flags.py/
    webhooks.py — un solo sitio evita que una copia diverja de las otras dos.
    """
    if not user.get("is_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required.")
    return user


def id_del_actor(principal: Principal) -> int | None:
    """``users.id`` de quien actúa, para ``audit_log.user_id`` (ADR-030 §D).

    Sin él la fila se guarda con ``user_id`` NULL y la identidad del actor
    queda solo como texto en ``actor``. ``None`` para una clave sin dueño.
    """
    valor = principal.get("user_id")
    return int(valor) if valor is not None else None


def require_recent_session() -> Callable[..., Awaitable[Principal]]:
    """Require a freshly authenticated browser session for destructive actions.

    API keys are excellent for automation but should not be sufficient to
    delete an account or weaken MFA.  A session may be used only while its
    original authentication is recent; TOTP-enabled accounts must also have a
    recent successful second-factor verification.
    """

    async def _dependency(ctx: Principal = Depends(require_any_auth)) -> Principal:
        if ctx.get("auth_method") != "session":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This operation requires a recent browser session.",
            )

        def _parse_timestamp(value: object) -> datetime | None:
            return instante_utc(value) if isinstance(value, str) and value else None

        now = datetime.now(UTC)
        authenticated_at = _parse_timestamp(ctx.get("authenticated_at"))
        if (
            authenticated_at is None
            or (now - authenticated_at).total_seconds() > settings.SENSITIVE_ACTION_MAX_AGE_SECONDS
        ):
            # Un tipo propio y no un 403 cualquiera: éste se arregla volviendo
            # a entrar, y la consola lo ofrece en vez de decir «sin permiso».
            raise ReautenticacionRequerida(
                "Reauthenticate before performing this sensitive operation."
            )

        if ctx.get("mfa_required"):
            verified_at = _parse_timestamp(ctx.get("mfa_verified_at"))
            if (
                verified_at is None
                or (now - verified_at).total_seconds() > settings.MFA_STEP_UP_MAX_AGE_SECONDS
            ):
                # Mismo arreglo: entrar de nuevo vuelve a pedir el código.
                raise ReautenticacionRequerida(
                    "Verify MFA again before performing this sensitive operation."
                )
        return ctx

    _dependency.__name__ = "require_recent_session"
    return _dependency


async def administrador_en_persona(admin: Principal = Depends(require_admin)) -> Principal:
    """Lo que sobrevive a revocar una clave, o no se deshace, pide haber entrado hace poco."""
    if admin.get("auth_method") != "session":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta acción solo se hace con la sesión de una persona, no con una clave.",
        )
    return await require_recent_session()(admin)
