"""Nadie cambia ``users.email`` a un valor nuevo sin migrar antes ``user_key``.

``user_key`` se deriva del correo (``shared.identity.user_key_from_email``) y
particiona las tablas de usuario: un flujo de «cambiar mi correo» que solo hiciera
``UPDATE users SET email`` dejaría huérfanos favoritos, avisos y perfil, sin error
alguno. Si este test falla, el arreglo no es tocarlo: es migrar esas filas y
solo entonces ampliar la lista.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_USERS_PY = Path(__file__).resolve().parents[1] / "db" / "users.py"

# Solo la cláusula SET: `UPDATE users SET is_admin = ? WHERE email = ?` filtra
# por email, no lo escribe.
_SET = re.compile(r"UPDATE\s+users\s+SET\s+(.*?)(?:\bWHERE\b|\Z)", re.IGNORECASE | re.DOTALL)
_EMAIL = re.compile(r"\bemail\s*=\s*([^\s,]*)", re.IGNORECASE)


def test_only_gdpr_anonymization_updates_users_email() -> None:
    escrituras: dict[str, list[str]] = {}
    for funcion in ast.walk(ast.parse(_USERS_PY.read_text(encoding="utf-8"))):
        if not isinstance(funcion, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        textos = [
            n.value
            for n in ast.walk(funcion)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        valores = [
            v for clausula in _SET.findall("\n".join(textos)) for v in _EMAIL.findall(clausula)
        ]
        if valores:
            escrituras[funcion.name] = valores

    # La anonimización del RGPD (art. 17) lo pone a NULL, nunca a un valor nuevo.
    assert escrituras == {"anonymize_user": ["NULL"]}
