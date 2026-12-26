#!/usr/bin/env python3
"""No migrar con una pasada del plano de datos a medias (ADR-041 y ADR-042).

Con una migración pendiente, el plano de datos corre el último commit compatible
con la BD: una pasada de hasta 165 min puede estar escribiendo con código viejo.
Migrar entonces la deja escribiendo sobre el esquema nuevo con el preflight ya
pasado. Ningún grupo de ``concurrency`` lo cubre: ``migrate.yml`` no puede estar
en el de cada pasada a la vez.

Lo llama ``migrate.yml`` justo antes de ``alembic upgrade``:

- lanzado a mano (``--minutos 0``) falla al momento y dice a qué pasada esperar;
- desde ``entrega.yml`` espera un hueco hasta ``--minutos``. Con ``--commit``, si
  ese commit deja de ser la punta de master se retira sin error y escribe
  ``superada=true`` por stdout: la entrega del commit nuevo hará el trabajo.

Exit 0 si se puede migrar o si la entrega quedó superada; 1 si no hubo hueco.
Usa ``gh`` (``GH_TOKEN`` con ``actions: read``) y ``git``, los del runner.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from observability.acciones_github import anotar  # noqa: E402

#: Los workflows que escriben en la BD de producción.
PLANO_DE_DATOS = (
    "scrape-daily.yml",
    "scrape-bulk.yml",
    "operaciones-datos.yml",
    "ml-scoring.yml",
    "pliegos.yml",
)

_PAUSA_SEGUNDOS = 60.0


def _salida(*orden: str) -> str:
    return subprocess.run(orden, capture_output=True, text=True, check=True, timeout=60).stdout


def punta_de_master() -> str:
    """El commit al que apunta ``master`` ahora mismo en el remoto."""
    return _salida("git", "ls-remote", "origin", "refs/heads/master").split()[0]


def pasadas_en_curso(repo: str) -> list[str]:
    """Pasadas sin terminar: en curso, en cola o retenidas por ``concurrency``.

    Se pide la lista sin filtrar por estado porque una pasada que espera su grupo
    está en ``pending``, no en ``queued``.
    """
    en_curso = []
    for workflow in PLANO_DE_DATOS:
        ruta = f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=20"
        runs = json.loads(_salida("gh", "api", ruta))["workflow_runs"]
        en_curso += [
            f"{r['name']} ({r['status']}): {r['html_url']}"
            for r in runs
            if r["status"] != "completed"
        ]
    return en_curso


def esperar(
    minutos: float,
    *,
    listar: Callable[[], list[str]],
    superada: Callable[[], bool],
    dormir: Callable[[float], None] = time.sleep,
    reloj: Callable[[], float] = time.monotonic,
) -> str:
    """``libre``, ``superada`` u ``ocupada`` (se acabó el plazo)."""
    limite = reloj() + minutos * 60
    while True:
        try:
            if superada():
                return "superada"
            pasadas = listar()
        except subprocess.SubprocessError as exc:
            # Un fallo de red no puede dar por libre el plano de datos.
            pasadas = [f"no se pudo consultar GitHub ({type(exc).__name__})"]
        if not pasadas:
            return "libre"
        print("En curso:\n  " + "\n  ".join(pasadas), file=sys.stderr, flush=True)
        if reloj() + _PAUSA_SEGUNDOS > limite:
            return "ocupada"
        dormir(_PAUSA_SEGUNDOS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--minutos", type=float, default=0.0, help="cuánto esperar un hueco")
    parser.add_argument("--commit", default="", help="retirarse si deja de ser la punta de master")
    args = parser.parse_args(argv)

    repo = os.environ["GITHUB_REPOSITORY"]
    resultado = esperar(
        args.minutos,
        listar=lambda: pasadas_en_curso(repo),
        superada=lambda: bool(args.commit) and punta_de_master() != args.commit,
    )
    if resultado == "superada":
        anotar("notice", "Entrega superada", f"{args.commit[:12]} ya no es la punta de master.")
        print("superada=true")
        return 0
    if resultado == "ocupada":
        anotar(
            "error",
            "Plano de datos en curso",
            "Hay pasadas que escriben en la BD en curso o en cola (arriba en el log). Relanzá "
            "cuando terminen: migrar a mitad las dejaría escribiendo con código viejo sobre el "
            "esquema nuevo.",
        )
        return 1
    print("Sin pasadas del plano de datos en curso.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
