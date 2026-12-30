"""Guardarraíl: ningún ``except`` amplio de ``db/`` ni ``services/`` traga el error en silencio.

El export GDPR devolvía una lista vacía durante meses porque un ``except Exception:
return []`` envolvía una consulta a una tabla inexistente. Tragar una excepción puede ser
correcto; hacerlo sin dejar constancia, no. Ruff (``S110``) y bandit (``B110``) lo ignoran.

Deja constancia el handler que relanza, registra (aunque sea ``debug``), alerta o reporta a
Sentry **en su propio cuerpo**: un helper que loguee por él cuenta como silencio.
``db/alembic/`` queda fuera porque las migraciones no se modifican.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_REPORTAN = frozenset({"print", "notify", "capture_exception", "capture"})
#: Solo como método: una función suelta ``error()`` no registra nada.
_REGISTRAN = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
)
_LOGGERS = frozenset({"log", "logger", "logging", "_log", "_logger"})


def _es_amplio(handler: ast.ExceptHandler) -> bool:
    """Captura ``Exception``/``BaseException``, sueltas o en una tupla, o no declara tipo."""
    if handler.type is None:
        return True
    tipos = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(ast.unparse(t).split(".")[-1] in {"Exception", "BaseException"} for t in tipos)


def _deja_constancia(handler: ast.ExceptHandler) -> bool:
    for sentencia in handler.body:
        for nodo in ast.walk(sentencia):
            if isinstance(nodo, ast.Raise):
                return True
            if isinstance(nodo, ast.Call):
                *objeto, funcion = ast.unparse(nodo.func).split(".")
                if funcion in _REPORTAN or (objeto and funcion in _REGISTRAN):
                    return True
                if len(objeto) == 1 and objeto[0] in _LOGGERS:
                    return True
    return False


def test_broad_handlers_leave_a_trace() -> None:
    mudos = [
        f"{path.relative_to(_REPO_ROOT).as_posix()}:{nodo.lineno}"
        for directorio in ("db", "services")
        for path in sorted((_REPO_ROOT / directorio).rglob("*.py"))
        if "alembic" not in path.parts
        for nodo in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(nodo, ast.ExceptHandler) and _es_amplio(nodo) and not _deja_constancia(nodo)
    ]
    assert not mudos, (
        'Añadí `log.warning("<evento>", exc_info=True)` antes del valor de fallback: un '
        f"fallo indistinguible de «no hay datos» es el bug que este test previene: {mudos}"
    )


@pytest.mark.parametrize(
    ("tipo", "cuerpo", "mudo"),
    [
        ("Exception", "vacio()", True),
        ("Exception", "error('x')", True),
        ("(KeyError, builtins.BaseException)", "pass", True),
        ("KeyError", "pass", False),
        ("Exception", "raise", False),
        ("Exception", "log.warning('x')", False),
    ],
)
def test_el_guard_distingue_el_silencio_de_la_constancia(tipo: str, cuerpo: str, mudo: bool):
    """Sin esto, una heurística rota daría cero violaciones y pasaría en verde."""
    (intento,) = ast.parse(f"try:\n    f()\nexcept {tipo}:\n    {cuerpo}\n").body
    assert isinstance(intento, ast.Try)
    (handler,) = intento.handlers
    assert (_es_amplio(handler) and not _deja_constancia(handler)) is mudo
