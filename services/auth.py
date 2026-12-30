"""Servicio de autenticación — acceso a la tabla ``api_keys``.

Encapsula las operaciones de lectura/escritura sobre las API keys para
mantener `api/auth.py` libre de acceso directo a la BD.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime

from config import settings
from db.repositories.api_keys import ApiKeyRepository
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
        fila = _repo.lookup_for_auth(key_hash)
    except Exception as exc:
        log.warning("mcp_metrics_api_key_db_error", error=str(exc))
        return False, 503

    if fila is None:
        hmac.compare_digest(key_hash, "0" * len(key_hash))
        return False, 401
    if not hmac.compare_digest(key_hash, fila["key_hash"]):
        return False, 401

    if fila["expires_at"] is not None:
        exp_dt = instante_utc(fila["expires_at"])
        if exp_dt is None or exp_dt <= datetime.now(UTC):
            return False, 401

    owner = fila["owner"]
    if owner is None and (fila["user_id"] is not None or settings.ENV in ("prod", "staging")):
        return False, 401

    scopes = frozenset(s.strip() for s in fila["scopes"].split(",") if s.strip())
    if "*" not in scopes and "metrics:read" not in scopes:
        return False, 403
    if owner is not None and not owner["is_admin"]:
        return False, 403

    return True, 200


def update_last_used(key_id: int) -> None:
    """Actualiza ``last_used`` best-effort (silencia errores transitorios)."""
    try:
        _repo.update_last_used(key_id)
    except Exception as exc:
        log.debug("api_key_last_used_update_failed", key_id=key_id, error=str(exc))


insert_api_key = _repo.insert
deactivate_key = _repo.revoke
