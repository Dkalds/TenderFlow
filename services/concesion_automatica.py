"""Concede solo el acceso a un correo corporativo: al que lo pide y al que invitan.

RFC 2026-12-26-conceder-acceso-automatico y 2026-12-31-la-invitacion-da-acceso.
La regla: se concede **la dirección, nunca el dominio**, si el dominio no es de
correo público ni desechable y tiene servidores de correo (MX). Es seguro porque
conceder una dirección no deja entrar a quien rellena el formulario ni a quien
invita, sino a quien controla ese buzón: Google y Microsoft lo acreditan (ADR-037),
y la contraseña de estas cuentas solo se elige desde un enlace que llega a él
(``services.email_verification.process_registration``).

Lo que no cumple, lo que alguien ya decidió en contra y lo que pasa de los topes
diarios espera en Ops a que decida una persona: la solicitud en la cola, con aviso
al operador y el motivo; el invitado, en «Invitados que no pueden entrar en su equipo».

Corre como job (``services.jobs.TIPO_SOLICITUD_ACCESO`` y ``TIPO_ACCESO_INVITADO``),
fuera de la petición: ni quien envía el formulario ni quien invita pueden saber por
la respuesta, ni por lo que tarda, si se concedió.
"""

from __future__ import annotations

from typing import Final

from email_validator import EmailNotValidError, EmailUndeliverableError, validate_email

from config.settings import settings
from db.access_grants import (
    conceder_invitado_por_regla,
    concedido_por_regla,
    resolver_por_regla,
)
from db.email_supresion import hash_de_email
from db.repositories.organizations import OrganizationRepository
from db.solicitudes_acceso import contar_pendientes, obtener_solicitud
from observability.logging import get_logger
from services.access_grants import acceso_oauth_permitido
from services.rate_limiting import get_rate_limiter
from services.solicitudes_acceso import (
    avisar_operador_de_solicitud,
    notificar_acceso_concedido,
)
from shared.concesiones_acceso import dominio_abierto, servidor_abierto

log = get_logger(__name__)

#: Autor de la concesión y de su auditoría, según de dónde venga.
REGLA: Final = "auto:correo_corporativo"
REGLA_INVITACION: Final = "auto:invitacion"

_TIMEOUT_DNS_SEGUNDOS = 5

#: Por qué se quedó en la cola, escrito para el operador que recibe el aviso.
_MOTIVOS: Final[dict[str, str]] = {
    "correo_publico": "correo público o desechable: decide una persona",
    "direccion_no_valida": "la dirección no está bien formada",
    "dominio_sin_correo": "el dominio no existe o no recibe correo",
    "sin_comprobar": "no se pudo comprobar el dominio después de varios intentos",
    "decision_previa": "ya hubo una decisión en contra (acceso revocado, "
    "solicitud descartada o cuenta desactivada)",
    "tope": "se alcanzó el tope diario de concesiones automáticas",
    "aviso_no_enviado": "el acceso está concedido, pero no se pudo escribir a la persona",
}


class DominioSinComprobar(RuntimeError):
    """El DNS no contestó: ni sí ni no. La cola reintenta con espera."""


def revisar_solicitud(solicitud_id: int, *, ultimo_intento: bool, reintento: bool = False) -> str:
    """Aplica la regla a una solicitud pendiente y devuelve qué se hizo.

    ``concedida``, ``ya_entraba``, ``no_pendiente`` o la clave de
    :data:`_MOTIVOS` por la que sigue en la cola. Relanza cualquier fallo para
    que la cola reintente; en el último intento avisa al operador, porque si no
    la solicitud se quedaría sin que nadie lo supiera.

    El correo sale después de confirmar la concesión, y un despliegue puede
    cortar entre las dos cosas. Por eso un ``reintento`` que la encuentra ya
    concedida por la regla vuelve a escribir: es preferible un aviso repetido a
    un acceso concedido del que nadie se entera.
    """
    solicitud = obtener_solicitud(solicitud_id)
    if solicitud is None:
        return "no_pendiente"
    email = str(solicitud["email"]).strip().lower()
    a_medias = reintento and solicitud["estado"] == "atendida" and concedido_por_regla(email)
    if solicitud["estado"] != "pendiente" and not a_medias:
        return "no_pendiente"
    empresa = str(solicitud["empresa"]) if solicitud["empresa"] else None
    origen = str(solicitud["origen"]) if solicitud["origen"] else None
    try:
        resultado = "concedida" if a_medias else _resolver(solicitud_id, email)
    except Exception:
        if not ultimo_intento:
            raise
        log.warning("solicitud_acceso_sin_comprobar", solicitud_id=solicitud_id, exc_info=True)
        resultado = "sin_comprobar"

    # Solo el resultado: ni la dirección ni el dominio van al log.
    log.info("solicitud_acceso_revisada", solicitud_id=solicitud_id, resultado=resultado)
    if resultado == "no_pendiente":
        return resultado
    motivo = _MOTIVOS.get(resultado)
    if motivo is None and not _avisar_a_la_persona(email, empresa, sin_tope=a_medias):
        motivo = _MOTIVOS["aviso_no_enviado"]
    if motivo is not None:
        avisar_operador_de_solicitud(
            solicitud_id=solicitud_id,
            empresa=empresa,
            origen=origen,
            pendientes=contar_pendientes(),
            motivo=motivo,
        )
    return resultado


