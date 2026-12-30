"""Lo que comparten los gates y los generadores de docs. Solo biblioteca estándar."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def ficheros_py(*rutas: str) -> list[str]:
    """Los ``.py`` del repo bajo ``rutas`` (paquetes o patrones de git), ordenados.

    Se pregunta a git (y no a un ``Path.rglob``) porque lo ignorado —``.venv``,
    artefactos, cachés— no es código del proyecto. ``--others
    --exclude-standard`` suma los ficheros nuevos aún sin ``git add``: un módulo
    recién creado tiene que pasar el gate antes de su primer commit, no después.
    """
    git = shutil.which("git")
    if git is None:  # pragma: no cover - CI y pre-commit siempre lo tienen
        raise RuntimeError("Este gate necesita git en el PATH para enumerar el repo.")
    # argv fijo, sin shell y sin ninguna entrada del usuario.
    salida = subprocess.run(
        [git, "ls-files", "--cached", "--others", "--exclude-standard", "--", *rutas],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Un conjunto: en mitad de un merge git lista cada fichero en conflicto tres veces.
    return sorted({r for r in salida.splitlines() if r.endswith(".py") and (RAIZ / r).is_file()})


def reemplaza_bloque(doc: Path, marcas: tuple[str, str], bloque: str) -> tuple[str, str]:
    """``(texto actual, texto con ``bloque`` entre ``marcas``)`` de ``doc``."""
    actual = doc.read_text(encoding="utf-8")
    inicio, fin = (actual.find(marca) for marca in marcas)
    if inicio == -1 or fin == -1:
        raise SystemExit(f"{doc}: faltan los delimitadores {marcas[0]!r} y {marcas[1]!r}.")
    return actual, actual[:inicio] + bloque + actual[fin + len(marcas[1]) :]


def publica_bloque(doc: Path, marcas: tuple[str, str], bloque: str, script: str) -> int:
    """Reescribe el bloque generado de ``doc``; con ``--check`` solo dice si está al día."""
    actual, esperado = reemplaza_bloque(doc, marcas, bloque)
    ruta = doc.relative_to(RAIZ)
    if actual == esperado:
        print(f"OK: {ruta} está al día.")
        return 0
    if "--check" in sys.argv:
        print(
            f"ERROR: {ruta} no dice lo que genera el código. Regenerá con: python scripts/{script}",
            file=sys.stderr,
        )
        return 1
    doc.write_text(esperado, encoding="utf-8", newline="\n")
    print(f"Actualizado {ruta}.")
    return 0
