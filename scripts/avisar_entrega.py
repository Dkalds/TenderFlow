#!/usr/bin/env python3
"""Correo cuando la entrega automática se para o falla (``entrega.yml``, ADR-042).

Recibe en ``RESULTADOS`` el contexto ``needs`` de Actions (``toJSON(needs)``) y
cuenta en qué estado quedó producción y qué toca hacer. Sale por
``observability.alerts.notify``, el mismo camino que ``security.yml``; sin
``ALERT_*`` configurado queda la anotación y el run en rojo.

Mientras una entrega siga parada por lo mismo, cada push deja su run en rojo pero
solo el primero manda correo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from observability.acciones_github import anotar  # noqa: E402
from scripts import entregas  # noqa: E402
from scripts.plan_entrega import COMANDOS  # noqa: E402


def ya_avisado(repo: str, run_id: int, motivo: str) -> bool:
    """Si la entrega anterior ya se paró por ``motivo``.

    El motivo se lee de la anotación que deja el job del plan: un run no publica
    sus ``outputs``. Las entregas que no hicieron nada no cuentan como anterior.
    """
    for run in entregas.runs(repo, "entrega.yml"):
        if run["id"] == run_id or run["status"] != "completed" or run["conclusion"] == "skipped":
            continue
        jobs = entregas.jobs(repo, run["id"])
        if entregas.job_que_desplego(jobs):
            return False
        for job in jobs:
            if job["name"] == entregas.JOB_PLAN and job["conclusion"] == "failure":
                ruta = f"repos/{repo}/check-runs/{job['id']}/annotations?per_page=100"
                textos = [
                    a["message"] or "" for a in json.loads(entregas.salida("gh", "api", ruta))
                ]
                return any(" ".join(motivo.split()) in " ".join(t.split()) for t in textos)
    return False


def redactar(needs: Mapping[str, Any]) -> tuple[str, str]:
    """``(título, cuerpo)`` según hasta dónde llegó la cadena."""

    def resultado(job: str) -> str:
        return str(needs.get(job, {}).get("result", "skipped"))

    def output(job: str, nombre: str) -> str:
        return str((needs.get(job, {}).get("outputs") or {}).get(nombre, ""))

    if resultado("pedir_web") not in ("success", "skipped"):
        sin_web = (
            "Vercel no aceptó construir la web, que sigue en la versión anterior. La entrega "
            "siguiente la vuelve a pedir. Si se repite, mirá en el run qué contestó: el cupo "
            "diario de despliegues, o un hook que falta o ya no construye (secret "
            "VERCEL_DEPLOY_HOOK_URL)."
        )
        resto = {job: datos for job, datos in needs.items() if job != "pedir_web"}
        if all(resultado(job) in ("success", "skipped") for job in resto):
            return (
                "Entrega: Vercel no aceptó construir la web",
                f"La API está bien. {sin_web} «Re-run failed jobs» la pide ahora.",
            )
        titulo, cuerpo = redactar(resto)
        return titulo, f"{cuerpo}\n\nAdemás, {sin_web}"
    plan = needs.get("plan", {}).get("outputs") or {}
    if plan.get("accion") == "parar":
        return (
            "Entrega parada: hace falta una persona",
            f"{plan.get('motivo')}.\n\nNo se migró ni se desplegó nada; la API sigue como "
            f"estaba. Revisá el motivo y lanzá:\n\n{COMANDOS}\n\nMientras el motivo sea este no "
            "llega otro correo: los siguientes push solo dejan el run en rojo.",
        )
    if resultado("plan") != "success":
        return (
            "Entrega: no se pudo planificar",
            "El job «plan» falló antes de decidir. No se migró ni se desplegó nada.",
        )
    migrada = output("migrar", "migrada") == "true"
    # Con `grants-mcp` no había nada que migrar: se despliega aunque fallen los permisos.
    solo_permisos = plan.get("modo_bd") == "grants-mcp"
    if resultado("migrar") not in ("success", "skipped") and not migrada and not solo_permisos:
        return (
            "Entrega: falló la migración",
            "La API sigue en la versión anterior. Mirá en el run si fue el ensayo en una copia "
            "(entonces producción no cambió), la espera de un hueco entre pasadas, `alembic "
            "upgrade` o los permisos de los roles. Para reintentar: «Re-run failed jobs» en el "
            "run.",
        )
    if output("desplegar", "api_verificada") == "true" and resultado("desplegar") == "success":
        return (
            "Entrega hecha, pero falló un paso en la base de datos",
            "La API sirve la versión nueva y no queda ninguna migración pendiente. Mirá en el job "
            "«Migrar» qué falló; si fueron los permisos de un rol: `gh workflow run migrate.yml "
            "-f mode=grants-mcp`.",
        )
    if output("volver", "retirada") == "true":
        return (
            "Entrega fallida: la vuelta atrás se dejó a quien desplegó a mano",
            "La versión nueva no pasó la verificación. No se volvió atrás porque alguien lanzó "
            "deploy.yml después de empezar esta entrega: mirá qué dejó sirviendo ese run.",
        )
    if resultado("volver") == "success" and output("desplegar", "servida") != "true":
        # La API nunca dejó `anterior`, así que comprobar que lo sirve no prueba nada.
        return (
            "Entrega fallida: la versión nueva no llegó a servir",
            f"La API sigue en {str(plan.get('anterior'))[:12]} y se volvió a pedir ese commit a "
            "Render, pero el build de la versión nueva puede seguir en marcha y entrar después. "
            "Comprobá en Render → tenderflow-api → Events que el último deploy activo es el "
            "del commit anterior.",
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
    if output("desplegar", "api_verificada") == "true" or resultado("web") != "skipped":
        return (
            "Entrega: la API está bien, falló un paso posterior",
            "La API sirve lo que debe. El run dice qué falló:\n\n"
            "- El MCP: mirá Render → tenderflow-mcp → Events y lanzá `gh workflow run "
            "deploy.yml`. «Re-run failed jobs» no lo reintenta.\n"
            "- «Dar paso a la web»: «Re-run failed jobs», o «Force Promote» en Vercel. Sin esa "
            "marca Vercel no publica la web de este commit.",
        )
    return (
        "Entrega: el deploy no se verificó y no se volvió atrás",
        "No se volvió al commit anterior porque el smoke ya fallaba antes de desplegar, porque "
        "el deploy no llegó a lanzarse, o porque no hay un commit anterior compatible con el "
        "esquema. El run dice cuál de ellas.",
    )


def main() -> int:
    from observability.alerts import AlertLevel, notify

    needs = json.loads(os.environ["RESULTADOS"])
    titulo, cuerpo = redactar(needs)
    url = os.environ.get("RUN_URL", "")
    commit = os.environ.get("COMMIT_SHA", "")
    anotar("error", titulo, cuerpo)
    plan = needs.get("plan", {}).get("outputs") or {}
    if plan.get("accion") == "parar":
        try:
            repo, run_id = os.environ["GITHUB_REPOSITORY"], int(os.environ["GITHUB_RUN_ID"])
            repetido = ya_avisado(repo, run_id, str(plan.get("motivo")))
        except (subprocess.SubprocessError, ValueError, KeyError) as exc:
            # Un correo de más es mejor que una parada que nadie ve.
            anotar("warning", "No se sabe si ya se avisó", type(exc).__name__)
            repetido = False
        if repetido:
            anotar("notice", "Sin correo", "La entrega anterior ya se paró y avisó por esto.")
            return 0
    notify(AlertLevel.ERROR, titulo, body=f"{cuerpo}\n\nCommit: {commit}\nRun: {url}", run_url=url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
