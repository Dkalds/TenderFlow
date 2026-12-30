"""Autenticación y lectura de los webhooks de rebote y queja (sin BD ni red)."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from services.correo_webhook import autenticado, configurado, leer_evento

# El vector de la documentación de Svix (docs.svix.com, «Verifying manually»):
# clave, id, fecha, cuerpo y firma son los suyos. Si la fórmula se aparta de la
# del proveedor, este test cae; uno que firmara con nuestro propio código no.
_SECRETO = (
    "whsec_" + "MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
)  # pragma: allowlist secret # gitleaks:allow
_ID = "msg_p5jXN8AQM9LWM0D4loKWxJek"
_FECHA = "1614265330"
_CUERPO = b'{"test": 2432232314}'
_FIRMA = "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="

_POSTMARK = "gancho:" + "una-clave"


def _cabeceras(**cambios: str) -> dict[str, str]:
    base = {"svix-id": _ID, "svix-timestamp": _FECHA, "svix-signature": _FIRMA}
    base.update({k.replace("_", "-"): v for k, v in cambios.items()})
    return base


def test_acepta_la_firma_de_la_documentacion() -> None:
    assert autenticado("resend", _SECRETO, _cabeceras(), _CUERPO, float(_FECHA))


def test_acepta_la_firma_buena_entre_varias_durante_una_rotacion() -> None:
    cab = _cabeceras(svix_signature=f"v1,AAAA {_FIRMA} v2,otra")
    assert autenticado("resend", _SECRETO, cab, _CUERPO, float(_FECHA))


@pytest.mark.parametrize(
    ("cabeceras", "cuerpo", "ahora"),
    [
        pytest.param(_cabeceras(), _CUERPO + b" ", 0, id="cuerpo tocado"),
        pytest.param(_cabeceras(svix_id="msg_otro"), _CUERPO, 0, id="id cambiado"),
        pytest.param(_cabeceras(svix_timestamp="1614265331"), _CUERPO, 0, id="fecha cambiada"),
        pytest.param(_cabeceras(), _CUERPO, 301, id="repetida seis minutos después"),
        pytest.param(_cabeceras(), _CUERPO, -301, id="fecha del futuro"),
        pytest.param(_cabeceras(svix_timestamp="ayer"), _CUERPO, 0, id="fecha ilegible"),
        pytest.param(
            _cabeceras(svix_signature=_FIRMA.replace("v1,", "v1a,")), _CUERPO, 0, id="otra versión"
        ),
        pytest.param(_cabeceras(svix_signature="v1,ñ"), _CUERPO, 0, id="firma no ASCII"),
        pytest.param({}, _CUERPO, 0, id="sin cabeceras"),
    ],
)
def test_rechaza_lo_que_no_firmo_el_proveedor(
    cabeceras: dict[str, str], cuerpo: bytes, ahora: float
) -> None:
    assert not autenticado("resend", _SECRETO, cabeceras, cuerpo, float(_FECHA) + ahora)


def test_postmark_va_por_http_basica() -> None:
    buena = "Basic " + base64.b64encode(_POSTMARK.encode()).decode()
    assert autenticado("postmark", _POSTMARK, {"authorization": buena}, b"{}", 0)
    assert not autenticado("postmark", _POSTMARK, {"authorization": buena[:-2]}, b"{}", 0)
    assert not autenticado("postmark", _POSTMARK, {}, b"{}", 0)


@pytest.mark.parametrize(
    ("secreto", "proveedores"),
    [
        (_SECRETO, ["resend"]),
        (_POSTMARK, ["postmark"]),
        *((vacio, []) for vacio in ("", "whsec_", ":", "usuario:", "whsec_no-es-base64!")),
    ],
)
def test_el_secreto_de_un_proveedor_no_abre_el_otro(secreto: str, proveedores: list[str]) -> None:
    assert [p for p in ("resend", "postmark") if configurado(p, secreto)] == proveedores


def _resend(tipo: str, **data: Any) -> bytes:
    return json.dumps(
        {"type": tipo, "data": {"to": ["Ana <ana@cliente.example>"], **data}}
    ).encode()


@pytest.mark.parametrize(
    ("cuerpo", "tipo"),
    [
        (_resend("email.bounced", bounce={"type": "Permanent", "subType": "General"}), "rebote"),
        (
            _resend("email.bounced", bounce={"type": "Permanent", "subType": "MessageRejected"}),
            "rebote_blando",
        ),
        (_resend("email.bounced", bounce={"type": "Temporary"}), "rebote_blando"),
        (_resend("email.bounced"), "rebote_blando"),
        (_resend("email.suppressed"), "rebote"),
        (_resend("email.complained"), "queja"),
        (_resend("email.delivered"), None),
    ],
)
def test_lee_los_eventos_de_resend(cuerpo: bytes, tipo: str | None) -> None:
    evento = leer_evento("resend", {"svix-id": _ID}, cuerpo)
    assert (evento.tipo, evento.evento_id) == (tipo, _ID)
    assert evento.emails == ("ana@cliente.example",)


@pytest.mark.parametrize(
    ("registro", "tipo_postmark", "tipo"),
    [
        ("Bounce", "HardBounce", "rebote"),
        ("Bounce", "SoftBounce", "rebote_blando"),
        ("Bounce", "SpamComplaint", "queja"),
        ("SpamComplaint", None, "queja"),
        ("Bounce", "AutoResponder", None),
        ("Delivery", None, None),
    ],
)
def test_lee_los_eventos_de_postmark(
    registro: str, tipo_postmark: str | None, tipo: str | None
) -> None:
    cuerpo = json.dumps(
        {"RecordType": registro, "Type": tipo_postmark, "ID": 42, "Email": "ana@cliente.example"}
    ).encode()
    evento = leer_evento("postmark", {}, cuerpo)
    assert (evento.tipo, evento.evento_id) == (tipo, f"{registro}:42")


@pytest.mark.parametrize(
    "cuerpo",
    [
        b"",
        b"[]",
        b"\xff\xfe",
        b'{"type": "email.complained"}',
        b'{"type": "email.complained", "data": {"to": "sin-arroba"}}',
    ],
)
def test_un_cuerpo_que_no_se_entiende_es_value_error(cuerpo: bytes) -> None:
    with pytest.raises(ValueError):
        leer_evento("resend", {"svix-id": _ID}, cuerpo)
