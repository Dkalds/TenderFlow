"""Servicio de health check — conectividad de la base de datos y commit que corre."""

from __future__ import annotations

import os

from db.database import ping

# Render pone `RENDER_GIT_COMMIT` en cada servicio; `GIT_SHA` es para un despliegue
# fuera de Render. Un SHA no es un secreto.
VARIABLES_DE_COMMIT = ("RENDER_GIT_COMMIT", "GIT_SHA")


def commit_desplegado() -> str:
    """El commit del código que corre, o ``unknown`` si el entorno no lo dice.

    Lo publican la API y el servidor MCP: ``scripts/esperar_deploy.py`` sondea hasta
    que responde el commit que ``deploy.yml`` acaba de desplegar.
    """
    for nombre in VARIABLES_DE_COMMIT:
        if valor := os.environ.get(nombre, "").strip():
            return valor
    return "unknown"


def check_db() -> str:
    """Devuelve ``'ok'`` si la BD responde, ``'error'`` si no.

    El ``SELECT 1`` vive en ``db.connection.ping`` (ADR-022): aquí solo se
    traduce el booleano al vocabulario que espera el DTO de ``/health``.
    """
    return "ok" if ping() else "error"
