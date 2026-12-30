#!/usr/bin/env python3
"""Reglas de un PR que nadie va a revisar a mano: migraciones, tamaño y revisión.

* **Migraciones append-only** (AGENTS.md §3.3): una revisión que ya está en la base
  no se edita, se renombra ni se borra. La base de datos ya la aplicó.
* **Tamaño**: más de ``TOPE`` líneas de código añadidas exigen una línea
  ``Tamaño: <motivo>`` en la descripción. Lo normal es partir el PR.
* **Revisión**: si el PR toca código, la descripción lleva una sección
  ``## Revisión`` con quién lo revisó, qué encontró y qué se hizo con ello.

Las dos últimas miran la descripción, así que solo corren con ``--pr``
(``.github/workflows/pr-title.yml``, que la pasa por ``PR_BODY``). Sin él, que es
como corre en ``make gates``, comprueba las migraciones.

Uso::

    python scripts/check_pr.py                  # contra origin/master
    python scripts/check_pr.py --base <ref> --pr
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess  # nosec B404 -- argv fijo de git, sin shell
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_VERSIONES = "db/alembic/versions/"

#: Entre el p90 (721) y el p95 (2.602) de los 179 PR de diciembre de 2026.
TOPE = 1500
_CODIGO = (".py", ".ts", ".tsx", ".css", ".sql", ".yml", ".sh")
_NO_CUENTA = re.compile(
    r"^(tests/|web/e2e/|web/src/generated/|\.claude/skills/)|\.test\.tsx?$|/__tests__/"
)
_SECCION = re.compile(r"^#{2,3} +Revisión[^\n]*\n(.*?)(?=^#{1,3} |\Z)", re.M | re.S)
_MOTIVO = re.compile(r"^\W*Tamaño:\W*\S.{9,}$", re.M)


def _git(root: Path, *args: str) -> str | None:
    proceso = subprocess.run(  # nosec B603 B607 -- argv fijo, git del PATH
        ["git", *args],  # noqa: S607 -- git del PATH, como el resto de gates
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return proceso.stdout if proceso.returncode == 0 else None


def migraciones_tocadas(root: Path, base: str) -> list[str] | None:
    """Revisiones de ``base`` que el cambio edita o quita. ``None`` si git no puede."""
    punto = _git(root, "merge-base", base, "HEAD")
    if punto is None:
        return None
    # Contra el árbol de trabajo, no contra HEAD: en local avisa antes del commit.
    salida = _git(
        root, "diff", "--name-only", "--no-renames", "--diff-filter=MDT", punto.strip(),
        "--", f"{_VERSIONES}*.py",
    )  # fmt: skip
    return None if salida is None else salida.split()


def lineas_de_codigo(numstat: str) -> int:
    """Líneas añadidas en ficheros de código, sin tests, generados ni skills."""
    total = 0
    for fila in numstat.splitlines():
        anadidas, _, fichero = fila.split("\t", 2)
        if anadidas != "-" and fichero.endswith(_CODIGO) and not _NO_CUENTA.search(fichero):
            total += int(anadidas)
    return total


def fallos_de_la_descripcion(cuerpo: str, codigo: int) -> list[str]:
    # Un comentario HTML es la instrucción de la plantilla, no una respuesta.
    cuerpo = re.sub(r"<!--.*?-->", "", cuerpo.replace("\r\n", "\n"), flags=re.S)
    fallos = []
    if codigo > TOPE and not _MOTIVO.search(cuerpo):
        fallos.append(
            f"añade {codigo} líneas de código (tope {TOPE}): partilo, o decí por qué no se "
            "puede con una línea `Tamaño: <motivo>` en la descripción."
        )
    seccion = _SECCION.search(cuerpo)
    if codigo and (seccion is None or len(seccion[1].strip()) < 40):
        fallos.append(
            "falta la sección `## Revisión` en la descripción: quién revisó el diff (el "
            "subagente `revisor`), qué encontró y qué se hizo con cada hallazgo."
        )
    return fallos


def main(argv: list[str] | None = None, root: Path = _ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/master")
    parser.add_argument("--pr", action="store_true", help="mira también PR_BODY y el tamaño")
    args = parser.parse_args(argv)

    tocadas = migraciones_tocadas(root, args.base)
    if tocadas is None:
        print(f"No hay `{args.base}` con el que comparar.", file=sys.stderr)
        # En CI eso es un fallo de configuración; en un checkout sin remoto, no.
        return 1 if args.pr else 0
    fallos = [
        f"`{f}` ya está en `{args.base}`: una migración integrada no se cambia ni se borra "
        "(AGENTS.md §3.3). Creá una revisión nueva."
        for f in tocadas
    ]
    if args.pr:
        numstat = _git(root, "diff", "--numstat", "--no-renames", f"{args.base}...HEAD") or ""
        fallos += fallos_de_la_descripcion(os.environ.get("PR_BODY", ""), lineas_de_codigo(numstat))
    for fallo in fallos:
        print(fallo)
    if not fallos:
        print("PR en regla." if args.pr else "Migraciones integradas intactas.")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
