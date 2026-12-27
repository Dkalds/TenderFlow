"""Ruta ``POST /api/v1/webhooks/email/{proveedor}`` — rebotes y quejas del correo.

La llama el proveedor (Resend o Postmark), no una persona: no lleva sesión ni
CSRF y lo que la autentica es la firma del cuerpo (``services/correo_webhook.py``).
Sin ``EMAIL_WEBHOOK_SECRET``, o con el de otro proveedor, contesta 404 sin
interpretar el cuerpo: es lo que hay en producción mientras el correo salga por SMTP.

Códigos pensados para quien reintenta: 2xx cierra la entrega (también la
repetida y el evento que no interesa), y un fallo de la base sale como 5xx para
que el proveedor vuelva a mandarla. El tope de cuerpo y el rate limit son los de
toda la API.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request, status

from api.concurrency import run_db
from config.settings import settings
from db.email_supresion import registrar_incidencia
from observability.logging import get_logger
from services.correo_webhook import ProveedorWebhook, autenticado, configurado, leer_evento
from shared.dto import StatusOk

log = get_logger(__name__)

router = APIRouter(prefix="/webhooks/email", tags=["webhooks"])


@router.post("/{proveedor}", summary="Recibe un rebote o una queja del proveedor de correo")
async def recibir_evento_de_correo(proveedor: ProveedorWebhook, request: Request) -> StatusOk:
    cuerpo = await request.body()

    def _work() -> StatusOk:
        secreto = settings.EMAIL_WEBHOOK_SECRET.get_secret_value().strip()
        if not configurado(proveedor, secreto):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Webhook no configurado.")
        if not autenticado(proveedor, secreto, request.headers, cuerpo, time.time()):
            log.warning("correo_webhook_no_autenticado", proveedor=proveedor)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Firma no válida.")
        try:
            evento = leer_evento(proveedor, request.headers, cuerpo)
        except ValueError as exc:
            # `json.JSONDecodeError` y `UnicodeDecodeError` también lo son. Sin el
            # cuerpo en el log: lleva la dirección de una persona.
            log.warning("correo_webhook_ilegible", proveedor=proveedor, error=type(exc).__name__)
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="Evento no reconocible."
            ) from exc
        if evento.tipo is not None:
            nuevo = registrar_incidencia(
                proveedor=proveedor,
                tipo=evento.tipo,
                emails=evento.emails,
                evento_id=evento.evento_id,
                conservar_motivo=evento.omitido,
            )
            log.info("correo_webhook_procesado", proveedor=proveedor, tipo=evento.tipo, nuevo=nuevo)
        return StatusOk(status="ok")

    return await run_db(_work)
