#!/usr/bin/env python3
"""Correo cuando la entrega automática se para o falla (``entrega.yml``, ADR-042).

Recibe en ``RESULTADOS`` el contexto ``needs`` de Actions (``toJSON(needs)``) y
cuenta en qué estado quedó producción y qué toca hacer. Sale por
``observability.alerts.notify``, el mismo camino que ``security.yml``; sin
``ALERT_*`` configurado queda la anotación y el run en rojo.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from observability.acciones_github import anotar  # noqa: E402
from scripts.plan_entrega import COMANDOS  # noqa: E402


def redactar(needs: Mapping[str, Any]) -> tuple[str, str]:
    """``(título, cuerpo)`` según hasta dónde llegó la cadena."""

    def resultado(job: str) -> str:
        return str(needs.get(job, {}).get("result", "skipped"))

    plan = needs.get("plan", {}).get("outputs") or {}
    if plan.get("accion") == "parar":
        return (
            "Entrega parada: hace falta una persona",
            f"{plan.get('motivo')}.\n\nNo se migró ni se desplegó nada; la API sigue como "
            f"estaba. Revisá la migración y lanzá:\n\n{COMANDOS}",
        )
    if resultado("plan") != "success":
        return (
            "Entrega: no se pudo planificar",
            "El job «plan» falló antes de decidir. No se migró ni se desplegó nada.",
        )
    if resultado("migrar") not in ("success", "skipped"):
        return (
            "Entrega: falló la migración",
            "La API sigue en la versión anterior. Mirá en el run si fue la espera de un hueco "
            "entre pasadas, `alembic upgrade` o los permisos del MCP. Para reintentar: "
            "«Re-run failed jobs» en el run.",
        )
    if resultado("volver") == "success":
        return (
            "Entrega deshecha: la API volvió al commit anterior",
            "La versión nueva no pasó la verificación. La API sirve otra vez el commit "
            f"{str(plan.get('anterior'))[:12]}, comprobado. Si había migraciones, siguen "
            "aplicadas: `smoke.yml` dará «ahead» hasta que un arreglo llegue a master.",
        )
    if resultado("volver") != "skipped":
        return (
            "URGENTE: falló el deploy y también la vuelta atrás",
            "Ni la versión nueva ni la anterior pasaron la verificación. Mirá Render → "
            "tenderflow-api → Events y docs/runbooks/disaster-recovery.md.",
        )
    return (
        "Entrega: el deploy no se verificó y no se volvió atrás",
        "No se volvió al commit anterior porque la API ya había pasado su verificación (falló "
        "solo el MCP), porque el smoke ya fallaba antes de desplegar, porque el deploy no llegó "
        "a lanzarse, o porque no hay un commit anterior compatible con el esquema. El run dice "
        "cuál de ellas.",
    )


def main() -> int:
    from observability.alerts import AlertLevel, notify

    titulo, cuerpo = redactar(json.loads(os.environ["RESULTADOS"]))
    url = os.environ.get("RUN_URL", "")
    commit = os.environ.get("COMMIT_SHA", "")
    anotar("error", titulo, cuerpo)
    notify(AlertLevel.ERROR, titulo, body=f"{cuerpo}\n\nCommit: {commit}\nRun: {url}", run_url=url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
