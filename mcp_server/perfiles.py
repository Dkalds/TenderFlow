"""Los dos perfiles del MCP: administración y cliente.

El servicio atiende dos servidores MCP con un solo servidor de autorización:

- **admin** (``/mcp``, ámbito :data:`SCOPE`): el de siempre, para ``is_admin``,
  con SQL libre sobre toda la base (ADR-036).
- **cliente** (``/equipo/mcp``, ámbito :data:`SCOPE_CLIENTE`): una persona sobre
  **una** de sus organizaciones, con las herramientas de
  ``mcp_server/tools/organizacion.py``.

El perfil lo decide el servidor al autorizar (:func:`perfil_pedido`) y viaja en
la columna ``datos`` del token; ni el canje ni el refresh lo leen de la petición.
Cada servidor solo registra lo que :data:`HERRAMIENTAS_POR_PERFIL` le reconoce:
una herramienta nueva sin clasificar no arranca. Modelo de amenazas:
``docs/rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from mcp.server.auth.provider import AccessToken, AuthorizationCode, RefreshToken

from config.settings import RUTA_MCP_CLIENTE, mcp_public_url

__all__ = [
    "HERRAMIENTAS_POR_PERFIL",
    "RUTA_MCP",
    "RUTA_MCP_CLIENTE",
    "SCOPE",
    "SCOPE_CLIENTE",
    "AccesoMcp",
    "CodigoMcp",
    "Concesion",
    "IdentidadCliente",
    "Perfil",
    "RefrescoMcp",
    "concesion_de_datos",
    "fijar_identidad",
    "identidad_actual",
    "perfil_pedido",
    "url_mcp_cliente",
    "url_publica",
]

Perfil = Literal["admin", "cliente"]

#: Ámbito OAuth del perfil de administración: todo es lectura.
SCOPE = "tenderflow:leer"
#: Ámbito del perfil de cliente. Ninguno de los dos incluye al otro.
SCOPE_CLIENTE = "tenderflow:organizacion"
RUTA_MCP = "/mcp"
#: ``MCP_PUBLIC_URL`` en desarrollo si no está configurada (en prod aborta el arranque).
_URL_LOCAL = "http://localhost:8080"

#: Qué herramientas puede registrar, listar y ejecutar cada servidor. Las tres de
#: licitaciones están en los dos, con implementaciones distintas.
HERRAMIENTAS_POR_PERFIL: Mapping[Perfil, frozenset[str]] = {
    "admin": frozenset(
        {
            "describir_esquema",
            "describir_tabla",
            "consultar_sql",
            "consultar_sql_clientes",
            "buscar_licitaciones",
            "buscar_en_pliegos",
            "ficha_licitacion",
        }
    ),
    "cliente": frozenset(
        {
            "buscar_licitaciones",
            "buscar_en_pliegos",
            "ficha_licitacion",
            "mis_oportunidades",
            "mi_agenda",
            "vencimientos_cartera",
        }
    ),
}


def url_publica() -> str:
    return mcp_public_url() or _URL_LOCAL


def url_mcp_cliente() -> str:
    """El ``resource`` (RFC 8707) del servidor de clientes."""
    return f"{url_publica()}{RUTA_MCP_CLIENTE}"


def perfil_pedido(resource: str | None, scopes: Sequence[str]) -> Perfil:
    """El perfil de una petición de ``/authorize``. Pedir ``admin`` no es tenerlo.

    Cliente si el ``resource`` es el servidor de clientes —se mira solo la ruta: ante
    la duda, el perfil con menos alcance— o si, sin ``resource``, solo se pide su
    ámbito. Lo demás es administración, que sigue exigiendo ``is_admin``.
    """
    if resource is not None:
        return "cliente" if urlsplit(resource).path.rstrip("/") == RUTA_MCP_CLIENTE else "admin"
    return "cliente" if set(scopes) == {SCOPE_CLIENTE} else "admin"


@dataclass(frozen=True)
class Concesion:
    """Lo que un token autoriza además de a quién: el perfil y, si es de cliente, dónde."""

    perfil: Perfil = "admin"
    organization_id: int | None = None
    #: Cuándo se canjeó el código (ISO). Los tokens rotan y los gastados se purgan:
    #: sin copiarlo de uno a otro, la fecha de conexión se perdería.
    conectado_en: str | None = None

    def como_datos(self) -> dict[str, object]:
        """Las claves de ``mcp_oauth_tokens.datos``. Un token de admin no gana ninguna."""
        if self.perfil == "admin":
            return {}
        return {
            "perfil": self.perfil,
            "organization_id": self.organization_id,
            "conectado_en": self.conectado_en,
        }

    def como_auditoria(self) -> dict[str, object]:
        """Lo que se añade al ``detail`` de ``mcp_audit_log`` en el perfil de cliente."""
        if self.perfil == "admin":
            return {}
        return {"perfil": self.perfil, "organization_id": self.organization_id}


def concesion_de_datos(datos: Mapping[str, object] | None) -> Concesion | None:
    """La concesión guardada en un token, o ``None`` si no se entiende (se deniega).

    Sin ``perfil`` es un token de administración: los emitidos antes de que hubiera
    dos perfiles no lo llevan, y los de ahora tampoco.
    """
    datos = datos or {}
    perfil = datos.get("perfil")
    if perfil is None:
        return Concesion()
    organizacion = datos.get("organization_id")
    if perfil != "cliente" or isinstance(organizacion, bool) or not isinstance(organizacion, int):
        return None
    conectado = datos.get("conectado_en")
    return Concesion("cliente", organizacion, conectado if isinstance(conectado, str) else None)


class AccesoMcp(AccessToken):
    """El access token validado, con su concesión. El SDK lo entrega tal cual a la tool."""

    concesion: Concesion = Concesion()


class CodigoMcp(AuthorizationCode):
    concesion: Concesion = Concesion()


class RefrescoMcp(RefreshToken):
    concesion: Concesion = Concesion()


@dataclass(frozen=True)
class IdentidadCliente:
    """Quién pregunta y sobre qué organización, durante una llamada de cliente."""

    user_id: int
    organization_id: int


_identidad: ContextVar[IdentidadCliente | None] = ContextVar("mcp_identidad_cliente", default=None)


def fijar_identidad(identidad: IdentidadCliente) -> None:
    """La fija la envoltura dentro del hilo de la tool: su contexto muere con la llamada."""
    _identidad.set(identidad)


def identidad_actual() -> IdentidadCliente:
    """La identidad de la llamada. Fuera de una llamada de cliente no hay: lanza."""
    identidad = _identidad.get()
    if identidad is None:
        raise RuntimeError("herramienta de cliente ejecutada sin identidad")
    return identidad
