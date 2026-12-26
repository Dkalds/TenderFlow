"""Qué concesión dinámica de acceso OAuth se puede escribir (RFC 242).

El criterio lo aplica ``db/access_grants.py`` en las dos funciones que escriben,
para que ningún llamador pueda saltárselo. La persistencia no puede importar de
la capa de dominio (AGENTS.md §2), así que la regla vive aquí y no en
``services/access_grants.py``. Solo biblioteca estándar.

Hoy la regla es una: el dominio de un proveedor de correo público no se concede
como dominio. El formulario de solicitud es público y anónimo
(``api/routes/publico_solicitudes.py``) y el panel concede el dominio de la
solicitud con un clic; sin esta regla, una petición enviada desde
``quien-sea@gmail.com`` y ese clic dejaban entrar a cualquier cuenta de Gmail.
Lo que el administrador aprueba ahí es a una persona, así que lo que se concede
es su email.
"""

from __future__ import annotations

from typing import Final, Literal

__all__ = [
    "DOMINIOS_DE_CORREO_PUBLICO",
    "AccessGrantKind",
    "ConcesionInvalida",
    "dominio_abierto",
    "servidor_abierto",
    "validar_concesion",
]

AccessGrantKind = Literal["email", "domain"]


class ConcesionInvalida(ValueError):
    """La concesión pedida no se puede escribir.

    Su mensaje está escrito para el administrador: la ruta lo devuelve tal cual
    en un 422. Es un ``ValueError`` con nombre propio justo por eso —el
    manejador global de ``ValueError`` (``api/errors.py``) enmascara el mensaje
    a propósito, y aquí publicarlo es una decisión, no un descuido—.
    """


#: Proveedores de correo abiertos al público: cualquiera puede darse de alta.
#:
#: Lista **explícita y cerrada**, no una heurística: lo que se compara es el
#: dominio exacto, de modo que ``gmail.com.empresa.example`` o un subdominio
#: propio no caen aquí por parecerse. Ampliarla es añadir una línea; tiene un
#: test que la fija (``tests/test_services_access_grants.py``) para que quitar
#: una no pase desapercibido.
DOMINIOS_DE_CORREO_PUBLICO: Final[frozenset[str]] = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "outlook.es",
        "hotmail.com",
        "hotmail.es",
        "live.com",
        "msn.com",
        "yahoo.com",
        "yahoo.es",
        "icloud.com",
        "me.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
        "gmx.es",
        "aol.com",
        "zoho.com",
        "yandex.com",
        "mail.com",
        "telefonica.net",
        "movistar.es",
        "orange.es",
        "ono.com",
    }
)


#: Más correo público. No va en la lista de arriba porque esta no prohíbe nada a
#: un administrador: solo deja la solicitud en la cola en vez de concederla sola
#: (RFC 2026-12-26).
_OTRO_CORREO_PUBLICO: Final[frozenset[str]] = frozenset(
    {
        "ymail.com",
        "rocketmail.com",
        "mac.com",
        "pm.me",
        "tuta.com",
        "tuta.io",
        "tutanota.com",
        "fastmail.com",
        "hushmail.com",
        "gmx.net",
        "gmx.de",
        "web.de",
        "mail.ru",
        "yandex.ru",
        "qq.com",
        "163.com",
        "terra.es",
        "ya.com",
        "wanadoo.es",
        "jazztel.es",
        "vodafone.es",
        "euskaltel.net",
        "telecable.es",
    }
)

#: Servidores de correo (MX) de los proveedores públicos. Recogen sus dominios
#: de país (hotmail.fr, yahoo.co.uk) sin listarlos uno a uno. Van aparte de los
#: dominios porque no son lo mismo: el correo de **empresa** de Microsoft está en
#: ``*.mail.protection.outlook.com`` y el de Google en ``aspmx.l.google.com``.
_SERVIDORES_PUBLICOS: Final[frozenset[str]] = frozenset(
    {
        "gmail-smtp-in.l.google.com",
        "olc.protection.outlook.com",
        "yahoodns.net",
        "mail.icloud.com",
    }
)

#: Buzones desechables; valen como dominio y como servidor.
#:
#: shortcut: lista a mano de los más usados, sin seguir a los que nacen cada
#: semana. Cambiarla por una mantenida si se cuela uno: hoy lo acotan los topes
#: diarios y se ve en Ops.
_DESECHABLES: Final[frozenset[str]] = frozenset(
    {
        "mailinator.com",
        "guerrillamail.com",
        "sharklasers.com",
        "10minutemail.com",
        "temp-mail.org",
        "tempmail.com",
        "yopmail.com",
        "maildrop.cc",
        "trashmail.com",
        "getnada.com",
        "dispostable.com",
        "mailnesia.com",
        "mohmal.com",
        "moakt.com",
        "throwawaymail.com",
        "mail.tm",
        "emailondeck.com",
        "fakeinbox.com",
        "spamgourmet.com",
        "mailcatch.com",
    }
)


def dominio_abierto(dominio: str) -> bool:
    """¿Puede cualquiera hacerse un buzón en ``dominio``? Correo público o desechable.

    Cuentan los subdominios: ``x.yopmail.com`` es tan desechable como su padre.
    """
    return not _con_sus_padres(dominio).isdisjoint(
        DOMINIOS_DE_CORREO_PUBLICO | _OTRO_CORREO_PUBLICO | _DESECHABLES
    )


def servidor_abierto(servidor: str) -> bool:
    """Lo mismo mirando el servidor MX al que el dominio manda su correo."""
    return not _con_sus_padres(servidor).isdisjoint(_SERVIDORES_PUBLICOS | _DESECHABLES)


def _con_sus_padres(nombre: str) -> set[str]:
    etiquetas = nombre.strip().rstrip(".").lower().split(".")
    return {".".join(etiquetas[i:]) for i in range(len(etiquetas))}


def validar_concesion(kind: AccessGrantKind, value: str) -> None:
    """Lanza :class:`ConcesionInvalida` si esa concesión no se debe escribir.

    ``value`` llega ya normalizado (``db.access_grants.normalize_grant``). La
    concesión por **email** de una dirección de esos mismos proveedores sigue
    siendo válida: es justo la alternativa que propone el mensaje.
    """
    if kind == "domain" and value in DOMINIOS_DE_CORREO_PUBLICO:
        raise ConcesionInvalida(
            f"{value} es un proveedor de correo público: conceder el dominio dejaría "
            "entrar a cualquiera que tenga una cuenta ahí. Concede el email de la persona."
        )
