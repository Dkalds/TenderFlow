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

from pathlib import Path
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


#: Unos 36.000 dominios gratuitos y desechables de dos listas mantenidas por
#: terceros; cada fichero lleva su fuente y su licencia. No prohíbe nada a un
#: administrador: solo deja la solicitud en la cola en vez de concederla sola
#: (RFC 2026-12-26).
#:
#: shortcut: es una copia con fecha, no sigue sola a los que nacen cada semana.
#: Refrescarla (docs/runbooks/conceder-acceso.md) si se cuela uno.
_LISTAS = Path(__file__).with_name("correo_abierto")

#: Lo que falta en esas listas y recibe correo (comprobado el 2026-12-26).
_CORREO_ABIERTO_SIN_LISTAR: Final[frozenset[str]] = frozenset(
    {
        # Operadores y proveedores con buzón para cualquiera.
        "bbox.fr",
        "clix.pt",
        "disroot.org",
        "euskalnet.net",
        "euskaltel.net",
        "hey.com",
        "hispeed.ch",
        "ik.me",
        "jazztel.es",
        "mailbox.org",
        "menta.net",
        "movistar.com",
        "mundo-r.com",
        "mundo-r.net",
        "netcabo.pt",
        "startmail.com",
        "telecable.es",
        "vivaldi.net",
        "vodafone.es",
        "ya.com",
        # Alias anónimos que reenvían a otro buzón.
        "addy.io",
        "addymail.com",
        "anonaddy.com",
        "anonaddy.me",
        "burnermail.io",
        "erine.email",
        "mozmail.com",
        "privaterelay.appleid.com",
        "relay.firefox.com",
        "simplelogin.co",
        "simplelogin.com",
        "simplelogin.io",
        "temp-mail.io",
        # Erratas de los grandes que recoge un tercero.
        "gamil.com",
        "gmsil.com",
        "gnail.com",
        "hotmali.com",
        "hotmil.com",
        "hotnail.com",
        "iclud.com",
        "oulook.com",
        "outloo.com",
    }
)

#: Servidores de correo (MX) de los proveedores públicos. Recogen sus dominios
#: de país (hotmail.fr, gmx.at) sin listarlos uno a uno. Van aparte de los
#: dominios porque no son lo mismo: el correo de **empresa** de Microsoft está en
#: ``*.mail.protection.outlook.com`` y el de Google en ``aspmx.l.google.com``.
#: Los de Proton, Zoho, Yandex, Mail.ru y Tutanota sirven también a dominios de
#: empresa y no se distinguen: esas empresas esperan en la cola.
_SERVIDORES_PUBLICOS: Final[frozenset[str]] = frozenset(
    {
        "gmail-smtp-in.l.google.com",
        "olc.protection.outlook.com",
        "yahoodns.net",
        "mail.icloud.com",
        "gmx.net",
        "mail.ru",
        "proton.ch",
        "protonmail.ch",
        "simplelogin.co",
        "anonaddy.me",
        "tutanota.de",
        "yandex.net",
        "yandex.ru",
        "zoho.com",
        "zoho.eu",
    }
)


def dominio_abierto(dominio: str) -> bool:
    """¿Puede cualquiera hacerse un buzón en ``dominio``? Correo público o desechable.

    Cuentan los subdominios: ``x.yopmail.com`` es tan desechable como su padre.
    """
    return not _con_sus_padres(dominio).isdisjoint(
        DOMINIOS_DE_CORREO_PUBLICO.union(
            _CORREO_ABIERTO_SIN_LISTAR, _lista("desechables"), _lista("gratuitos")
        )
    )


def servidor_abierto(servidor: str) -> bool:
    """Lo mismo mirando el servidor MX al que el dominio manda su correo.

    De las listas valen solo los desechables: entre los gratuitos está
    ``outlook.com``, de donde cuelga también el correo de empresa.
    """
    return not _con_sus_padres(servidor).isdisjoint(
        _SERVIDORES_PUBLICOS.union(_lista("desechables"))
    )


def _lista(nombre: Literal["desechables", "gratuitos"]) -> list[str]:
    # Sin caché: son unos milisegundos por solicitud de acceso, y guardarlas
    # serían varios MB en la memoria de la API para unas pocas al día.
    # Las líneas `#` de cabecera no estorban: ningún dominio casa con ellas.
    return (_LISTAS / f"{nombre}.txt").read_text(encoding="utf-8").splitlines()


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
