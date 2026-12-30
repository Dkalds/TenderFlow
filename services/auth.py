"""Servicio de autenticación — acceso a la tabla ``api_keys``.

Encapsula las operaciones de lectura/escritura sobre las API keys para
mantener `api/auth.py` libre de acceso directo a la BD. Mantiene la
compatibilidad con esquemas legacy (columnas ``expires_at`` / ``scopes`` /
``user_id`` / ``prefix`` opcionales) inspeccionando las columnas de la tabla
(``get_table_columns``).
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from config import settings
from db.repositories.api_keys import ApiKeyRepository
from db.users import get_active_user_by_id
from observability.logging import get_logger
from shared.dates import instante_utc

log = get_logger(__name__)

_repo = ApiKeyRepository()


def hash_api_key(raw: str) -> str:
    """HMAC-SHA256 con ``API_HMAC_SECRET`` si está configurado, o SHA-256 plain."""
    secret = settings.API_HMAC_SECRET.get_secret_value()
    if secret:
        return hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return hashlib.sha256(raw.encode()).hexdigest()


def validar_api_key_metricas(raw_key: str) -> tuple[bool, int]:
    """Valida una API key para ``GET /metrics`` (``metrics:read`` + titular admin).

    Mismas garantías que ``api/routes/metrics.py`` (comparación en tiempo
    constante, caducidad, titular activo en prod/staging y admin) en ``services/``
    para que ``mcp_server/`` pueda proteger su ``/metrics`` sin importar ``api/``.
    Devuelve ``(autorizada, codigo_http)`` (200, 401, 403 o 503).
    """
    key_hash = hash_api_key(raw_key)
    try:
        record = lookup_active_key(key_hash)
    except Exception as exc:
        log.warning("mcp_metrics_api_key_db_error", error=str(exc))
        return False, 503

    if record is None:
        hmac.compare_digest(key_hash, "0" * len(key_hash))
        return False, 401

    try:
        stored_hash = get_stored_hash(record.key_id)
    except Exception as exc:
        log.warning("mcp_metrics_api_key_db_error", error=str(exc))
        return False, 503
    if not stored_hash or not hmac.compare_digest(key_hash, stored_hash):
        return False, 401

    if record.expires_at is not None:
        exp_dt = instante_utc(record.expires_at)
        if exp_dt is None or exp_dt <= datetime.now(UTC):
            return False, 401

    owner: Mapping[str, object] | None = None
    if record.user_id is None:
        if settings.ENV in ("prod", "staging"):
            return False, 401
    else:
        try:
            owner = get_active_user_by_id(record.user_id)
        except Exception as exc:
            log.warning("mcp_metrics_api_key_db_error", error=str(exc))
            return False, 503
        if owner is None:
            return False, 401

    scopes = frozenset(s.strip() for s in record.scopes.split(",") if s.strip())
    if "*" not in scopes and "metrics:read" not in scopes:
        return False, 403
    if record.user_id is not None and not (owner and owner.get("is_admin")):
        return False, 403

    return True, 200


@dataclass(frozen=True)
class ApiKeyRecord:
    """Datos públicos de una API key autenticada."""

    key_id: int
    user_id: int | None
    expires_at: str | None
    scopes: str


def lookup_active_key(key_hash: str) -> ApiKeyRecord | None:
    """Devuelve el registro activo cuya ``key_hash`` coincide, o ``None``."""
    row = _repo.get_by_hash(key_hash)
    if row is None:
        return None
    return ApiKeyRecord(
        key_id=int(row["id"]),
        user_id=row["user_id"],
        expires_at=row.get("expires_at"),
        scopes=str(row.get("scopes") or "*"),
    )


def get_stored_hash(key_id: int) -> str | None:
    """Devuelve el ``key_hash`` almacenado para validación en tiempo constante.

    Raises:
        Exception: Re-raises any DB error after logging so callers can
        distinguish "key not found" (``None``) from "DB unavailable".
    """
    try:
        return _repo.get_stored_hash(key_id)
    except Exception as exc:
        log.error("get_stored_hash_db_error", key_id=key_id, error=str(exc))
        raise


def update_last_used(key_id: int) -> None:
    """Actualiza ``last_used`` best-effort (silencia errores transitorios)."""
    try:
        _repo.update_last_used(key_id)
    except Exception as exc:
        log.debug("api_key_last_used_update_failed", key_id=key_id, error=str(exc))


def insert_api_key(
    *,
    key_hash: str,
    name: str,
    scopes: str,
    prefix: str,
    user_id: int,
    expires_at: str,
    tier: str | None = None,
    organization_id: int | None = None,
) -> None:
    """Inserta una nueva API key respetando las columnas presentes.

    Dueño y caducidad son obligatorios: ver ``ApiKeyRepository.insert``.
    """
    _repo.insert(
        key_hash=key_hash,
        name=name,
        scopes=scopes,
        prefix=prefix,
        user_id=user_id,
        expires_at=expires_at,
        tier=tier,
        organization_id=organization_id,
    )


def deactivate_key(key_hash: str) -> bool:
    """Desactiva una key por su hash. Devuelve ``True`` si afectó alguna fila."""
    return _repo.revoke(key_hash)
