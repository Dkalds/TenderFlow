"""PreToolUse(Bash): un commit no lleva a Claude como coautor.

`attribution` en `.claude/settings.json` solo quita la firma que añade el cliente;
la que escribe el agente en el mensaje llega igual, y el squash la copia a `master`.
Bloquea (exit 2) el `git commit` cuyo mensaje la trae, esté en el comando o en el
fichero de `-F`.
"""

import io
import json
import pathlib
import re
import sys

# Como `_ENTREGA` en pretooluse_bash_revision_visual.py: un comando de la línea, no una cita.
_COMMIT = re.compile(
    r"(?:^|[;|&(]|\b(?:then|else|do|time)\b)\s*(?:env\b[^\n;|&]*?\s)?"
    r"""(?:\w+=(?:"[^"]*"|'[^']*'|\S+)\s+)*+git\b[^\n;|&]*\scommit\b""",
    re.MULTILINE,
)
# Solo como línea propia (o como `-m` propio): citada en mitad de una frase es texto.
# shortcut: mira el comando entero, no solo el mensaje; separarlos si bloquea commits sin firma.
_FIRMA = re.compile(
    r"""(?:^|["']|\\n)[ \t]*"""
    r"(?:co-authored-by[:=][^\n]*(?:claude|anthropic)|[^a-z\n]*generated (?:by|with) \[?claude code)",
    re.IGNORECASE | re.MULTILINE,
)
_FICHERO = re.compile(r"""\s(?:-\w*F|--file)[ =]?["']?([^\s"']+)""")


def firmado(comando: str, cwd: str) -> bool:
    if not _COMMIT.search(comando):
        return False
    textos = [comando]
    for nombre in _FICHERO.findall(comando):
        ruta = pathlib.Path(cwd) / nombre
        if ruta.is_file():
            textos.append(ruta.read_text(encoding="utf-8", errors="replace"))
    return any(_FIRMA.search(texto) for texto in textos)


def main() -> None:
    try:
        d = json.load(sys.stdin)
        comando = str((d.get("tool_input") or {}).get("command") or "")
        bloquear = firmado(comando, str(d.get("cwd") or ""))
    except Exception:
        return
    if not bloquear:
        return
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")  # en Windows sería cp1252 y rompe los acentos
    print(
        "Commit bloqueado: el mensaje firma como Claude (`Co-Authored-By` o «Generated with "
        "Claude Code») y en este repo los commits no llevan esa firma. Quitá esa línea y "
        "repetí el commit.",
        file=sys.stderr,
    )
    sys.exit(2)


if __name__ == "__main__":
    main()
