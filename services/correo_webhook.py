"""Webhooks de rebote y queja del proveedor de correo: autenticar y leer.

Funciones puras: ni base ni red. La ruta (``api/routes/webhooks_correo.py``)
les pasa el cuerpo **crudo** y escribe el resultado con
``db.email_supresion.registrar_incidencia``.

- **Resend** firma con Svix: HMAC-SHA256 en base64 sobre
  ``{svix-id}.{svix-timestamp}.{cuerpo}``, con la clave en base64 que va tras
  ``whsec_``. ``svix-signature`` trae varias firmas ``v1,<base64>`` separadas
  por espacios mientras dura una rotación.
  https://docs.svix.com/receiving/verifying-payloads/how-manual
- **Postmark** no firma: manda usuario y contraseña por HTTP básica.
  https://postmarkapp.com/developer/webhooks/bounce-webhook

``EMAIL_WEBHOOK_SECRET`` guarda ``whsec_…`` o ``usuario:contraseña`` según el
proveedor; la forma decide a cuál sirve, así que el otro queda cerrado.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Literal

from db.email_supresion import TipoIncidencia

ProveedorWebhook = Literal["resend", "postmark"]

#: Cuánto puede alejarse la fecha de la firma del reloj de aquí. Lo que usan las
#: bibliotecas de Svix: corta la repetición de una entrega capturada.
_TOLERANCIA_SEGUNDOS = 300

#: Rebotes que Resend marca como permanentes y que hablan del mensaje, no del
#: buzón: suprimir a la persona por ellos sería castigar a quien sí recibe.
_RESEND_POR_CONTENIDO = frozenset(
    {"MessageRejected", "ContentRejected", "AttachmentRejected", "MessageTooLarge"}
)


@dataclass(frozen=True)
class EventoCorreo:
    """Lo que interesa de un webhook. ``tipo`` ``None``: autenticado, pero no es
    ni un rebote ni una queja (entregado, abierto…) y se ignora."""

    evento_id: str
    tipo: TipoIncidencia | None
    emails: tuple[str, ...]
    #: El proveedor no lo intentó por una incidencia anterior y no dice cuál:
    #: suprime a quien no esté en la lista, pero no cambia el motivo que haya.
    omitido: bool = False


def configurado(proveedor: ProveedorWebhook, secreto: str) -> bool:
    """Si ``EMAIL_WEBHOOK_SECRET`` tiene la forma que usa ese proveedor."""
    if proveedor == "resend":
        return _clave_svix(secreto) is not None
    usuario, separador, clave = secreto.partition(":")
    return bool(separador and usuario and clave) and not secreto.startswith("whsec_")


def autenticado(
    proveedor: ProveedorWebhook,
    secreto: str,
    cabeceras: Mapping[str, str],
    cuerpo: bytes,
    ahora: float,
) -> bool:
    """¿Viene del proveedor? ``cabeceras`` con los nombres en minúsculas."""
    if proveedor == "postmark":
        esperado = "Basic " + base64.b64encode(secreto.encode("utf-8")).decode("ascii")
        return hmac.compare_digest(
            cabeceras.get("authorization", "").encode("utf-8"), esperado.encode("ascii")
        )

    clave = _clave_svix(secreto)
    marca = cabeceras.get("svix-timestamp", "")
    if clave is None or not marca.isascii() or not marca.isdigit():
        return False
    if abs(ahora - int(marca)) > _TOLERANCIA_SEGUNDOS:
        return False
    firmado = f"{cabeceras.get('svix-id', '')}.{marca}.".encode() + cuerpo
    esperada = base64.b64encode(hmac.new(clave, firmado, hashlib.sha256).digest())
    # Sin cortar en la primera que casa: el tiempo no dice cuál fue.
    validas = [
        hmac.compare_digest(firma.encode("utf-8"), esperada)
        for version, _, firma in (
            parte.partition(",") for parte in cabeceras.get("svix-signature", "").split()
        )
        if version == "v1"
    ]
    return any(validas)


def leer_evento(
    proveedor: ProveedorWebhook, cabeceras: Mapping[str, str], cuerpo: bytes
) -> EventoCorreo:
    """Interpreta un cuerpo ya autenticado. ``ValueError`` si no es el esperado."""
    datos = json.loads(cuerpo)
    if not isinstance(datos, dict):
        raise ValueError("el cuerpo no es un objeto JSON")
    if proveedor == "resend":
        return _evento_resend(cabeceras.get("svix-id", ""), datos)
    return _evento_postmark(datos)


def _clave_svix(secreto: str) -> bytes | None:
    if not secreto.startswith("whsec_"):
        return None
    try:
        return base64.b64decode(secreto.removeprefix("whsec_"), validate=True) or None
    except (binascii.Error, ValueError):
        return None


def _direcciones(valor: object) -> tuple[str, ...]:
    """Direcciones de un campo que puede ser texto o lista, sin el nombre."""
    crudas = valor if isinstance(valor, list) else [valor]
    parseadas = (parseaddr(c)[1] for c in crudas if isinstance(c, str))
    return tuple(d for d in parseadas if "@" in d)


def _evento_resend(evento_id: str, datos: dict[str, object]) -> EventoCorreo:
    cuerpo = datos.get("data")
    data: dict[str, object] = cuerpo if isinstance(cuerpo, dict) else {}
    tipo: TipoIncidencia | None = None
    match datos.get("type"):
        case "email.complained":
            tipo = "queja"
        case "email.suppressed":
            # Resend ya no lo intenta: para aquí es un buzón al que no se llega.
            # También omite tras una queja, y el evento no lo distingue.
            # https://resend.com/docs/webhooks/emails/suppressed
            tipo = "rebote"
        case "email.bounced":
            rebote = data.get("bounce")
            detalle: dict[str, object] = rebote if isinstance(rebote, dict) else {}
            permanente = (
                detalle.get("type") == "Permanent"
                and detalle.get("subType") not in _RESEND_POR_CONTENIDO
            )
            tipo = "rebote" if permanente else "rebote_blando"
    omitido = datos.get("type") == "email.suppressed"
    return _comprobado(EventoCorreo(evento_id, tipo, _direcciones(data.get("to")), omitido))


def _evento_postmark(datos: dict[str, object]) -> EventoCorreo:
    registro = datos.get("RecordType")
    tipo: TipoIncidencia | None = None
    if registro == "SpamComplaint" or (
        registro == "Bounce" and datos.get("Type") == "SpamComplaint"
    ):
        tipo = "queja"
    elif registro == "Bounce" and datos.get("Type") in ("HardBounce", "BadEmailAddress"):
        tipo = "rebote"
    elif registro == "Bounce" and datos.get("Type") in ("Transient", "SoftBounce", "DnsError"):
        tipo = "rebote_blando"
    identificador = datos.get("ID")
    return _comprobado(
        EventoCorreo(
            evento_id=f"{registro}:{identificador}" if identificador else "",
            tipo=tipo,
            emails=_direcciones(datos.get("Email")),
        )
    )


def _comprobado(evento: EventoCorreo) -> EventoCorreo:
    """Sin id no hay idempotencia y sin dirección no hay a quién suprimir."""
    if evento.tipo is not None and not (evento.evento_id and evento.emails):
        raise ValueError("evento sin identificador o sin dirección")
    return evento
