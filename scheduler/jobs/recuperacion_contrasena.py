"""Prueba semanal de «olvidé mi contraseña», de punta a punta, contra producción.

``recuperacion-contrasena.yml`` hace lo que haría una persona: lo pide en la API,
lee el correo que llega, abre el enlace, pone otra contraseña y entra con ella. Es
la única forma de saber que el correo se entrega: la API contesta 202 aunque no
salga ninguno.

La cuenta de servicio:

- Su correo es un alias (``buzón+tenderflow-recuperacion@…``) del buzón que ya envía
  los avisos: llega al mismo sitio, se lee con la misma credencial y no puede ser la
  cuenta de nadie. La crea la primera pasada.
- No tiene concesión de acceso, así que con la contraseña buena la API le contesta
  ``403 access_not_granted``. Esa es la prueba de que la contraseña cambió; un
  ``200`` sería que la cuenta tiene permisos, y es un fallo.

Si el buzón no deja leer se comprueba solo que el correo salió, y se dice. Una
petición, una confirmación y un acceso por pasada: dentro de las cuotas de cualquiera.
El buzón se abre en solo lectura. Nada de esto imprime el correo, el enlace, el token
ni la contraseña: los runs son públicos.
"""

from __future__ import annotations

import imaplib
import json
import os
import re
import secrets
import ssl
import sys
import time
from datetime import UTC, datetime
from email import message_from_bytes, policy

from config import settings
from db.email_supresion import enviados_desde
from db.users import create_user, get_user_by_email, is_admin
from observability.acciones_github import anotar
from observability.alerts import notify
from observability.logging import configure_logging
from shared.auth_core import hash_password
from shared.outbound_http import pinned_https_request

_AUTH = "/api/v1/auth"
_TITULO = "Prueba de recuperar contraseña"
_ALIAS = "tenderflow-recuperacion"
#: Marca de la cuenta: si la dirección existe con otro nombre, no es la nuestra.
NOMBRE_CUENTA = "Cuenta de servicio: prueba de recuperación"

#: Lo que se espera al correo. El enlace vale 30 minutos.
ESPERA_SEGUNDOS = 300
_SONDEO_SEGUNDOS = 10
_TOKEN_RE = re.compile(r"/restablecer-contrasena#token=([A-Za-z0-9_-]{32,200})")


class RecuperacionFallida(RuntimeError):
    """Un paso no salió. Su mensaje es nuestro: no lleva correo, enlace ni token."""


def _alias(buzon: str) -> str:
    """La dirección de la cuenta de servicio. En minúsculas, como la busca la API."""
    usuario, arroba, dominio = buzon.strip().lower().rpartition("@")
    if not (usuario and arroba and dominio):
        raise RecuperacionFallida("ALERT_SMTP_USER no es una dirección de correo")
    return f"{usuario}+{_ALIAS}@{dominio}"


def _contrasena() -> str:
    """Al azar y de un solo uso. El final fijo cumple la política del alta."""
    return secrets.token_urlsafe(32) + "aA1"


def _preparar_cuenta(correo: str) -> None:
    """La cuenta de servicio existe y es la nuestra, o no se sigue."""
    cuenta = get_user_by_email(correo, include_deactivated=True)
    if cuenta is None:
        create_user(
            email=correo, password_hash=hash_password(_contrasena()), display_name=NOMBRE_CUENTA
        )
        return
    if cuenta["display_name"] != NOMBRE_CUENTA or is_admin(cuenta["id"]):
        raise RecuperacionFallida("la dirección de la prueba ya es de otra cuenta")


def _abrir_buzon() -> tuple[imaplib.IMAP4_SSL, int] | None:
    """El buzón en solo lectura y el UID del próximo correo; ``None`` si no deja leer."""
    host = settings.ALERT_SMTP_HOST.strip().lower()
    if not host.startswith("smtp."):
        return None
    try:
        # Sin contexto, imaplib no comprueba el certificado.
        imap = imaplib.IMAP4_SSL(
            "imap." + host.removeprefix("smtp."),
            ssl_context=ssl.create_default_context(),
            timeout=30,
        )
        imap.login(
            settings.ALERT_SMTP_USER.strip(),
            settings.ALERT_SMTP_PASSWORD.get_secret_value().strip(),
        )
        _, estado = imap.status("INBOX", "(UIDNEXT)")
        proximo = re.search(rb"UIDNEXT (\d+)", estado[0] or b"")
        elegido, _ = imap.select("INBOX", readonly=True)
    except (imaplib.IMAP4.error, OSError):
        return None
    return (imap, int(proximo[1])) if proximo and elegido == "OK" else None


