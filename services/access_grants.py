"""Criterio de las concesiones dinámicas de acceso OAuth (RFC 242).

Aquí vive **quién puede entrar por OAuth** (:func:`acceso_oauth_permitido`), si
sus claves de API siguen valiendo (:func:`titular_con_acceso`) y a qué invitados
de un equipo les falta el acceso (:func:`invitados_sin_entrar`).
**Qué no se puede conceder** lo dice
:func:`shared.concesiones_acceso.validar_concesion`: está en ``shared/`` porque
``db/access_grants.py`` la consulta antes de escribir y la persistencia no
importa de esta capa. El SQL y la transacción están en ``db/access_grants.py``.

Hoy la regla es una: el dominio de un proveedor de correo público no se concede
como dominio. El formulario de solicitud es público y anónimo
(``api/routes/publico_solicitudes.py``) y el panel concede el dominio de la
solicitud con un clic; sin esta regla, una petición enviada desde
``quien-sea@gmail.com`` y ese clic dejaban entrar a cualquier cuenta de Gmail.
Lo que el administrador aprueba ahí es a una persona, así que lo que se concede
es su email.
"""

from __future__ import annotations

from collections.abc import Mapping

from db import access_grants as _concesiones
from observability.logging import get_logger
from shared.auth_core import oauth_email_allowed, oauth_email_parts

log = get_logger(__name__)

#: Cuánto se siguen enseñando las invitaciones que caducaron sin aceptarse.
_DIAS_CADUCADAS = 30


class InvitadoSinEntrar(_concesiones.InvitacionSinAceptar):
    #: Lo que hoy le diría el alta o el login a esa dirección.
    tiene_acceso: bool


def invitados_sin_entrar() -> list[InvitadoSinEntrar]:
    """Invitados a un equipo a los que su enlace no les sirve.

    Al invitar solo se concede a un correo corporativo
    (``services/concesion_automatica.py``): aquí salen las invitaciones vivas cuya
    dirección no entraría, y las caducadas sin aceptar, entre o no.

    shortcut: una consulta de acceso por invitación, que hoy son unas pocas;
    preguntarlo en una sola si pasan de cientos.
    """
    invitados = [
        InvitadoSinEntrar(**fila, tiene_acceso=acceso_oauth_permitido(fila["email"]))
        for fila in _concesiones.invitaciones_sin_aceptar(dias_caducadas=_DIAS_CADUCADAS)
    ]
    return [i for i in invitados if i["caducada"] or not i["tiene_acceso"]]


def acceso_oauth_permitido(email: str) -> bool:
    """Allowlist estática o concesión dinámica; cualquier fallo dinámico deniega.

    Es la única definición de «esta dirección puede entrar por OAuth»: la usan
    el callback de la API (``api/routes/auth.py::_oauth_access_allowed``, y a
    través de ella ``admin_solicitudes``) y el login del MCP interno. Síncrona:
    la mitad dinámica consulta ``access_grants`` en Postgres, así que se llama
    desde un hilo.
    """
    if oauth_email_allowed(email):
        return True
    try:
        # Por el módulo, no por una referencia capturada: los tests sustituyen
        # `db.access_grants.is_access_granted`.
        return bool(_concesiones.is_access_granted(email))
    except Exception:
        log.exception("oauth_dynamic_allowlist_unavailable")
        return False


def titular_con_acceso(titular: Mapping[str, object], *, concedido: bool) -> bool:
    """¿Podría iniciar sesión hoy el titular de una clave de API personal?

    La regla del login (``api/routes/auth/login.py``): los administradores
    entran siempre; el resto, por la lista estática o por una concesión viva.
    No consulta la base: ``concedido`` lo trae la misma lectura que valida la
    clave (``ApiKeyRepository.lookup_for_auth``).
    """
    email = str(titular["email"])
    return (
        bool(titular["is_admin"])
        or oauth_email_allowed(email)
        # El SQL parte la dirección por la «@» sin mirar si tiene forma de tal.
        or (concedido and oauth_email_parts(email) is not None)
    )
