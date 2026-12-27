"""Autenticación y autorización por API-Key para la API REST.

La clave se pasa en la cabecera ``X-API-Key``.  Se almacena en la tabla
``api_keys`` como hash HMAC-SHA256 (con server secret) o SHA-256 plain.

Uso básico::

    from api.auth import require_api_key, require_scope

    @router.get("/endpoint")
    async def my_endpoint(ctx: AuthContext = Depends(require_api_key)):
        ...

    @router.post("/admin")
    async def admin_ep(ctx: AuthContext = Depends(require_scope("admin:write"))):
        ...
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from fastapi import BackgroundTasks, Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from api.concurrency import run_db
from api.scopes import (
    abierta_a_clave_de_organizacion,
    has_scope,
    required_scope_for_request,
    solo_con_sesion,
)
from db.database import now_utc_iso
from db.repositories.api_keys import ApiKeyRepository
from db.users import get_user_by_id
from observability.logging import get_logger
from services import auth as auth_service
from services.access_grants import titular_con_acceso
from shared.tenant_context import limitar_a_organizacion

log = get_logger(__name__)

_API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
_api_key_repo = ApiKeyRepository()
_DEFAULT_LOOKUP_ACTIVE_KEY = auth_service.lookup_active_key
_DEFAULT_GET_STORED_HASH = auth_service.get_stored_hash
_DEFAULT_GET_USER_BY_ID = get_user_by_id


@dataclass(frozen=True)
class AuthContext:
    """Contexto de autenticación de una request autenticada.

    Attributes:
        key_hash: Hash de la API key (para auditoría — nunca el token en bruto).
        key_id: ID en la tabla api_keys.
        scopes: Conjunto de scopes autorizados (``{'*'}`` = todos).
        organization_id: Organización dueña de la clave; ``None`` si es personal.
    """

    key_hash: str
    key_id: int
    scopes: frozenset[str]
    user_id: int | None = None
    organization_id: int | None = None
    # Fila del propietario tal como la leyó la validación (``None`` sin dueño).
    owner: Mapping[str, object] | None = field(default=None, compare=False, hash=False, repr=False)

    def has_scope(self, scope: str) -> bool:
        """True si el contexto tiene el scope o es wildcard."""
        return has_scope(self.scopes, scope)


# ── Hashing ──────────────────────────────────────────────────────────────────


def hash_api_key(raw: str) -> str:
    """HMAC-SHA256 (con server secret si configurado) o SHA-256 plain."""
    from config import settings

    secret = settings.API_HMAC_SECRET.get_secret_value()
    if secret:
        return hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return hashlib.sha256(raw.encode()).hexdigest()


# Alias privado legacy
_hash_key = hash_api_key


# ── Dependencias ─────────────────────────────────────────────────────────────

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="API key ausente o inválida.",
    headers={"WWW-Authenticate": "ApiKey"},
)

_FORBIDDEN = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Acceso denegado. Scope insuficiente.",
)


async def _current_request(request: Request) -> Request:
    """Expose the request through a dependency without breaking direct unit calls."""
    return request


async def validate_api_key_credential(
    api_key_raw: str,
    *,
    method: str | None = None,
    path: str | None = None,
    background_tasks: BackgroundTasks | None = None,
) -> AuthContext:
    """Núcleo compartido de validación de API keys.

    Único camino de validación para ``require_api_key`` y para la rama de API
    key de ``api/routes/dual_auth.py::require_any_auth`` (hasta 2026-08 esa
    rama reimplementaba la validación sin la re-comparación en tiempo
    constante, sin la comparación dummy anti-timing y sin el 503 ante error de
    BD — dos validadores con garantías distintas para la misma credencial).

    - Comparación de hash en tiempo constante (``hmac.compare_digest``).
    - Rechaza keys sin usuario propietario en prod/staging.
    - Con ``method``/``path``: aplica el scope requerido por la ruta.
    - Con ``background_tasks``: actualiza ``last_used`` sin penalizar latencia,
      como mucho una vez por minuto y clave en cada proceso.

    Las lecturas de BD corren en el threadpool (``run_db``): hasta 2026-10 se
    hacían aquí mismo, en el event loop, y cada petición con API key —feeds,
    calendario, ``/metrics``— dejaba esperando a todas las demás.

    Raises:
        HTTPException 401/403/503 según credencial, scope o error de BD.
    """
    ctx = await run_db(_validar_credencial, api_key_raw, method, path)
    # Aquí y no dentro de `_validar_credencial`: corre en un hilo con una copia
    # del contexto, y lo que fijara allí moriría con ella.
    limitar_a_organizacion(ctx.organization_id)
    if background_tasks is not None and _toca_apuntar_last_used(ctx.key_hash):
        background_tasks.add_task(_update_last_used, ctx.key_id)
    return ctx


# Último ``last_used`` escrito por este proceso, por clave (reloj monotónico).
# Escribirlo en cada petición era un UPDATE con COMMIT por llamada de un feed o
# de Prometheus; con un minuto de resolución la columna sigue diciendo lo que se
# lee de ella —qué clave se usa y cuál lleva meses quieta—. Va por el hash y no
# por el id: el id es un número de fila que se repite entre bases (los tests
# corren cada uno en su schema), el hash identifica la credencial.
_LAST_USED_INTERVALO_S = 60.0
_last_used_escrito: dict[str, float] = {}


def _toca_apuntar_last_used(key_hash: str) -> bool:
    ahora = time.monotonic()
    previo = _last_used_escrito.get(key_hash)
    if previo is not None and ahora - previo < _LAST_USED_INTERVALO_S:
        return False
    _last_used_escrito[key_hash] = ahora
    return True


def _usar_lookup_integrado() -> bool:
    """True en ejecución normal; False si un test parcheó los colaboradores individuales."""
    return (
        auth_service.lookup_active_key is _DEFAULT_LOOKUP_ACTIVE_KEY
        and auth_service.get_stored_hash is _DEFAULT_GET_STORED_HASH
        and get_user_by_id is _DEFAULT_GET_USER_BY_ID
    )


def _validar_credencial(api_key_raw: str, method: str | None, path: str | None) -> AuthContext:
    """Parte síncrona de :func:`validate_api_key_credential` (lee la BD).

    En producción consolida las tres lecturas (``api_keys`` por hash, hash
    almacenado y titular activo en ``users``) en una única consulta
    (``ApiKeyRepository.lookup_for_auth``) manteniendo intactas todas las
    comprobaciones de revocación, comparación en tiempo constante, caducidad y
    titular activo. Si un test sustituye cualquiera de los colaboradores
    clásicos, usa el camino por pasos para no romper su aislamiento.
    """
    from config import settings

    key_hash = hash_api_key(api_key_raw)

    owner_ya_resuelto = False
    concedido = False
    owner: Mapping[str, object] | None = None

    if _usar_lookup_integrado():
        try:
            fila = _api_key_repo.lookup_for_auth(key_hash)
        except Exception as exc:
            # 503 y no 401: una caída de la base no es una clave inválida, y un 401
            # manda al integrador a rotar una clave que está bien.
            log.warning("api_key_db_error", error=str(exc))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Servicio temporalmente no disponible.",
            ) from exc

        if fila is None:
            # Comparación dummy para mantener tiempo constante ante timing attacks
            hmac.compare_digest(key_hash, "0" * len(key_hash))
            raise _UNAUTHORIZED

        key_id = fila["id"]
        user_id = fila["user_id"]
        expires_at = fila["expires_at"]
        scopes_str = fila["scopes"]
        organization_id = fila["organization_id"]
        stored_hash: str | None = fila["key_hash"]
        owner = fila["owner"]
        concedido = fila["concedido"]
        owner_ya_resuelto = True
    else:
        try:
            record = auth_service.lookup_active_key(key_hash)
        except Exception as exc:
            log.warning("api_key_db_error", error=str(exc))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Servicio temporalmente no disponible.",
            ) from exc

        if record is None:
            hmac.compare_digest(key_hash, "0" * len(key_hash))
            raise _UNAUTHORIZED

        key_id = record.key_id
        user_id = record.user_id
        expires_at = record.expires_at
        scopes_str = record.scopes
        organization_id = None  # este camino solo lo recorren los tests que lo parchean
        stored_hash = None

    if user_id is None and settings.ENV in ("prod", "staging"):
        log.warning("unbound_api_key_rejected", key_id=key_id)
        raise _UNAUTHORIZED

    if not owner_ya_resuelto:
        # Comparar en tiempo constante (defensa extra sobre el índice DB)
        try:
            stored_hash = auth_service.get_stored_hash(key_id)
        except Exception as exc:
            log.error("get_stored_hash_db_error_in_auth", key_id=key_id, error=str(exc))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Servicio temporalmente no disponible.",
            ) from exc

    if stored_hash is None:
        # Key not found by id — dummy compare to keep constant time
        hmac.compare_digest(key_hash, "0" * len(key_hash))
        raise _UNAUTHORIZED
    if not hmac.compare_digest(stored_hash, key_hash):
        raise _UNAUTHORIZED

    # Validar expiración
    if expires_at and now_utc_iso() > expires_at:
        log.info("api_key_expired", key_id=key_id)
        raise _UNAUTHORIZED

    # Dar de baja una cuenta tiene que cerrar también sus credenciales de
    # máquina. La fila viaja en el contexto para que `require_any_auth`,
    # `watchlist_feed` y `calendario_ics` no la vuelvan a leer.
    if not owner_ya_resuelto:
        owner = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and owner is None:
        log.warning("api_key_owner_inactive", key_id=key_id)
        raise _UNAUTHORIZED
    # Quien ya no podría iniciar sesión tampoco entra con su clave personal. La
    # de organización no es de nadie: sigue viva (ADR-030 §D). El camino por
    # pasos no trae la concesión: solo lo recorren los tests que lo parchean.
    if (
        owner_ya_resuelto
        and organization_id is None
        and owner is not None
        and not titular_con_acceso(owner, concedido=concedido)
    ):
        log.warning("api_key_owner_without_access", key_id=key_id)
        raise _UNAUTHORIZED

    scopes = frozenset(s.strip() for s in scopes_str.split(",") if s.strip())
    if method is not None and path is not None:
        required_scope = required_scope_for_request(method, path)
        if not has_scope(scopes, required_scope):
            log.warning(
                "api_key_scope_denied",
                key_id=key_id,
                required=required_scope,
                available=sorted(scopes),
            )
            raise _FORBIDDEN
        if solo_con_sesion(path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Esta ruta solo se abre con la sesión de una persona, no con una clave.",
            )
        if organization_id is not None and not abierta_a_clave_de_organizacion(path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Esta ruta es personal: no admite una clave de organización.",
            )
    return AuthContext(
        key_hash=key_hash,
        key_id=key_id,
        scopes=scopes,
        user_id=user_id,
        organization_id=organization_id,
        owner=owner,
    )


async def require_api_key(
    api_key_raw: str | None = Security(_API_KEY_HEADER),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    request: object = Depends(_current_request),
) -> AuthContext:
    """Dependencia FastAPI que valida la API Key (ver ``validate_api_key_credential``).

    Returns:
        :class:`AuthContext` con key_hash, key_id y scopes.

    Raises:
        HTTPException 401 si la key es inválida, inactiva o expirada.
    """
    if not api_key_raw:
        raise _UNAUTHORIZED

    method: str | None = None
    path: str | None = None
    if isinstance(request, Request):
        method = request.method
        path = request.url.path
    return await validate_api_key_credential(
        api_key_raw,
        method=method,
        path=path,
        background_tasks=background_tasks,
    )


def _update_last_used(key_id: int) -> None:
    """Actualiza last_used de forma best-effort (llamado en background)."""
    auth_service.update_last_used(key_id)


class _DependenciaScope(Protocol):
    def __call__(self, ctx: AuthContext = ...) -> Coroutine[object, object, AuthContext]: ...


def require_scope(scope: str) -> _DependenciaScope:
    """Factory de dependencias que require un scope específico.

    Uso::

        @router.delete("/webhooks/{id}")
        async def delete_webhook(ctx: AuthContext = Depends(require_scope("webhooks:write"))):
            ...
    """

    async def _dependency(ctx: AuthContext = Depends(require_api_key)) -> AuthContext:
        if not ctx.has_scope(scope):
            log.warning(
                "scope_denied",
                required=scope,
                available=list(ctx.scopes),
                key_id=ctx.key_id,
            )
            raise _FORBIDDEN
        return ctx

    _dependency.__name__ = f"require_scope_{scope.replace(':', '_')}"
    return _dependency


# ── Helpers de administración (no expuestos vía HTTP) ─────────────────────────


def create_api_key(
    name: str,
    *,
    user_id: int,
    scopes: str | None = None,
    expires_days: int | None = None,
    tier: str | None = None,
    organization_id: int | None = None,
) -> str:
    """Genera una nueva API Key segura, la persiste y devuelve el token en bruto.

    El token devuelto no es recuperable — el llamante debe guardarlo.

    **Toda clave nace con dueño y con caducidad**, en cualquier entorno. Hasta
    2026-10 ``user_id`` era opcional fuera de prod/staging, y en producción
    había 89 claves activas sin usuario ni ``expires_at``: no se revocan al
    desactivar a nadie y no caducan nunca. Desde el 2026-07-27 la validación
    ya rechazaba en producción las que no tienen dueño, así que una clave sin
    él solo servía en desarrollo y en los tests.

    Args:
        name: Nombre descriptivo de la key (p.ej. nombre del integrador).
        user_id: Dueño (``users.id``). Obligatorio: es quien la ve en Ajustes,
            por quien se revoca al darle de baja y a quien sigue la auditoría.
        scopes: Scopes autorizados, separados por coma. Si se omite usa el
            mínimo ``API_KEY_DEFAULT_SCOPES`` configurado.
        expires_days: Si se omite, ``API_KEY_DEFAULT_TTL_DAYS`` (90). Nunca
            más de ``API_KEY_MAX_TTL_DAYS`` (365): no hay claves perpetuas.
        tier: Límite de peticiones (``api_key_tiers``). Si se omite, el de la
            tabla. La rotación pasa el de la clave que sustituye.
        organization_id: Hace la clave de esa organización; ``user_id`` es
            entonces su responsable (ADR-030 §D), no su dueño.

    Raises:
        ValueError: sin dueño, o con una caducidad fuera del rango permitido.
    """
    from config import settings

    if not user_id or user_id < 1:
        raise ValueError("Una clave de API necesita dueño (user_id).")
    effective_scopes = scopes if scopes is not None else settings.API_KEY_DEFAULT_SCOPES
    effective_ttl_days = (
        expires_days if expires_days is not None else settings.API_KEY_DEFAULT_TTL_DAYS
    )
    if effective_ttl_days < 1 or effective_ttl_days > settings.API_KEY_MAX_TTL_DAYS:
        raise ValueError("API key expiration is outside the configured allowed range")

    raw = secrets.token_urlsafe(32)
    key_hash = hash_api_key(raw)
    prefix = raw[:8]  # Primeros 8 chars — suficiente para identificar sin exponer
    from datetime import UTC, datetime, timedelta

    expires_at = (datetime.now(UTC) + timedelta(days=effective_ttl_days)).isoformat()

    auth_service.insert_api_key(
        key_hash=key_hash,
        name=name,
        scopes=effective_scopes,
        prefix=prefix,
        user_id=user_id,
        expires_at=expires_at,
        tier=tier,
        organization_id=organization_id,
    )
    log.info("api_key_created", name=name, user_id=user_id, prefix=prefix)
    return raw


def revoke_api_key(key_hash: str) -> bool:
    """Desactiva una API Key por su hash. Devuelve True si se encontró."""
    return auth_service.deactivate_key(key_hash)
