#!/usr/bin/env python3
"""Qué partes de ``ci.yml`` hacen falta para este commit.

En un PR, las que su diff puede romper, salvo el fuzzing, que solo corre si toca la
API, su esquema o sus dependencias. En un push a ``master``, las que la CI de un
PR no haya pasado ya sobre este mismo árbol: así todo commit de ``master`` queda
probado entero, aquí o en su PR, antes de que la entrega lo despliegue (ADR-042).

stdout, para ``$GITHUB_OUTPUT``: ``base``, ``web``, ``api`` y ``docker`` con ``true``
o ``false``, y en un PR ``prueba``, el nombre del artefacto que deja constancia de lo
probado. Ante la duda, ``true``; y ``ci.yml`` solo se salta algo con un ``false``
escrito, así que si este script falla corre todo.

    python3 scripts/alcance_ci.py pr      # sobre el commit de fusión del PR
    python3 scripts/alcance_ci.py push    # necesita GH_TOKEN y GITHUB_REPOSITORY

Solo biblioteca estándar y sin sintaxis nueva: corre con el Python del runner.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess  # nosec B404 -- argv fijo de git y gh, sin shell
import sys
from collections.abc import Callable, Iterable
from typing import Any

_CI = ".github/workflows/ci.yml"
#: Lo que leen los tests y el build de ``web/``. Los E2E no dependen de esto: corren siempre.
WEB = ("web/", "api/openapi.json", "scripts/check_bundle_budget.py", ".editorconfig", _CI)
#: Lo que cambia la imagen además del código. Que el código arranque con el lockfile
#: de cada variante lo comprueba el job aunque no se construya la imagen.
DOCKER = (
    "docker/",
    "requirements",
    "pyproject.toml",
    ".dockerignore",
    ".python-version",
    ".trivyignore",
    "scripts/descargar_modelo_embeddings.py",
    _CI,
)
#: Lo que fuzzea un PR. No es todo lo que puede dar un 5xx: el de un cambio en otro
#: paquete que use la API (``db/``, ``services/``…) lo ve ``master``, antes de la entrega.
#: A cambio, menos cola en cada PR.
API = (
    "api/",
    "shared/",
    "db/alembic/",
    "requirements.txt",
    "scripts/fuzz_api_contract.py",
    "scripts/seed_dev.py",
    _CI,
)


def alcance_pr(rutas: Iterable[str]) -> dict[str, bool]:
    rutas = list(rutas)
    return {
        "base": True,
        "web": any(r.startswith(WEB) for r in rutas),
        "api": any(r.startswith(API) for r in rutas),
        "docker": any(r.startswith(DOCKER) for r in rutas),
    }


def nombre_prueba(arbol: str, *, web: bool, api: bool) -> str:
    return f"arbol-{arbol}" + "-web" * web + "-api" * api


def alcance_push(arbol: str, consulta: Callable[[str], Any]) -> dict[str, bool]:
    """La imagen se construye siempre: el PR solo lo hace si cambia algo de ``DOCKER``."""
    # La prueba más completa primero.
    for web, api in itertools.product((True, False), repeat=2):
        nombre = nombre_prueba(arbol, web=web, api=api)
        for artefacto in consulta(f"actions/artifacts?name={nombre}")["artifacts"]:
            origen = artefacto["workflow_run"]
            # Un fork puede subir un artefacto con el nombre que quiera.
            if origen["head_repository_id"] != origen["repository_id"]:
                continue
            run = consulta(f"actions/runs/{origen['id']}")
            if (run["event"], run["conclusion"]) == ("pull_request", "success") and run[
                "path"
            ].startswith(_CI):
                return {"base": False, "web": not web, "api": not api, "docker": True}
    return {"base": True, "web": True, "api": True, "docker": True}


def _salida(*argv: str) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout  # nosec B603


def _gh(ruta: str) -> Any:  # Any: JSON de la API de GitHub
    return json.loads(_salida("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{ruta}"))


def main(evento: str) -> None:
    arbol = _salida("git", "rev-parse", "HEAD^{tree}").strip()
    if evento == "pr":
        # HEAD es la fusión del PR con la base, y su primer padre, la base.
        diff = _salida("git", "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD")
        alcance = alcance_pr(r for r in diff.split("\0") if r)
        print(f"prueba={nombre_prueba(arbol, web=alcance['web'], api=alcance['api'])}")
    else:
        alcance = alcance_push(arbol, _gh)
    for parte, hace_falta in alcance.items():
        print(f"{parte}={str(hace_falta).lower()}")


if __name__ == "__main__":
    main(sys.argv[1])
