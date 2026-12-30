"""Arranque del servidor MCP: ``python -m mcp_server``.

En ``ENV=prod`` aborta si falta alguna variable obligatoria
(:func:`~mcp_server.servidor.validar_configuracion`); en desarrollo avisa y
arranca igual. Con el acceso de clientes encendido aborta también si el rol de
``DATABASE_URL`` se salta la RLS. Escucha en ``$PORT`` (Render lo fija; 8080 por defecto).
"""

from __future__ import annotations

import logging
import os

import uvicorn

from config import settings
from config.settings import mcp_clientes_enabled
from db.mcp_rol import rol_salta_rls
from mcp_server.servidor import crear_app, validar_configuracion
from observability import configure_logging
from observability.logging import get_logger
from observability.sentry import configure_sentry

log = get_logger("mcp_server")  # con `-m`, __name__ sería "__main__"

#: Logger del SDK que repite a INFO el texto de cada error de tool (puede traer
#: literales del SQL); el fallo ya queda en `mcp_tool` y en `mcp_audit_log`.
LOGGER_ERRORES_SDK = "mcp.server.mcpserver.server"


def main() -> None:
    configure_logging()
    configure_sentry(service="tenderflow-mcp")
    logging.getLogger(LOGGER_ERRORES_SDK).setLevel(logging.WARNING)
    faltan = validar_configuracion()
    if faltan:  # las que faltan y las mal formadas
        if settings.ENV == "prod":
            raise SystemExit("Configuración del MCP incompleta o inválida: " + ", ".join(faltan))
        log.warning("mcp_configuracion_incompleta", faltan=faltan)
    if settings.ENV == "prod" and not settings.TOTP_ENCRYPTION_KEY.get_secret_value().strip():
        log.warning(
            "mcp_totp_encryption_key_ausente",
            hint="Las cuentas con 2FA TOTP no podrán completar el login hasta configurar TOTP_ENCRYPTION_KEY.",
        )
    if mcp_clientes_enabled() and (rol := rol_salta_rls()):
        # Un cliente externo solo entra si la RLS por organización es una segunda
        # barrera de verdad; un rol con BYPASSRLS la ignora entera.
        aviso = f"MCP_CLIENTES_ENABLED con DATABASE_URL en el rol «{rol}», que se salta la RLS"
        if settings.ENV == "prod":
            raise SystemExit(f"{aviso}: usa tenderflow_mcp_app (docs/runbooks/mcp-interno.md).")
        log.warning("mcp_clientes_sin_rls", rol=rol)
    app = crear_app()
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104  # nosec B104 — contenedor: escucha en todas las interfaces
        port=int(os.environ.get("PORT", "8080")),
        # Sin la configuración de logging de uvicorn: sus logs van al handler
        # estructurado que acaba de instalar `configure_logging`.
        log_config=None,
        # Sin log de acceso: la línea de `/oauth/google/callback` llevaría `code` y
        # `state` en la query string. Las tools ya dejan su propio log `mcp_tool`.
        access_log=False,
    )


if __name__ == "__main__":
    main()
