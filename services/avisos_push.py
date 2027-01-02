"""Avisos en el móvil y el escritorio (Web Push) de lo que entra en la campana.

Qué sale lo decide el despachador al escribir la campana (``shared.events``, campo
``push``); aquí solo se manda. Lo ejecuta la cola en la API, la única que tiene
``VAPID_PRIVATE_KEY``: sin ella no se ofrece ni se envía nada.
"""

from __future__ import annotations

import json
from typing import Final
from urllib.parse import quote, urlsplit

import requests

from config import settings
from db.notifications import PushPendiente, devolver_push, personas_con_push, reclamar_push
from db.repositories import push_subscriptions
from db.repositories.push_subscriptions import Dispositivo
from observability.logging import get_logger
from services.app_urls import frontend_base_url
from shared import web_push
from shared.outbound_http import pinned_https_request
from shared.ssrf import ResolucionRechazada, validate_outbound_url

log = get_logger(__name__)

_TIMEOUT_S = 10.0

#: Lo que el servicio push guarda un aviso para un móvil apagado. Después ya no es noticia.
_TTL_S = 12 * 3600

#: El navegador ya no existe o su dueño quitó el permiso.
CADUCADO: Final = frozenset({404, 410})


def clave_publica() -> str | None:
    """Lo que necesita el navegador para activarse, o ``None`` si no hay avisos push."""
    clave = settings.VAPID_PRIVATE_KEY.get_secret_value()
    return web_push.publica_de(web_push.leer_privada(clave)) if clave else None


def activar(user_id: int, session_hash: str, *, endpoint: str, p256dh: str, auth: str) -> None:
    """Guarda el navegador de esa sesión. ``ValueError`` si sus datos no valen.

    El ``endpoint`` lo manda el cliente y la API va a llamar ahí: solo los servicios push
    conocidos, por HTTPS y con una dirección pública.
    """
    web_push.validar_claves(p256dh, auth)
    validate_outbound_url(endpoint, allowed_hosts=web_push.HOSTS)
    push_subscriptions.guardar(user_id, session_hash, endpoint=endpoint, p256dh=p256dh, auth=auth)


def probar(user_id: int, session_hash: str) -> int | None:
    """Manda una de prueba a este dispositivo. Lo que contestó su servicio push."""
    dispositivo = push_subscriptions.de_sesion(user_id, session_hash)
    if dispositivo is None or clave_publica() is None:
        return None
    return _enviar(
        dispositivo,
        _mensaje("Los avisos funcionan en este dispositivo", "/mi-perfil?vista=avisos"),
    )


def enviar_pendientes() -> int:
    """Un aviso por persona con todo lo que tiene pendiente. Devuelve a cuántas llegó.

    Si su servicio push estaba caído en todos sus dispositivos, lo suyo vuelve a quedar
    pendiente y esto lanza, para que la cola lo repita.
    """
    if clave_publica() is None:
        return 0
    avisadas = repetir = 0
    # shortcut: los envíos van de uno en uno, en paralelo cuando una pasada tarde minutos.
    for user_id in personas_con_push():
        try:
            dispositivos = push_subscriptions.de_persona(user_id)
            avisos = reclamar_push(user_id) if dispositivos else []
            if not avisos:
                continue
            mensaje = _resumir(avisos)
            estados = [_enviar(dispositivo, mensaje) for dispositivo in dispositivos]
            if any(200 <= estado < 300 for estado in estados):
                avisadas += 1
            elif all(estado == 429 or estado >= 500 for estado in estados):
                devolver_push(user_id, [aviso["id"] for aviso in avisos])
                repetir += len(avisos)
        except Exception:
            # Lo de una persona no puede dejar sin aviso a las demás.
            log.warning("avisos_push_persona_fallida", user_id=user_id, exc_info=True)
    if repetir:
        raise RuntimeError(f"El servicio push rechazó {repetir} avisos")
    return avisadas


def _mensaje(titulo: str, ruta: str, cuerpo: str = "") -> bytes:
    return json.dumps({"titulo": titulo, "cuerpo": cuerpo, "ruta": ruta}).encode()


def _resumir(avisos: list[PushPendiente]) -> bytes:
    """Lo que se lee en la pantalla bloqueada: qué hay, nunca de qué expediente."""
    if len(avisos) == 1:
        return _mensaje(avisos[0]["push_titulo"], _ruta(avisos[0]))
    if all(aviso["type"] == "rule_match" for aviso in avisos):
        return _mensaje(
            f"{len(avisos)} licitaciones nuevas de tus alertas",
            _en_su_organizacion("/radar?alertas=1", avisos[0]),
        )
    titulos = dict.fromkeys(aviso["push_titulo"] for aviso in avisos)
    return _mensaje(f"{len(avisos)} avisos nuevos", "/resumen", " · ".join(titulos)[:200])


def _ruta(aviso: PushPendiente) -> str:
    """El mismo destino que al abrirlo en la campana (``web/src/hooks/use-avisos.ts``)."""
    if aviso["pursuit_id"] is not None:
        conversacion = "?tab=conversacion" if aviso["type"].startswith("pursuit_mencion") else ""
        return _en_su_organizacion(f"/oportunidades/{aviso['pursuit_id']}{conversacion}", aviso)
    if aviso["licitacion_id"]:
        return f"/detalle?lic={quote(aviso['licitacion_id'], safe='')}"
    return "/resumen"


def _en_su_organizacion(ruta: str, aviso: PushPendiente) -> str:
    """Lo del equipo se abre con ese equipo elegido: con otro, la ficha no existe."""
    if aviso["organization_id"] is None:
        return ruta
    return f"{ruta}{'&' if '?' in ruta else '?'}org={aviso['organization_id']}"


def _enviar(dispositivo: Dispositivo, mensaje: bytes) -> int:
    """Lo que contestó el servicio push; 0 si no contestó. Da de baja al que ya no está.

    Sin respuesta no se repite: pudo haber llegado, y el aviso sigue en la campana. Si ni
    siquiera se resolvió su nombre no salió nada, y cuenta como el servicio caído (503).
    """
    endpoint = dispositivo["endpoint"]
    contacto = frontend_base_url() or ""
    cabeceras = {
        "Authorization": web_push.autorizacion(
            endpoint,
            web_push.leer_privada(settings.VAPID_PRIVATE_KEY.get_secret_value()),
            contacto=contacto if contacto.startswith("https://") else None,
        ),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(_TTL_S),
    }
    # El endpoint es una credencial: al log, solo el servicio.
    datos = {"dispositivo": dispositivo["id"], "servicio": urlsplit(endpoint).hostname}
    try:
        respuesta = pinned_https_request(
            "POST",
            endpoint,
            headers=cabeceras,
            body=web_push.cifrar(mensaje, p256dh=dispositivo["p256dh"], auth=dispositivo["auth"]),
            timeout_seconds=_TIMEOUT_S,
            allowed_hosts=web_push.HOSTS,
        )
    except (requests.RequestException, ValueError) as exc:
        log.warning("avisos_push_sin_respuesta", error=type(exc).__name__, **datos)
        return 503 if isinstance(exc, ResolucionRechazada) else 0
    respuesta.close()
    estado = respuesta.status_code
    if 200 <= estado < 300:
        push_subscriptions.anotar_envio(dispositivo["id"])
    elif estado in CADUCADO:
        push_subscriptions.borrar(dispositivo["id"])
        log.info("avisos_push_dispositivo_caducado", **datos)
    else:
        # 401 y 403: la clave VAPID no es la que usó el navegador al activarse.
        log.warning("avisos_push_rechazado", estado=estado, **datos)
    return estado
