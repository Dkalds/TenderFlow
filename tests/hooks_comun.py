"""Lanzar los hooks de ``.claude/hooks`` como los lanza Claude Code, sin abrir procesos."""

from __future__ import annotations

import io
import json
import runpy
from pathlib import Path
from typing import Any, NamedTuple

import pytest

HOOKS = Path(__file__).resolve().parents[1] / ".claude/hooks"


class Salida(NamedTuple):
    codigo: int
    stdout: str
    stderr: str


def cargar(nombre: str, run_name: str = "hook") -> dict[str, Any]:
    return runpy.run_path(str(HOOKS / nombre), run_name=run_name)


def lanzar(monkeypatch: pytest.MonkeyPatch, nombre: str, entrada: object) -> Salida:
    """El hook con ``entrada`` por stdin: un payload, o un ``str`` tal cual."""
    stdout = io.StringIO()
    # cp1252 como en Windows: el hook que escribe acentos tiene que pasarlo a UTF-8.
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    texto = entrada if isinstance(entrada, str) else json.dumps(entrada)
    monkeypatch.setattr("sys.stdin", io.StringIO(texto))
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stderr", stderr)
    codigo: Any = 0
    try:
        # Por su entrada real: sin el `if __name__ == "__main__"` el hook no bloquea nada.
        cargar(nombre, "__main__")
    except SystemExit as salida:
        codigo = salida.code
    stderr.flush()
    return Salida(int(codigo or 0), stdout.getvalue(), stderr.buffer.getvalue().decode("utf-8"))  # type: ignore[attr-defined]  # es el BytesIO de arriba


def uso(nombre: str, **entrada: str) -> dict[str, Any]:
    """La línea del transcript con una llamada a la herramienta ``nombre``."""
    bloque = {"type": "tool_use", "name": nombre, "input": entrada}
    return {"type": "assistant", "message": {"content": [bloque]}}


def escribir_transcript(ruta: Path, lineas: list[Any]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lineas), encoding="utf-8"
    )
