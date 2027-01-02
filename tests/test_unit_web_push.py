"""El cifrado de los avisos push contra los vectores publicados en las RFC."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from shared import web_push
from shared.web_push import b64url, de_b64url

# RFC 8291, apéndice A: claves de ejemplo publicadas en la norma.
_AS_PRIVADA = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"  # pragma: allowlist secret
_AS_PUBLICA = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"  # pragma: allowlist secret
_UA_PUBLICA = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"  # pragma: allowlist secret
_UA_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"  # pragma: allowlist secret # gitleaks:allow
_SALT = "DGv6ra1nlYgDCS1FRnbzlw"
_CABECERA = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"  # pragma: allowlist secret
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"  # pragma: allowlist secret
)
_CIFRADO = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"  # pragma: allowlist secret


def test_cifra_como_el_ejemplo_de_la_rfc_8291() -> None:
    cuerpo = web_push.cifrar(
        b"When I grow up, I want to be a watermelon",
        p256dh=_UA_PUBLICA,
        auth=_UA_AUTH,
        efimera=web_push.leer_privada(_AS_PRIVADA),
        salt=de_b64url(_SALT, 16),
    )

    assert cuerpo == de_b64url(_CABECERA, 86) + de_b64url(_CIFRADO, 58)


def test_la_publica_sale_de_la_privada() -> None:
    assert web_push.publica_de(web_push.leer_privada(_AS_PRIVADA)) == _AS_PUBLICA


def _firma_valida(cabecera: str) -> dict[str, object]:
    """Comprueba la firma de una cabecera ``vapid`` y devuelve lo que afirma su token."""
    token, clave = (parte.partition("=")[2] for parte in cabecera[6:].split(", "))
    firmado, _, firma = token.rpartition(".")
    r_s = de_b64url(firma, 64)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), de_b64url(clave, 65)).verify(
        encode_dss_signature(int.from_bytes(r_s[:32]), int.from_bytes(r_s[32:])),
        firmado.encode(),
        ec.ECDSA(hashes.SHA256()),
    )
    datos = firmado.partition(".")[2]
    return dict(json.loads(de_b64url(datos, len(datos) * 3 // 4)))


def test_la_comprobacion_de_la_firma_acepta_el_ejemplo_de_la_rfc_8292() -> None:
    """Si la comprobación no aceptara el de la norma, no diría nada del nuestro."""
    ejemplo = (
        "vapid t=eyJ0eXAiOiJKV1QiLCJhbGciOiJFUzI1NiJ9."  # pragma: allowlist secret # gitleaks:allow
        "eyJhdWQiOiJodHRwczovL3B1c2guZXhhbXBsZS5uZXQiLCJleHAiOjE0NTM1MjM3NjgsInN1YiI6Im1haWx0"  # pragma: allowlist secret
        "bzpwdXNoQGV4YW1wbGUuY29tIn0."
        "i3CYb7t4xfxCDquptFOepC9GAu_HLGkMlMuCGSK2rpiUfnK9ojFwDXb1JrErtmysazNjjvW2L9OkSSHzvoD1"  # pragma: allowlist secret
        "oA, "
        "k=BA1Hxzyi1RUM1b5wjxsn7nGxAszw2u61m164i3MrAIxHF6YK5h4SDYic-dRuU_RCPCfA5aq9ojSwk5Y2Em"  # pragma: allowlist secret
        "ClBPs"
    )

    assert _firma_valida(ejemplo)["aud"] == "https://push.example.net"


def test_la_autorizacion_es_para_el_servicio_push_y_caduca_antes_de_un_dia() -> None:
    ahora = datetime(2027, 1, 2, tzinfo=UTC)

    datos = _firma_valida(
        web_push.autorizacion(
            "https://fcm.googleapis.com/fcm/send/abc",
            web_push.leer_privada(_AS_PRIVADA),
            contacto="https://ejemplo.es",
            ahora=ahora,
        )
    )

    assert datos["aud"] == "https://fcm.googleapis.com"
    assert datos["sub"] == "https://ejemplo.es"
    assert 0 < int(str(datos["exp"])) - ahora.timestamp() <= 24 * 3600


@pytest.mark.parametrize(
    ("p256dh", "auth"),
    [
        ("no es base64", _UA_AUTH),
        (b64url(b"\x04" + b"\x01" * 64), _UA_AUTH),  # Un punto que no está en la curva.
        (_UA_PUBLICA, b64url(b"corto")),
    ],
)
def test_rechaza_claves_de_navegador_que_no_lo_son(p256dh: str, auth: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        web_push.validar_claves(p256dh, auth)
