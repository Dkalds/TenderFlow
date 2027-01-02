"""Web Push: cifrado del mensaje (RFC 8291) e identificación del servidor (RFC 8292).

Con ``cryptography``, que ya está: ``pywebpush`` traería otras tres dependencias para
estas dos operaciones. ``tests/test_unit_web_push.py`` lo comprueba con los vectores de
las RFC.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

#: Los servicios push de Chrome y Edge en Android, Firefox, Safari y Edge en Windows.
#: shortcut: un navegador con otro servicio no puede activar los avisos, añadir su
#: dominio cuando alguien lo pida.
HOSTS = frozenset(
    {
        "fcm.googleapis.com",
        "*.push.services.mozilla.com",
        "*.push.apple.com",
        "*.notify.windows.com",
    }
)

_CURVA = ec.SECP256R1()
_TAMANO_REGISTRO = 4096


def b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode("ascii").rstrip("=")


def de_b64url(texto: str, largo: int) -> bytes:
    """Los ``largo`` bytes que lleva ``texto``; ``ValueError`` si no son esos."""
    try:
        datos = base64.b64decode(texto + "=" * (-len(texto) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("No es base64url") from exc
    if len(datos) != largo:
        raise ValueError(f"Se esperaban {largo} bytes")
    return datos


def leer_privada(clave: str) -> ec.EllipticCurvePrivateKey:
    """La clave VAPID de su base64url de 32 bytes."""
    return ec.derive_private_key(int.from_bytes(de_b64url(clave, 32)), _CURVA)


def _punto(publica: ec.EllipticCurvePublicKey) -> bytes:
    return publica.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def publica_de(privada: ec.EllipticCurvePrivateKey) -> str:
    """Lo que pide ``PushManager.subscribe`` en ``applicationServerKey``."""
    return b64url(_punto(privada.public_key()))


def _derivar(secreto: bytes, *, salt: bytes, info: bytes, largo: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=largo, salt=salt, info=info).derive(secreto)


def validar_claves(p256dh: str, auth: str) -> tuple[ec.EllipticCurvePublicKey, bytes]:
    """Las claves que da el navegador; ``ValueError`` si no sirven para cifrar."""
    punto = de_b64url(p256dh, 65)
    return ec.EllipticCurvePublicKey.from_encoded_point(_CURVA, punto), de_b64url(auth, 16)


def cifrar(
    mensaje: bytes,
    *,
    p256dh: str,
    auth: str,
    efimera: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """El cuerpo ``aes128gcm`` que solo ese navegador puede leer.

    ``efimera`` y ``salt`` son de un solo uso: solo los fija el test de la RFC.
    """
    destino, secreto = validar_claves(p256dh, auth)
    efimera = efimera or ec.generate_private_key(_CURVA)
    salt = salt or os.urandom(16)
    origen = _punto(efimera.public_key())
    comun = _derivar(
        efimera.exchange(ec.ECDH(), destino),
        salt=secreto,
        info=b"WebPush: info\0" + _punto(destino) + origen,
        largo=32,
    )
    clave = _derivar(comun, salt=salt, info=b"Content-Encoding: aes128gcm\0", largo=16)
    nonce = _derivar(comun, salt=salt, info=b"Content-Encoding: nonce\0", largo=12)
    cabecera = salt + _TAMANO_REGISTRO.to_bytes(4) + bytes([len(origen)]) + origen
    # El 0x02 dice que es el último registro.
    return cabecera + AESGCM(clave).encrypt(nonce, mensaje + b"\x02", None)


def autorizacion(
    endpoint: str,
    privada: ec.EllipticCurvePrivateKey,
    *,
    contacto: str | None,
    ahora: datetime | None = None,
) -> str:
    """La cabecera ``Authorization`` con la que el servicio push nos reconoce."""
    destino = urlsplit(endpoint)
    caduca = (ahora or datetime.now(UTC)) + timedelta(hours=12)
    datos: dict[str, object] = {
        "aud": f"{destino.scheme}://{destino.netloc}",
        "exp": int(caduca.timestamp()),
    }
    if contacto:
        datos["sub"] = contacto
    firmado = ".".join(
        b64url(json.dumps(parte, separators=(",", ":")).encode())
        for parte in ({"typ": "JWT", "alg": "ES256"}, datos)
    )
    r, s = decode_dss_signature(privada.sign(firmado.encode(), ec.ECDSA(hashes.SHA256())))
    firma = b64url(r.to_bytes(32) + s.to_bytes(32))
    return f"vapid t={firmado}.{firma}, k={publica_de(privada)}"
