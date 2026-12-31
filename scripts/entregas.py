#!/usr/bin/env python3
"""Qué se ha desplegado ya, y si lo que planeó una entrega sigue valiendo (ADR-042).

Dos preguntas que ``/health/ready`` no contesta:

- ``ultimo_intento``: el último commit que se mandó a Render y si pasó la
  verificación. Si es más nuevo que lo que sirve la API, alguien o algo volvió
  atrás, y el siguiente push no puede volver a desplegarlo sin más.
- ``motivo_de_retirada``: entre el plan y el deploy pueden pasar horas, esperando
  un hueco para migrar. Si mientras tanto alguien desplegó a mano, la entrega se
  retira en vez de desplegar encima.

``deploy.yml`` llama al CLI justo antes de desplegar; escribe ``retirada=true``
por stdout, para ``$GITHUB_OUTPUT``. La memoria son los runs de Actions, que se
leen con ``gh`` (``GH_TOKEN`` con ``actions: read``).

La variable ``ENTREGA_AUTOMATICA`` no se puede releer aquí: ``GITHUB_TOKEN`` no
tiene permiso sobre las variables del repo. Por eso el runbook pide, además de
apagarla, cancelar la entrega que esté en curso.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.esperar_deploy import leer, mismo_commit  # noqa: E402

#: Nombres de los workflows por los que se reconoce lo que hizo un run
#: (tests/test_unit_workflows_entrega.py comprueba que son esos).
JOB_PLAN = "Decidir qué se entrega"
JOB_VOLVER = "Volver al commit anterior"
PASO_DEPLOY = "Disparar deploy en Render"
PASO_SMOKE = "Chequeo sintético post-deploy"

#: ``run-name`` de deploy.yml: es donde un run a mano dice qué commit desplegó.
_TITULO_DEPLOY = re.compile(r"Deploy de ([0-9a-f]{40})( \(vuelta atrás\))?")

# shortcut: solo se miran los últimos 50 runs de cada workflow, paginar si algún
# día pasan más de 50 entregas sin desplegar nada.
_RUNS = 50

#: Un objeto JSON de la API de GitHub: solo se leen los campos que se nombran.
Objeto = dict[str, Any]


def _avisar(titulo: str, mensaje: str) -> None:
    # Aquí dentro: ese paquete trae dependencias, y «Reglas del PR» lee el historial
    # antes de instalar nada.
    from observability.acciones_github import anotar

    anotar("warning", titulo, mensaje)


def salida(*orden: str) -> str:
    return subprocess.run(orden, capture_output=True, text=True, check=True, timeout=60).stdout


def punta_de_master() -> str:
    """El commit al que apunta ``master`` ahora mismo en el remoto."""
    return salida("git", "ls-remote", "origin", "refs/heads/master").split()[0]


def commit_servido(base: str) -> str | None:
    """El commit que sirve la API, o ``None`` si no contesta o no lo dice."""
    try:
        _, payload = leer(base)
    except Exception as exc:  # caída o sin red: un deploy puede ser justo el arreglo
        _avisar("La API no contesta", f"No se sabe qué commit sirve: {exc}")
        return None
    commit = str(payload.get("commit", "")) if isinstance(payload, dict) else ""
    return commit if commit not in ("", "unknown") else None


#: El evento con el que cada workflow despliega. Se filtra en la petición: solo cuentan
#: los runs de ese evento.
_EVENTO = {"entrega.yml": "workflow_run", "deploy.yml": "workflow_dispatch"}


def runs(repo: str, workflow: str, filtro: str = "") -> list[Objeto]:
    """Los últimos runs con los que un workflow despliega, del más nuevo al más viejo."""
    consulta = f"per_page={_RUNS}&event={_EVENTO[workflow]}{filtro}"
    ruta = f"repos/{repo}/actions/workflows/{workflow}/runs?{consulta}"
    return list(json.loads(salida("gh", "api", ruta))["workflow_runs"])


def jobs(repo: str, run_id: int) -> list[Objeto]:
    ruta = f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
    return list(json.loads(salida("gh", "api", ruta))["jobs"])


def _pasos(job: Objeto) -> dict[str, str | None]:
    return {p["name"]: p["conclusion"] for p in job.get("steps") or ()}


def job_que_desplego(de_un_run: list[Objeto]) -> Objeto | None:
    """El job que mandó un commit nuevo a Render; la vuelta atrás no cuenta."""
    for job in de_un_run:
        if not job["name"].startswith(JOB_VOLVER) and _pasos(job).get(PASO_DEPLOY) == "success":
            return job
    return None


@dataclass(frozen=True, slots=True)
class Intento:
    """Un commit que Render aceptó desplegar."""

    commit: str
    #: No pasó la verificación. ``False``: la pasó, o alguien canceló el run.
    fallido: bool


def ultimo_intento(repo: str) -> Intento | None:
    """El último commit mandado a producción, por la entrega o a mano."""
    candidatos = runs(repo, "entrega.yml") + runs(repo, "deploy.yml")
    candidatos.sort(key=lambda r: str(r["run_started_at"]), reverse=True)
    for run in candidatos:
        if run["status"] != "completed" or run["conclusion"] == "skipped":
            continue
        titulo = _TITULO_DEPLOY.fullmatch(run["display_title"])
        if titulo and titulo[2]:
            continue  # una vuelta atrás a mano: lo que dejó sirviendo ya lo dice la API
        if job := job_que_desplego(jobs(repo, run["id"])):
            fallido = job["conclusion"] == "failure" and _pasos(job).get(PASO_SMOKE) != "success"
            return Intento(_commit_de(run), fallido)
    return None


def web_publicada(repo: str) -> str | None:
    """El commit de la última web en producción: Vercel lo apunta en GitHub al publicarla."""
    ruta = f"repos/{repo}/deployments"
    for web in json.loads(salida("gh", "api", f"{ruta}?environment=Production&per_page=10")):
        estados = json.loads(salida("gh", "api", f"{ruta}/{web['id']}/statuses"))
        if any(e["state"] == "success" for e in estados):
            return str(web["sha"])
    return None


def desplegado_a_mano(repo: str, desde: str) -> str | None:
    """URL de un ``deploy.yml`` lanzado a mano después de ``desde`` (ISO 8601)."""
    limite = datetime.fromisoformat(desde)
    for run in runs(repo, "deploy.yml"):
        if datetime.fromisoformat(run["created_at"]) >= limite:
            return str(run["html_url"])
    return None


def en_produccion_desde(repo: str, dias: int, ahora: datetime) -> list[str] | None:
    """Los commits que han servido en los últimos ``dias``, sin los de la entrega.

    El primero es el que ya servía entonces, con su smoke en verde; detrás, los
    que se desplegaron a mano después, que pueden ser una vuelta atrás. Los que
    lleva la entrega descienden de lo que servía y no hace falta nombrarlos.
    ``None`` si en los runs que se miran no aparece qué servía entonces.
    """
    limite = ahora - timedelta(days=dias)
    hasta = f"&created=%3C%3D{limite:%Y-%m-%dT%H:%M:%SZ}"
    previos = runs(repo, "entrega.yml", hasta) + runs(repo, "deploy.yml", hasta)
    previos.sort(key=lambda r: str(r["run_started_at"]), reverse=True)
    for run in previos:
        job = job_que_desplego(jobs(repo, run["id"]))
        if (
            job
            and _pasos(job).get(PASO_SMOKE) == "success"
            and datetime.fromisoformat(job["completed_at"]) <= limite
        ):
            posteriores = [
                r
                for r in runs(repo, "deploy.yml")
                if datetime.fromisoformat(r["created_at"]) > limite
            ]
            return [_commit_de(r) for r in (run, *posteriores)]
    return None


def _commit_de(run: Objeto) -> str:
    titulo = _TITULO_DEPLOY.fullmatch(run["display_title"])
    return titulo[1] if titulo else str(run["head_sha"])


def motivo_de_retirada(
    *, repo: str, desde: str, commit: str = "", servido: str = "", base: str = ""
) -> str | None:
    """Por qué ya no hay que desplegar lo que se planeó, o ``None`` si sigue valiendo.

    Sin ``commit`` no importa que master haya avanzado. Es el caso de una vuelta
    atrás (hay que volver igual) y el de una entrega que ya migró: la BD va por
    delante de lo que sirve la API, y la entrega siguiente puede tardar o no llegar.
    """
    if url := desplegado_a_mano(repo, desde):
        return f"alguien lanzó deploy.yml a mano después del plan ({url})"
    if commit and punta_de_master() != commit:
        return f"{commit[:12]} ya no es la punta de master"
    ahora = commit_servido(base) if servido else None
    if ahora and not mismo_commit(ahora, servido):
        return f"la API sirve {ahora[:12]} y el plan contaba con {servido[:12]}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--desde", required=True, help="cuándo se hizo el plan (ISO 8601)")
    parser.add_argument("--commit", default="", help="retirarse si no es la punta de master")
    parser.add_argument("--servido", default="", help="lo que servía la API según el plan")
    args = parser.parse_args(argv)

    motivo = motivo_de_retirada(
        repo=os.environ["GITHUB_REPOSITORY"],
        desde=args.desde,
        commit=args.commit,
        servido=args.servido,
        base=os.environ.get("SMOKE_BASE_URL", ""),
    )
    if motivo:
        _avisar("Entrega retirada sin desplegar", f"{motivo}.")
        print("retirada=true")
    return 0


if __name__ == "__main__":
    sys.exit(main())
