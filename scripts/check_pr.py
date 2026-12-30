#!/usr/bin/env python3
"""Reglas de un PR que nadie va a revisar a mano: migraciones, tamaño y revisión.

* **Migraciones append-only** (AGENTS.md §3.3): una revisión que ya está en la base
  no se edita, se renombra ni se borra. La base de datos ya la aplicó.
* **Tamaño**: más de ``TOPE`` líneas de código añadidas exigen una línea
  ``Tamaño: <motivo>`` en la descripción. Lo normal es partir el PR.
* **Revisión**: si el PR toca código, la descripción lleva una sección
  ``## Revisión`` con quién lo revisó, qué encontró y qué se hizo con ello. No se le
  pide a un PR de Renovate que solo toque ficheros de versiones (ADR-047).
* **Migración a mano**: una migración nueva que no es aditiva para la entrega de
  todo lo que se integre después, hasta que alguien la aplique (ADR-042). El PR lo
  dice antes, con una línea ``Migración: <quién la aplica y cuándo>``.
* **Ampliar y contraer**: esa migración declara además cuál la preparó, y tiene que
  llevar 7 días en producción (``scripts/contraer_migracion.py``, ADR-047).

Todas menos la primera miran la descripción o los runs de Actions, así que solo corren con ``--pr``
(``.github/workflows/pr-title.yml``, que la pasa por ``PR_BODY``). Sin él, que es
como corre en ``make gates``, comprueba las migraciones integradas. Clasificar una
migración nueva necesita las dependencias de la API; lo demás, nada.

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
from collections.abc import Sequence
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_VERSIONES = "db/alembic/versions/"

#: Entre el p90 (721) y el p95 (2.602) de los 179 PR de diciembre de 2026.
TOPE = 1500
_CODIGO = (".py", ".ts", ".tsx", ".js", ".mjs", ".css", ".sql", ".yml", ".yaml", ".sh")
#: Cambian lo que se ejecuta, pero no cuentan para el tamaño: un lock son miles de líneas.
_CONFIGURACION = re.compile(
    r"(^|/)(Dockerfile[^/]*|Makefile|pyproject\.toml|package\.json|requirements[^/]*\.(in|txt))$"
)
_NO_CUENTA = re.compile(
    r"^(tests/|web/e2e/|web/src/generated/|\.claude/skills/)|\.test\.tsx?$|/__tests__/"
)
#: Lo que editan los gestores de ``enabledManagers`` en ``renovate.json``.
_DE_VERSIONES = re.compile(
    r"requirements(-[a-z]+)?\.(in|txt)|web/package(-lock)?\.json|\.pre-commit-config\.yaml"
    r"|\.github/(workflows/[^/]+|actions/[^/]+/action)\.yml"
    r"|docker/Dockerfile\.[a-z]+|docker-compose(\.override)?\.yml"
)
_SECCION = re.compile(r"^## +Revisión[^\n]*\n(.*?)(?=^#{1,2} |\Z)", re.M | re.S)


def _explica(cuerpo: str, campo: str) -> bool:
    """Si la descripción lleva una línea ``campo: <motivo>`` con algo escrito."""
    return re.search(rf"^[ \t>*_-]*{campo}[*_]*:[ \t*_]*\w.{{9,}}$", cuerpo, re.M) is not None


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


def migraciones_nuevas(root: Path, base: str) -> list[str]:
    salida = _git(
        root, "diff", "--name-only", "--no-renames", "--diff-filter=A", f"{base}...HEAD",
        "--", f"{_VERSIONES}*.py",
    )  # fmt: skip
    return (salida or "").split()


def migraciones_a_mano(root: Path, nuevas: Sequence[str]) -> list[str]:
    """Las que la entrega no aplicará sola, según el mismo clasificador que usa ella."""
    if not nuevas:
        return []
    # En otro proceso: importa la app, y ``make gates`` corre este fichero sin ``.venv``.
    proceso = subprocess.run(  # nosec B603 -- argv fijo, los ids salen de git
        [
            sys.executable, "scripts/clasificar_migracion.py",
            *(Path(n).stem.split("_")[0] for n in nuevas),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )  # fmt: skip
    if proceso.returncode == 0:
        return []
    a_mano = re.findall(r"^A MANO +(\S+)", proceso.stdout, re.M)
    # Sin veredicto no se da por aditiva.
    return a_mano or [f"{', '.join(nuevas)}, sin clasificar: {proceso.stderr.strip()[-300:]}"]


def migraciones_sin_preparar(root: Path, nuevas: Sequence[str], historial: str) -> list[str]:
    """Lo que le falta a una migración no aditiva para entrar (``contraer_migracion.py``)."""
    if not nuevas:
        return []
    proceso = subprocess.run(  # nosec B603 -- argv fijo, las rutas salen de git
        [
            sys.executable, "scripts/contraer_migracion.py", "juzgar",
            f"--historial={historial}", *nuevas,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )  # fmt: skip
    if proceso.returncode == 0:
        return []
    fallos = re.findall(r"^CONTRAER (.+)$", proceso.stdout, re.M)
    return fallos or [f"{', '.join(nuevas)}, sin comprobar: {proceso.stderr.strip()[-300:]}"]


def codigo_tocado(numstat: str) -> tuple[int, bool]:
    """Líneas de código añadidas, y si hay algo que revisar (borrar también cuenta).

    Los tests, lo generado y los skills quedan fuera de las dos cosas.
    """
    total, toca = 0, False
    for fila in numstat.splitlines():
        anadidas, _, fichero = fila.split("\t", 2)
        if _NO_CUENTA.search(fichero):
            continue
        if fichero.endswith(_CODIGO):
            toca = True
            total += 0 if anadidas == "-" else int(anadidas)
        elif _CONFIGURACION.search(fichero):
            toca = True
    return total, toca


def solo_sube_versiones(autor: str, commits: str, numstat: str) -> bool:
    """Si es un PR de Renovate, sin commits de nadie más, que solo toca donde se fijan versiones."""
    ficheros = [fila.split("\t", 2)[2] for fila in numstat.splitlines()]
    return {autor, *commits.splitlines()} == {"renovate[bot]"} and all(
        _DE_VERSIONES.fullmatch(f) for f in ficheros
    )


def fallos_de_la_descripcion(
    cuerpo: str, codigo: int, toca_codigo: bool, a_mano: Sequence[str] = ()
) -> list[str]:
    # Un comentario HTML es la instrucción de la plantilla, no una respuesta.
    cuerpo = re.sub(r"<!--.*?-->", "", cuerpo.replace("\r\n", "\n"), flags=re.S)
    fallos = []
    if a_mano and not _explica(cuerpo, "Migración"):
        fallos.append(
            f"la entrega no puede aplicar sola {'; '.join(a_mano)}. Al integrarlo se para, y con "
            "ella todo lo que se integre después. Hacela aditiva, o decí quién la aplica y cuándo "
            "con una línea `Migración: <motivo>` en la descripción."
        )
    if codigo > TOPE and not _explica(cuerpo, "Tamaño"):
        fallos.append(
            f"añade {codigo} líneas de código (tope {TOPE}): partilo, o decí por qué no se "
            "puede con una línea `Tamaño: <motivo>` en la descripción."
        )
    seccion = _SECCION.search(cuerpo)
    if toca_codigo and (seccion is None or len(seccion[1].strip()) < 40):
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
        nuevas = migraciones_nuevas(root, args.base)
        codigo, toca_codigo = codigo_tocado(numstat)
        # Sin merges: en CI, HEAD es el que GitHub hace con la base.
        commits = _git(root, "log", "--no-merges", "--format=%an", f"{args.base}..HEAD") or ""
        if solo_sube_versiones(os.environ.get("PR_AUTHOR", ""), commits, numstat):
            toca_codigo = False
        fallos += fallos_de_la_descripcion(
            os.environ.get("PR_BODY", ""),
            codigo,
            toca_codigo,
            migraciones_a_mano(root, nuevas),
        )
        fallos += migraciones_sin_preparar(
            root, nuevas, os.environ.get("HISTORIAL_DE_ENTREGAS", "")
        )
    for fallo in fallos:
        print(fallo)
    if not fallos:
        print("PR en regla." if args.pr else "Migraciones integradas intactas.")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
