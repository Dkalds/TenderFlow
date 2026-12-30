"""Guardarraíl: una dependencia-factoría en `Depends()` tiene que ir llamada.

``require_recent_session`` **devuelve** la dependencia. Escrita sin paréntesis,
FastAPI inyecta la función interna como si fuera el contexto del usuario y el
handler da 500, pero solo cuando alguien usa la ruta: ni mypy ni ruff lo ven, y
los tests que sustituyen el contexto tampoco.

Una factoría se reconoce por su retorno anotado: ``Callable[...]``.
"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _nombre(nodo: ast.expr | None) -> str:
    """El nombre final de ``x``, ``m.x`` o ``x[...]``; vacío si no lo tiene."""
    if isinstance(nodo, ast.Subscript):
        nodo = nodo.value
    return nodo.id if isinstance(nodo, ast.Name) else getattr(nodo, "attr", "")


def test_ninguna_factoria_se_pasa_a_depends_sin_llamar() -> None:
    nodos = [
        (fichero.relative_to(_REPO_ROOT).as_posix(), nodo)
        for fichero in sorted((_REPO_ROOT / "api").rglob("*.py"))
        for nodo in ast.walk(ast.parse(fichero.read_text(encoding="utf-8")))
    ]
    factorias = {
        nodo.name
        for _, nodo in nodos
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef)
        and _nombre(nodo.returns) == "Callable"
    }
    # Sin esto, el test pasaría por no encontrar ninguna factoría.
    assert "require_recent_session" in factorias, (
        "require_recent_session dejó de anotar `-> Callable[...]`; este guardarraíl "
        "se apoya en esa anotación para saber qué es una factoría"
    )
    # `Depends(f)` con `f` a secas; `Depends(f())` es un `ast.Call` y no entra.
    hallazgos = [
        f"{ruta}:{nodo.lineno} {_nombre(nodo.func)}({arg.id})"
        for ruta, nodo in nodos
        if isinstance(nodo, ast.Call) and _nombre(nodo.func) in {"Depends", "Security"}
        for arg in nodo.args
        if isinstance(arg, ast.Name) and arg.id in factorias
    ]
    assert not hallazgos, (
        "Dependencia-factoría pasada a Depends() sin llamar. FastAPI inyectará la "
        "función interna en vez del contexto, y el handler dará 500 en cuanto "
        "alguien use la ruta. Añadí los paréntesis:\n  " + "\n  ".join(hallazgos)
    )