def _token_recibido(imap: imaplib.IMAP4_SSL, correo: str, desde_uid: int) -> str | None:
    """El token del enlace, si ya llegó. Solo mira correos para la cuenta de servicio."""
    imap.noop()  # sin esto el servidor no cuenta los recién llegados
    _, hallados = imap.uid("SEARCH", "UID", f"{desde_uid}:*", "TO", f'"{correo}"')
    for uid in (hallados[0] or b"").split():
        # `n:*` devuelve el último correo aunque sea anterior a `n`.
        if int(uid) < desde_uid:
            continue
        _, partes = imap.uid("FETCH", uid.decode(), "(BODY.PEEK[])")
        for parte in partes:
            if not isinstance(parte, tuple):
                continue
            cuerpo = message_from_bytes(parte[1], policy=policy.default).get_body(("plain",))
            enlace = _TOKEN_RE.search(cuerpo.get_content()) if cuerpo else None
            if enlace:
                return enlace[1]
    return None


def _post(base_url: str, ruta: str, cuerpo: dict[str, str]) -> tuple[int, str]:
    """``POST`` a la API: estado y ``detail`` del error, si lo trae."""
    with pinned_https_request(
        "POST",
        f"{base_url}{_AUTH}{ruta}",
        headers={"Content-Type": "application/json", "User-Agent": "tenderflow"},
        body=json.dumps(cuerpo).encode(),
        timeout_seconds=60,
    ) as respuesta:
        try:
            datos = json.loads(b"".join(respuesta.iter_content()))
        except ValueError:
            datos = {}
        return respuesta.status_code, str(datos.get("detail", ""))


def _pedir_enlace(base_url: str, correo: str) -> None:
    estado, _ = _post(base_url, "/password-reset/request", {"email": correo})
    if estado != 202:
        raise RecuperacionFallida(f"la API no aceptó la petición (HTTP {estado})")


def _cambiar_y_entrar(base_url: str, correo: str, token: str) -> None:
    contrasena = _contrasena()
    estado, _ = _post(base_url, "/password-reset/confirm", {"token": token, "password": contrasena})
    if estado != 200:
        raise RecuperacionFallida(f"el enlace del correo no cambió la contraseña (HTTP {estado})")
    estado, detalle = _post(base_url, "/login", {"email": correo, "password": contrasena})
    if estado == 200:
        raise RecuperacionFallida(
            "la contraseña cambió, pero la cuenta de servicio puede entrar: retirarle el acceso"
        )
    if (estado, detalle) != (403, "access_not_granted"):
        raise RecuperacionFallida(f"la contraseña nueva no vale para entrar (HTTP {estado})")


def probar(base_url: str) -> tuple[bool, str]:
    """Una pasada: ``(completa, qué se comprobó)``. Lanza si algo no funciona."""
    base_url = base_url.strip().rstrip("/")
    if not base_url:
        raise RecuperacionFallida("falta la variable SMOKE_BASE_URL")
    correo = _alias(settings.ALERT_SMTP_USER)
    _preparar_cuenta(correo)
    # El buzón se abre antes de pedir: lo que ya hubiera dentro no cuenta.
    buzon = _abrir_buzon()
    inicio = datetime.now(UTC)
    limite = time.monotonic() + ESPERA_SEGUNDOS
    _pedir_enlace(base_url, correo)

    if buzon is None:
        while not enviados_desde(inicio):
            if time.monotonic() >= limite:
                raise RecuperacionFallida("la aplicación no envió ningún correo tras la petición")
            time.sleep(_SONDEO_SEGUNDOS)
        return False, (
            "El buzón no deja leer: solo se comprobó que la aplicación envió un correo. "
            "Que llegue y que el enlace sirva queda sin comprobar."
        )

    imap, desde_uid = buzon
    with imap:
        while (token := _token_recibido(imap, correo, desde_uid)) is None:
            if time.monotonic() >= limite:
                raise RecuperacionFallida(
                    f"el correo no llegó a la bandeja de entrada en {ESPERA_SEGUNDOS // 60} minutos"
                )
            time.sleep(_SONDEO_SEGUNDOS)
    _cambiar_y_entrar(base_url, correo, token)
    return True, "El correo llegó, el enlace cambió la contraseña y la nueva vale para entrar."


def main() -> int:
    configure_logging()
    try:
        completa, que = probar(os.environ.get("SMOKE_BASE_URL", ""))
    except Exception as exc:
        # El mensaje de los fallos propios no lleva valores; de los ajenos, solo la clase.
        motivo = str(exc) if isinstance(exc, RecuperacionFallida) else type(exc).__name__
        anotar("error", _TITULO, f"Falló: {motivo}.")
        notify(
            "error",
            "Recuperar contraseña no funciona",
            f"La prueba semanal falló: {motivo}.\n\n"
            "Qué mirar: docs/runbooks/correo-transaccional.md, «La prueba semanal».",
        )
        return 1
    anotar("notice" if completa else "warning", _TITULO, que)
    return 0


if __name__ == "__main__":
    sys.exit(main())
