#!/usr/bin/env python3
"""No migrar con una pasada del plano de datos a medias (ADR-041 y ADR-042).

Con una migración pendiente, el plano de datos corre el último commit compatible
con la BD: una pasada de hasta 190 min puede estar escribiendo con código viejo.
Migrar entonces la deja escribiendo sobre el esquema nuevo con el preflight ya
pasado. Ningún grupo de ``concurrency`` lo cubre: ``migrate.yml`` no puede estar
en el de cada pasada a la vez.

Lo llama ``migrate.yml`` justo antes de ``alembic upgrade``:

- lanzado a mano (``--minutos 0``) falla al momento y dice a qué pasada esperar;
- desde ``entrega.yml`` espera un hueco hasta ``--minutos``. Con ``--commit`` y
  ``--desde``, si ese commit deja de ser la punta de master o alguien despliega a
  mano, se retira sin error y escribe ``superada=true`` por stdout.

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
from scripts.entregas import motivo_de_retirada, salida  # noqa: E402
from shared.github_actions import eventos_de  # noqa: E402

#: Los workflows que escriben en la BD de producción, y las copias (la mensual y la
#: mudanza), cuya transacción larga haría caducar el `lock_timeout` de la migración.
PLANO_DE_DATOS = (
    "scrape-daily.yml",
    "scrape-bulk.yml",
    "operaciones-datos.yml",
    "reprocesos.yml",
    "relectura-pscp.yml",
    "ml-scoring.yml",
    "pliegos.yml",
    "modelos-ia.yml",
    "nivel1.yml",
    "mantenimiento-mensual.yml",
    "mudar-region.yml",
)

# Cada vuelta hace unas veinte peticiones, y `github.token` admite mil por hora.
_PAUSA_SEGUNDOS = 120.0


def pasadas_en_curso(repo: str) -> list[str]:
    """Pasadas sin terminar: en curso, en cola o retenidas por ``concurrency``.

    Se pide la lista sin filtrar por estado porque una pasada que espera su grupo
    está en ``pending``, no en ``queued``.
    """
    en_curso = []
    for workflow in PLANO_DE_DATOS:
        for evento in eventos_de(workflow):
            ruta = f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=20&event={evento}"
            runs = json.loads(salida("gh", "api", ruta))["workflow_runs"]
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
    parser.add_argument("--desde", default="", help="cuándo se planeó la entrega (ISO 8601)")
    args = parser.parse_args(argv)

    repo = os.environ["GITHUB_REPOSITORY"]
    motivos: list[str] = []

    def superada() -> bool:
        if args.desde and (
            motivo := motivo_de_retirada(repo=repo, desde=args.desde, commit=args.commit)
        ):
            motivos.append(motivo)
        return bool(motivos)

    resultado = esperar(args.minutos, listar=lambda: pasadas_en_curso(repo), superada=superada)
    if resultado == "superada":
        anotar("warning", "Entrega retirada sin migrar", f"{motivos[-1]}.")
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
