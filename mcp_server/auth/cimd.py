"""Clientes OAuth que se identifican con una URL (*Client ID Metadata Documents*, CIMD).

En vez de registrarse (DCR), el cliente manda como ``client_id`` la URL https de un
JSON que lo describe, y el servidor lo descarga. La especificación MCP 2026-07-28
prefiere esta vía y da el DCR por obsoleto; Claude publica los suyos en
``claude.ai/oauth/…``.

La URL la escribe quien llama a ``/authorize`` sin autenticarse, así que solo se
descarga de los hosts de ``MCP_CIMD_HOSTS`` (vacío = apagado), sin seguir
redirecciones y con la conexión fijada a una IP pública
(:mod:`shared.outbound_http`). Los ``redirect_uris`` que declara pasan por la misma
allowlist que los del DCR: eso lo comprueba el proveedor.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import urllib3
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull
from pydantic import AnyUrl

from config.settings import mcp_cimd_hosts
from observability.logging import get_logger
from shared.outbound_http import pinned_https_request

__all__ = ["ClienteCimd", "es_url", "leer_documento", "url_admitida"]

log = get_logger(__name__)

#: El tope que recomienda draft-ietf-oauth-client-id-metadata-document §6.6.
MAX_BYTES_DOCUMENTO = 5 * 1024
TIMEOUT_DOCUMENTO = 5.0

_RE_URL = re.compile(r"https://(?P<host>[a-z0-9.-]+)(?P<ruta>(?:/[A-Za-z0-9._~-]+)+)")
_LOOPBACK = frozenset({"localhost", "127.0.0.1"})


def es_url(client_id: str) -> bool:
    """¿Es un ``client_id`` de CIMD? Los del DCR son UUID y nunca llevan esquema."""
    return client_id.startswith("https://")


def url_admitida(client_id: str) -> bool:
    """Forma canónica (sin puerto, credenciales, consulta, fragmento ni ``..``) y host permitido."""
    partes = _RE_URL.fullmatch(client_id)
    return (
        partes is not None
        and partes["host"] in mcp_cimd_hosts()
        and not {".", ".."} & set(partes["ruta"].split("/"))
    )


def leer_documento(url: str) -> dict[str, object] | None:
    """Los metadatos del cliente que publica ``url``, o ``None`` si no se puede fiar de ellos.

    Solo clientes públicos (PKCE): con un documento que cualquiera lee no hay secreto
    compartido posible, y el SDK no comprueba ``private_key_jwt``.
    """
    try:
        with pinned_https_request(
            "GET",
            url,
            headers={"Accept": "application/json"},
            timeout_seconds=TIMEOUT_DOCUMENTO,
            allowed_hosts=frozenset(mcp_cimd_hosts()),
        ) as respuesta:
            if respuesta.status_code != 200:
                raise ValueError(f"HTTP {respuesta.status_code}")
            cuerpo = b""
            for trozo in respuesta.iter_content():
                cuerpo += trozo
                if len(cuerpo) > MAX_BYTES_DOCUMENTO:
                    raise ValueError(f"más de {MAX_BYTES_DOCUMENTO} bytes")
        datos = json.loads(cuerpo)
        if not isinstance(datos, dict) or datos.get("client_id") != url:
            raise ValueError("client_id no es la URL del documento")
        if datos.get("token_endpoint_auth_method", "none") != "none" or "client_secret" in datos:
            raise ValueError("solo se admiten clientes públicos")
        nombre, redirects = datos.get("client_name"), datos.get("redirect_uris")
        if nombre is not None and not isinstance(nombre, str):
            raise ValueError("client_name no es texto")
        if not isinstance(redirects, list) or not redirects:
            raise ValueError("sin redirect_uris")
        return {
            "client_id": url,
            "client_name": nombre,
            # Normalizados como los del DCR, que es como los compara la allowlist.
            "redirect_uris": [str(AnyUrl(uri)) for uri in redirects],
            "token_endpoint_auth_method": "none",
        }
    # `requests.RequestException` es un `OSError`; el DNS rechazado y pydantic, `ValueError`.
    except (ValueError, OSError, RecursionError, urllib3.exceptions.HTTPError) as exc:
        log.warning("mcp_cimd_documento_rechazado", client_id=url, motivo=str(exc)[:200])
        return None


class ClienteCimd(OAuthClientInformationFull):
    """Cliente cuyo loopback admite cualquier puerto, como manda RFC 8252 §7.3.

    Una aplicación de escritorio escucha en un puerto distinto cada vez y no puede
    publicarlo: Claude Code declara ``http://localhost/callback``. El SDK compara la
    URI exacta, que en el DCR basta porque cada instalación registra la suya.
    """

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        try:
            return super().validate_redirect_uri(redirect_uri)
        except InvalidRedirectUriError:
            if redirect_uri is None or _sin_puerto(redirect_uri) not in {
                _sin_puerto(uri) for uri in self.redirect_uris or []
            } - {None}:
                raise
            return redirect_uri


def _sin_puerto(uri: AnyUrl) -> tuple[str, str, str] | None:
    """``(host, ruta, consulta)`` de un loopback http limpio; ``None`` si no lo es."""
    partes = urlsplit(str(uri))
    if partes.scheme != "http" or partes.hostname not in _LOOPBACK:
        return None
    if partes.fragment or partes.username or partes.password:
        return None
    return partes.hostname, partes.path, partes.query