def _resolver(solicitud_id: int, email: str) -> str:
    # La misma pregunta que hace el login: si ya entra, no hay nada que conceder.
    ya_entra = acceso_oauth_permitido(email)
    if not ya_entra and (motivo := _motivo_para_no_conceder(email)):
        return motivo
    return resolver_por_regla(
        solicitud_id,
        regla=REGLA,
        ya_entra=ya_entra,
        max_diarias=settings.ACCESO_AUTO_MAX_DIARIAS,
        max_por_dominio=settings.ACCESO_AUTO_MAX_POR_DOMINIO,
    )


def revisar_invitacion(invitacion_id: int, organization_id: int, *, ultimo_intento: bool) -> str:
    """Aplica la regla a quien acaba de invitar un equipo y devuelve qué se hizo.

    Los mismos resultados que :func:`revisar_solicitud`. No escribe a nadie: a la
    persona ya le llega la invitación, y lo que no se concede lo enseña Ops.
    Relanza los fallos para que la cola reintente; que el DNS siga sin contestar
    en el último intento no es una avería, es alguien que espera en Ops.
    """
    invitacion = OrganizationRepository().get_invitation(organization_id, invitacion_id)
    if invitacion is None:
        return "no_pendiente"
    try:
        resultado = _resolver_invitacion(invitacion_id, str(invitacion["email"]))
    except DominioSinComprobar:
        if not ultimo_intento:
            raise
        resultado = "sin_comprobar"
    # Solo el resultado: ni la dirección ni el dominio van al log.
    log.info("acceso_invitado_revisado", invitacion_id=invitacion_id, resultado=resultado)
    return resultado


def _resolver_invitacion(invitacion_id: int, email: str) -> str:
    if acceso_oauth_permitido(email):
        return "ya_entraba"
    return _motivo_para_no_conceder(email) or conceder_invitado_por_regla(
        invitacion_id,
        regla=REGLA_INVITACION,
        max_diarias=settings.ACCESO_AUTO_INVITACION_MAX_DIARIAS,
        max_por_organizacion=settings.ACCESO_AUTO_INVITACION_MAX_POR_ORGANIZACION,
        max_por_dominio=settings.ACCESO_AUTO_INVITACION_MAX_POR_DOMINIO,
    )


def _motivo_para_no_conceder(email: str) -> str | None:
    """Clave de :data:`_MOTIVOS`, o ``None`` si el dominio es corporativo.

    Lanza :class:`DominioSinComprobar` si el DNS no contesta: no conceder y no
    rechazar son lo mismo solo cuando ya no queda otro intento.
    """
    if dominio_abierto(email.rpartition("@")[2]):
        return "correo_publico"
    try:
        validado = validate_email(
            email,
            allow_smtputf8=False,
            check_deliverability=True,
            timeout=_TIMEOUT_DNS_SEGUNDOS,
        )
    except EmailUndeliverableError:
        return "dominio_sin_correo"
    except EmailNotValidError:
        return "direccion_no_valida"
    if any(etiqueta.startswith("xn--") for etiqueta in validado.ascii_domain.split(".")):
        # Un dominio con caracteres que imitan a otros engaña a quien mira la
        # consola: que lo mire con la solicitud delante.
        return "direccion_no_valida"
    # `mx` solo existe si el DNS contestó (sin contestación la biblioteca da la
    # dirección por buena), y trae el registro A cuando no hay MX.
    servidores = getattr(validado, "mx", None)
    if servidores is None:
        raise DominioSinComprobar("El DNS no contestó a la consulta de MX")
    if validado.mx_fallback_type is not None:
        return "dominio_sin_correo"
    if any(servidor_abierto(servidor) for _, servidor in servidores):
        return "correo_publico"
    return None


def _avisar_a_la_persona(email: str, empresa: str | None, *, sin_tope: bool) -> bool:
    """Le escribe que ya puede entrar, una vez al día por dirección como mucho.

    El formulario es anónimo: sin este tope, mandarlo en bucle con la dirección
    de alguien que ya entra le llenaría el buzón. Agrupado no es un fallo.

    ``sin_tope`` para el envío que se quedó a medias: el tope se cuenta antes de
    enviar, así que ya está gastado por el intento que se cortó. Ahí lo acotan
    los intentos de la cola.
    """
    if not sin_tope and not get_rate_limiter().check(
        f"acceso_concedido:{hash_de_email(email)}",
        max_calls=1,
        window_seconds=86_400,
        abierto_si_falla=True,
    ):
        return True
    return notificar_acceso_concedido(email=email, empresa=empresa)
