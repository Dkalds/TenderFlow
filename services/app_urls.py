"""URLs absolutas del frontend, deducidas de la configuración existente.

No hay una variable de entorno «URL pública del sitio» validada al arrancar:
``FRONTEND_URL`` está en ``render.yaml`` y en ``.env.example``, pero no en
``config/settings.py``, y solo la lee el callback de OAuth. Así que se deduce de
lo que ya está declarado y validado —el primer origen
de ``CORS_ALLOWED_ORIGINS``, que es el sitio que puede hablar con esta API— y,
si está vacío, del origen del callback de OAuth.

Lo consumen los correos de producto (acceso concedido, digests de watchlist) y
el enlace de suscripción al calendario: sitios donde un enlace roto es peor que
ninguno, por eso las funciones devuelven ``None`` antes que inventar un host.
"""

from __future__ import annotations

from urllib.parse import urlencode, urlparse

from config import settings


def frontend_base_url() -> str | None:
    """Origen del frontend (``https://host``) sin barra final, o ``None``."""
    origenes = [o.strip().rstrip("/") for o in (settings.CORS_ALLOWED_ORIGINS or "").split(",")]
    for origen in origenes:
        if origen.startswith("http"):
            return origen

    partes = urlparse(settings.OAUTH_REDIRECT_URI or "")
    if partes.scheme and partes.netloc:
        # El valor por defecto del callback es el de desarrollo: un proceso de prod
        # sin configurar mandaría a los usuarios enlaces a su propia máquina.
        if partes.hostname in ("localhost", "127.0.0.1") and settings.ENV != "dev":
            return None
        return f"{partes.scheme}://{partes.netloc}"
    return None


def url_absoluta(path: str) -> str | None:
    """``path`` (con barra inicial) sobre el origen del frontend, o ``None``."""
    base = frontend_base_url()
    if base is None:
        return None
    return f"{base}{path if path.startswith('/') else '/' + path}"


def url_de_confirmar_baja(datos: dict[str, str | int]) -> str:
    """Página de la web que confirma una baja con los ``datos`` firmados del enlace.

    Sin origen conocido es relativa: el enlace del correo llega por la web.
    """
    ruta = f"/baja-correo?{urlencode(datos)}"
    return url_absoluta(ruta) or ruta
