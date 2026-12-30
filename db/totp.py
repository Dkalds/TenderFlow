"""CRUD para 2FA TOTP — generación de secrets, verificación y recovery codes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from typing import Any

from argon2 import PasswordHasher

from db.database import connect, now_utc_iso
from observability.logging import get_logger
from shared.crypto import (
    TOTPDecryptionError,
    decrypt_totp_secret,
    encrypt_totp_secret,
    is_encrypted,
)

_ph = PasswordHasher()


# ---------------------------------------------------------------------------
# TOTP secret management
# ---------------------------------------------------------------------------


def generate_totp_secret() -> str:
    """Genera un secret TOTP base32 compatible con Google Authenticator."""
    try:
        import pyotp  # type: ignore[import-not-found]  # opcional y fuera de requirements: sin él rige el fallback de abajo

        return str(pyotp.random_base32())
    except ImportError:
        # Fallback: generate 20 random bytes encoded as base32
        raw = os.urandom(20)
        return base64.b32encode(raw).decode().rstrip("=")


def get_totp_uri(secret: str, email: str, issuer: str = "Outvey") -> str:
    """Genera el URI otpauth:// para codificar como QR.

    El emisor es lo que la app del móvil enseña junto al código. Antes fue
    «Licitaciones-SAP» y después «TenderFlow» (ADR-050). Cambiarlo no afecta a
    las altas ya hechas: conservan en la app el nombre con el que se dieron de
    alta y siguen valiendo, porque el código sale solo del secreto.
    """
    try:
        import pyotp

        totp = pyotp.TOTP(secret)
        return str(totp.provisioning_uri(name=email, issuer_name=issuer))
    except ImportError:
        from urllib.parse import quote

        return (
            f"otpauth://totp/{quote(issuer)}:{quote(email)}"
            f"?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
        )


def _matching_counter(secret: str, code: str) -> int | None:
    """Período (RFC 6238, 30 s) del código, o ``None`` si no casa en ±1 período.

    Sin ``pyotp`` aunque esté instalado: su ``verify`` dice si casa, no cuál.
    """
    # isascii: «١٢٣٤٥٦» también es isdecimal y haría lanzar a compare_digest.
    if not secret or len(code) != 6 or not (code.isascii() and code.isdecimal()):
        return None
    try:
        key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8), casefold=True)
    except Exception:
        # Un secreto TOTP corrupto en BD se presenta como "código
        # incorrecto": el usuario reintenta para siempre sin que nadie vea
        # que su segundo factor está roto, no mal escrito.
        get_logger(__name__).warning("totp_secret_undecodable", exc_info=True)
        return None
    counter = int(time.time() // 30)
    for candidate in (counter + 1, counter, counter - 1):
        digest = hmac.new(key, candidate.to_bytes(8, "big"), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        value = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFF_FFFF
        if hmac.compare_digest(f"{value % 1_000_000:06d}", code):
            return candidate
    return None


def use_totp_code(user_id: int, secret: str, code: str) -> bool:
    """Verifica y **gasta** un código TOTP: el mismo no vale dos veces (RFC 6238 §5.2).

    Tolera ±1 período. El consumo es un único ``UPDATE`` condicionado, como en
    :func:`use_recovery_code`: de dos peticiones simultáneas con el mismo
    código, solo una actualiza la fila.
    """
    counter = _matching_counter(secret, code)
    if counter is None:
        return False
    with connect() as c:
        consumed: int = c.execute(
            "UPDATE totp_secrets SET last_counter = %s "
            "WHERE user_id = %s AND (last_counter IS NULL OR last_counter < %s)",
            (counter, user_id, counter),
        ).rowcount
    return consumed == 1


# ---------------------------------------------------------------------------
# DB operations — totp_secrets table
# ---------------------------------------------------------------------------


def save_totp_secret(user_id: int, secret: str, *, confirmed: bool = False) -> None:
    """Guarda o actualiza el TOTP secret del usuario (cifrado at-rest).

    Un secreto nuevo empieza sin códigos gastados (``last_counter`` a ``NULL``).
    """
    encrypted = encrypt_totp_secret(secret)
    with connect() as c:
        c.execute(
            "INSERT INTO totp_secrets (user_id, secret, confirmed, created_at) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret, "
            "confirmed=excluded.confirmed, last_counter=NULL",
            (user_id, encrypted, 1 if confirmed else 0, now_utc_iso()),
        )


def confirm_totp(user_id: int) -> None:
    """Marca el TOTP como confirmado (tras primer uso exitoso)."""
    with connect() as c:
        c.execute("UPDATE totp_secrets SET confirmed = 1 WHERE user_id = %s", (user_id,))


def get_totp_secret(user_id: int) -> dict[str, Any] | None:
    """Devuelve {secret, confirmed} o None si no tiene TOTP configurado.

    El secreto se descifra transparentemente. Si el valor almacenado no está
    cifrado (legacy), se devuelve tal cual para compatibilidad hacia atrás.
    """
    with connect() as c:
        row = c.execute(
            "SELECT secret, confirmed FROM totp_secrets WHERE user_id = %s", (user_id,)
        ).fetchone()
    if row is None:
        return None

    raw_secret: str = row[0]
    if is_encrypted(raw_secret):
        try:
            plaintext = decrypt_totp_secret(raw_secret)
        except TOTPDecryptionError:
            # Log pero no crashear — devolver None para forzar re-setup
            from observability.logging import get_logger

            get_logger(__name__).error("totp_decryption_failed", user_id=user_id)
            return None
    else:
        # Legacy: secreto sin cifrar — compatibilidad hacia atrás
        plaintext = raw_secret

    return {"secret": plaintext, "confirmed": bool(row[1])}


def delete_totp(user_id: int) -> None:
    """Elimina el TOTP del usuario (reset)."""
    with connect() as c:
        c.execute("DELETE FROM totp_secrets WHERE user_id = %s", (user_id,))
        c.execute("DELETE FROM totp_recovery_codes WHERE user_id = %s", (user_id,))


def is_totp_required(user_id: int) -> bool:
    """True si el usuario tiene TOTP confirmado (requiere verificación en login)."""
    rec = get_totp_secret(user_id)
    return rec is not None and rec["confirmed"]


def has_confirmed_totp(user_id: int) -> bool:
    """True si el usuario tiene un TOTP confirmado, **sin descifrar** el secreto.

    Para quien solo necesita saber si hay segundo factor y no tiene
    ``TOTP_ENCRYPTION_KEY`` (el servidor MCP). ``is_totp_required`` descifra, y
    con un secreto que no puede descifrar devuelve ``False``: aquí eso sería
    dejar pasar a quien sí lo tiene activado.
    """
    with connect() as c:
        row = c.execute(
            "SELECT confirmed FROM totp_secrets WHERE user_id = %s", (user_id,)
        ).fetchone()
    return bool(row and row[0])


# ---------------------------------------------------------------------------
# Recovery codes
# ---------------------------------------------------------------------------

_N_RECOVERY = 10


def generate_recovery_codes(user_id: int) -> list[str]:
    """Genera N recovery codes, los hashea con argon2 y guarda en DB.

    Devuelve los códigos en texto plano (mostrar UNA sola vez al usuario).
    """
    codes_plain = [secrets.token_hex(8) for _ in range(_N_RECOVERY)]
    with connect() as c:
        c.execute("DELETE FROM totp_recovery_codes WHERE user_id = %s", (user_id,))
        for code in codes_plain:
            hashed = _ph.hash(code)
            c.execute(
                "INSERT INTO totp_recovery_codes (user_id, code_hash, used, created_at) "
                "VALUES (%s, %s, 0, %s)",
                (user_id, hashed, now_utc_iso()),
            )
    return codes_plain


def use_recovery_code(user_id: int, code: str) -> bool:
    """Verifica y consume un recovery code. Devuelve True si válido."""
    with connect() as c:
        rows = c.execute(
            "SELECT id, code_hash FROM totp_recovery_codes WHERE user_id = %s AND used = 0",
            (user_id,),
        ).fetchall()
        for row_id, code_hash in rows:
            try:
                if _ph.verify(code_hash, code):
                    # Consumo atómico: el ``AND used = 0`` + ``rowcount`` cierra la
                    # carrera de dos requests concurrentes con el mismo código. Ambas
                    # pasan el SELECT y verifican argon2, pero el lock de fila de
                    # Postgres serializa los UPDATE: solo el primero marca la fila
                    # (rowcount == 1); el segundo re-evalúa el WHERE sobre la fila ya
                    # commiteada (used = 1) y matchea 0 filas → no es un consumo válido.
                    consumed: int = c.execute(
                        "UPDATE totp_recovery_codes SET used = 1, used_at = %s "
                        "WHERE id = %s AND used = 0",
                        (now_utc_iso(), row_id),
                    ).rowcount
                    return consumed == 1
            except Exception:
                # Un hash corrupto o un fallo de argon2 no debe cortar la
                # comprobación de los demás códigos, pero sí dejar rastro: sin
                # él, un recovery code legítimo rechazado es indistinguible de
                # uno inválido.
                get_logger(__name__).warning(
                    "recovery_code_verify_failed", user_id=user_id, exc_info=True
                )
                continue
    return False
