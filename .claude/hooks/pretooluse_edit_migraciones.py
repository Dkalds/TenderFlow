"""PreToolUse(Edit|Write|MultiEdit): una migración ya integrada no se edita.

AGENTS.md §3.3: la base de datos ya la aplicó, así que cambiarla deja el esquema
real distinto del que describe el repo sin que nada avise. Bloquea (exit 2) solo
si el fichero existe en `origin/master`: una revisión de la rama en curso se
puede seguir editando. Si git no responde o falta esa referencia, deja pasar.
"""

import io
import json
import pathlib
import subprocess
import sys


def integrada(ruta: pathlib.Path) -> bool:
    if ruta.suffix != ".py" or ruta.parent.parts[-3:] != ("db", "alembic", "versions"):
        return False
    proc = subprocess.run(
        ["git", "cat-file", "-e", f"origin/master:./{ruta.name}"],  # noqa: S607 -- git del PATH
        cwd=ruta.parent,
        capture_output=True,
        timeout=5,
        check=False,
    )
    return proc.returncode == 0


def main() -> None:
    try:
        d = json.load(sys.stdin)
        fp = str((d.get("tool_input") or {}).get("file_path") or "")
        ruta = pathlib.Path(str(d.get("cwd") or "")) / fp
        bloquear = bool(fp) and integrada(ruta)
    except Exception:
        return
    if not bloquear:
        return
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")  # en Windows sería cp1252 y rompe los acentos
    print(
        f"Edición bloqueada: `{ruta.name}` ya está en origin/master y las migraciones son "
        "append-only (AGENTS.md §3.3). Creá una revisión nueva de Alembic, con el OK del "
        "usuario (§6).",
        file=sys.stderr,
    )
    sys.exit(2)


if __name__ == "__main__":
    main()
